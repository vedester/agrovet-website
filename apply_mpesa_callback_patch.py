from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"

MODEL_FILE = BACKEND / "apps/orders/models.py"
VIEW_FILE = BACKEND / "apps/orders/payment_views.py"
TEST_FILE = BACKEND / "apps/orders/tests/test_mpesa_callback.py"
MIGRATIONS = BACKEND / "apps/orders/migrations"

FILES = [MODEL_FILE, VIEW_FILE, TEST_FILE]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def replace_once(source: str, old: str, new: str, description: str) -> str:
    count = source.count(old)
    require(
        count == 1,
        f"{description}: expected exactly one match, found {count}.",
    )
    return source.replace(old, new, 1)


def main() -> None:
    require(ROOT.name == "agrovet-website", "Run this script from the project root.")
    require(all(path.is_file() for path in FILES), "One or more expected source files are missing.")
    require(MIGRATIONS.is_dir(), "Orders migrations directory is missing.")

    original = {path: path.read_text() for path in FILES}

    require(
        "class PaymentCallbackInbox" not in original[MODEL_FILE],
        "Callback inbox model already exists. Refusing to apply twice.",
    )
    require(
        "def process_mpesa_callback_events" not in original[VIEW_FILE],
        "Callback processing helper already exists. Refusing to apply twice.",
    )
    require(
        "test_early_callback_is_processed_after_payment_identifiers_are_saved"
        not in original[TEST_FILE],
        "Callback regression tests already exist. Refusing to apply twice.",
    )

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = ROOT / ".patch-backups" / f"mpesa-callback-{timestamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)

    for path in FILES:
        relative = path.relative_to(ROOT)
        destination = backup_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)

    migration_before = set(MIGRATIONS.glob("*.py"))

    try:
        # -------------------------------------------------------------
        # 1. Add a durable, minimal callback inbox model.
        # -------------------------------------------------------------
        model_source = original[MODEL_FILE]

        model_source += '''

class PaymentCallbackInbox(TimeStampedModel):
    """
    Minimal, deduplicated evidence received from the public M-Pesa callback.

    Raw callback payloads are deliberately not retained. Multiple distinct
    callbacks for the same checkout/merchant pair are preserved so conflicting
    evidence can be rejected instead of silently overwriting earlier data.
    """

    checkout_request_id = models.CharField(
        max_length=100,
        db_index=True,
    )
    merchant_request_id = models.CharField(
        max_length=100,
        db_index=True,
    )
    callback_result_code = models.CharField(max_length=20)
    callback_result_description = models.CharField(
        max_length=255,
        blank=True,
    )
    callback_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    callback_phone_number = models.CharField(
        max_length=30,
        blank=True,
    )
    callback_receipt_number = models.CharField(
        max_length=30,
        blank=True,
    )
    fingerprint = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(
                fields=["checkout_request_id", "merchant_request_id"],
                name="mpesa_inbox_ck_merchant_idx",
            ),
        ]

    def __str__(self):
        return f"M-Pesa callback {self.checkout_request_id}"
'''

        # -------------------------------------------------------------
        # 2. Import the inbox model and JSON fingerprint support.
        # -------------------------------------------------------------
        view_source = original[VIEW_FILE]

        view_source = replace_once(
            view_source,
            "import hashlib\n",
            "import hashlib\nimport json\n",
            "Add JSON import",
        )

        view_source = replace_once(
            view_source,
            "from apps.orders.models import Order, Payment",
            "from apps.orders.models import Order, Payment, PaymentCallbackInbox",
            "Import callback inbox model",
        )

        # -------------------------------------------------------------
        # 3. Add the shared callback processing helper.
        # -------------------------------------------------------------
        callback_start = "class MpesaCallbackView(APIView):"
        staff_start = "class StaffDeliveryMpesaPaymentInitiationView(APIView):"

        require(view_source.count(callback_start) == 1, "Callback view anchor is ambiguous.")
        require(view_source.count(staff_start) == 1, "Staff initiation anchor is ambiguous.")

        callback_start_index = view_source.index(callback_start)
        staff_start_index = view_source.index(staff_start)

        require(
            callback_start_index < staff_start_index,
            "Unexpected payment view ordering.",
        )

        callback_replacement = r'''
def _callback_fingerprint(
    checkout_request_id,
    merchant_request_id,
    result_code,
    amount,
    phone_number,
    receipt_number,
):
    """
    Build a stable digest from the payment-relevant callback evidence.

    Result descriptions and transaction timestamps are excluded because they
    are not payment-verification evidence.
    """
    canonical = json.dumps(
        [
            checkout_request_id,
            merchant_request_id,
            result_code,
            str(amount) if amount is not None else None,
            phone_number or "",
            receipt_number or "",
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def process_mpesa_callback_events(checkout_request_id, merchant_request_id):
    """
    Associate and process callback evidence only for an exact identifier pair.

    Conflicting distinct callbacks are retained in the inbox and cause
    automatic processing to stop. STK Query remains mandatory before a
    payment can become successful.
    """
    payment = Payment.objects.filter(
        checkout_request_id=checkout_request_id,
        merchant_request_id=merchant_request_id,
    ).first()

    if payment is None:
        return

    events = PaymentCallbackInbox.objects.filter(
        checkout_request_id=checkout_request_id,
        merchant_request_id=merchant_request_id,
    ).order_by("created_at", "id")

    event_count = events.count()

    if event_count == 0:
        return

    if event_count > 1:
        logger.error(
            "Conflicting M-Pesa callback events exist for checkout %s. "
            "Automatic processing is blocked.",
            checkout_request_id,
        )
        return

    event = events.first()

    # Match the application's established lock order: Order, then Payment.
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(
            pk=payment.order_id
        )
        locked_payment = Payment.objects.select_for_update().get(
            pk=payment.pk,
            order_id=locked_order.pk,
        )

        if locked_payment.status == Payment.Status.SUCCESSFUL:
            return

        conflicts = (
            (
                locked_payment.callback_result_code
                and locked_payment.callback_result_code
                != event.callback_result_code
            )
            or (
                locked_payment.callback_amount is not None
                and event.callback_amount is not None
                and locked_payment.callback_amount
                != event.callback_amount
            )
            or (
                locked_payment.callback_phone_number
                and event.callback_phone_number
                and locked_payment.callback_phone_number
                != event.callback_phone_number
            )
            or (
                locked_payment.callback_receipt_number
                and event.callback_receipt_number
                and locked_payment.callback_receipt_number
                != event.callback_receipt_number
            )
        )

        if conflicts:
            logger.error(
                "M-Pesa callback evidence conflicts with evidence already "
                "saved for payment %s. Automatic processing is blocked.",
                locked_payment.pk,
            )
            return

        if (
            locked_payment.status == Payment.Status.FAILED
            and event.callback_result_code == "0"
            and not locked_payment.callback_result_code
        ):
            logger.critical(
                "Late successful M-Pesa callback received for failed "
                "payment %s on order %s. Evidence is retained for "
                "manual resolution.",
                locked_payment.pk,
                locked_payment.order_id,
            )

        locked_payment.callback_result_code = event.callback_result_code

        if event.callback_result_description:
            locked_payment.callback_result_description = (
                event.callback_result_description
            )

        if (
            locked_payment.callback_amount is None
            and event.callback_amount is not None
        ):
            locked_payment.callback_amount = event.callback_amount

        if (
            not locked_payment.callback_phone_number
            and event.callback_phone_number
        ):
            locked_payment.callback_phone_number = (
                event.callback_phone_number
            )

        if (
            not locked_payment.callback_receipt_number
            and event.callback_receipt_number
        ):
            locked_payment.callback_receipt_number = (
                event.callback_receipt_number
            )

        locked_payment.save(
            update_fields=[
                "callback_result_code",
                "callback_result_description",
                "callback_amount",
                "callback_phone_number",
                "callback_receipt_number",
                "updated_at",
            ]
        )

    # Reconciliation independently queries Safaricom. It never initiates
    # another STK Push and never trusts callback evidence by itself.
    reconcile_payment_attempt(payment.pk)


class MpesaCallbackView(APIView):
    """
    Receive callback evidence durably before attempting payment association.

    The public callback is untrusted input. It cannot mark an order paid
    without exact identifier matching and independent STK Query verification.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        body = request.data

        if not isinstance(body, dict):
            return Response(
                {"detail": "Invalid callback payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        callback_container = body.get("Body")

        if not isinstance(callback_container, dict):
            return Response(
                {"detail": "Invalid callback payload."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        callback = callback_container.get("stkCallback")

        if not isinstance(callback, dict):
            return Response(
                {"detail": "Invalid STK callback."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        checkout_request_id = callback.get("CheckoutRequestID")
        merchant_request_id = callback.get("MerchantRequestID")
        callback_result_code = callback.get("ResultCode")

        if (
            not isinstance(checkout_request_id, str)
            or not checkout_request_id.strip()
            or len(checkout_request_id) > 100
            or not isinstance(merchant_request_id, str)
            or not merchant_request_id.strip()
            or len(merchant_request_id) > 100
            or callback_result_code is None
        ):
            return Response(
                {"detail": "Missing callback transaction identifiers."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        checkout_request_id = checkout_request_id.strip()
        merchant_request_id = merchant_request_id.strip()
        callback_result_code = str(callback_result_code).strip()

        if not callback_result_code or len(callback_result_code) > 20:
            return Response(
                {"detail": "Invalid callback result code."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Extract only bounded, normalized payment evidence. Do not store the
        # raw public callback body.
        metadata = get_callback_metadata(callback)

        callback_amount = None
        callback_phone_number = ""
        callback_receipt_number = ""

        if callback_result_code == "0":
            try:
                parsed_amount = Decimal(str(metadata["Amount"]))
                if parsed_amount.is_finite() and parsed_amount > 0:
                    callback_amount = parsed_amount
            except (KeyError, TypeError, ValueError, InvalidOperation):
                pass

            try:
                callback_phone_number = normalize_phone_number(
                    str(metadata["PhoneNumber"])
                )
            except (KeyError, TypeError, ValueError):
                pass

            receipt_value = metadata.get("MpesaReceiptNumber")
            if isinstance(receipt_value, str):
                receipt_value = receipt_value.strip()
                if receipt_value and len(receipt_value) <= 30:
                    callback_receipt_number = receipt_value

        description = callback.get("ResultDesc", "")
        if not isinstance(description, str):
            description = str(description)
        description = description[:255]

        fingerprint = _callback_fingerprint(
            checkout_request_id,
            merchant_request_id,
            callback_result_code,
            callback_amount,
            callback_phone_number,
            callback_receipt_number,
        )

        # The unique digest makes exact duplicate delivery idempotent while
        # retaining distinct conflicting callbacks as separate evidence.
        PaymentCallbackInbox.objects.get_or_create(
            fingerprint=fingerprint,
            defaults={
                "checkout_request_id": checkout_request_id,
                "merchant_request_id": merchant_request_id,
                "callback_result_code": callback_result_code,
                "callback_result_description": description,
                "callback_amount": callback_amount,
                "callback_phone_number": callback_phone_number,
                "callback_receipt_number": callback_receipt_number,
            },
        )

        # If initiation saved its identifiers before this point, process now.
        # If initiation saves them immediately after this lookup, its own
        # post-save processing call will pick up this durable inbox event.
        process_mpesa_callback_events(
            checkout_request_id,
            merchant_request_id,
        )

        return mpesa_callback_acknowledgement()


'''

        view_source = (
            view_source[:callback_start_index]
            + callback_replacement
            + view_source[staff_start_index:]
        )

        # -------------------------------------------------------------
        # 4. Process early callbacks after BOTH initiation paths save IDs.
        # -------------------------------------------------------------
        save_block = '''        payment.save(
            update_fields=[
                "merchant_request_id",
                "checkout_request_id",
                "updated_at",
            ]
        )
'''

        require(
            view_source.count(save_block) == 2,
            "Expected exactly two payment identifier save blocks.",
        )

        save_block_with_processing = save_block + '''
        process_mpesa_callback_events(
            payment.checkout_request_id,
            payment.merchant_request_id,
        )
'''

        view_source = view_source.replace(
            save_block,
            save_block_with_processing,
        )

        # -------------------------------------------------------------
        # 5. Add focused regression tests.
        # -------------------------------------------------------------
        test_source = original[TEST_FILE]

        test_source = replace_once(
            test_source,
            "from apps.orders.models import Order, Payment",
            "from apps.orders.models import Order, Payment, PaymentCallbackInbox",
            "Import callback inbox in tests",
        )

        test_source += '''

def test_early_callback_is_processed_after_payment_identifiers_are_saved(
    anon_client,
    successful_callback_payload,
    monkeypatch,
):
    """
    Reproduce the callback arriving before the initiation response is saved.
    """
    payload = successful_callback_payload
    callback = payload["Body"]["stkCallback"]
    callback["CheckoutRequestID"] = "early-checkout"
    callback["MerchantRequestID"] = "early-merchant"

    response = anon_client.post(
        CALLBACK_URL,
        payload,
        format="json",
    )

    assert response.status_code == 200
    assert Payment.objects.count() == 0
    assert PaymentCallbackInbox.objects.filter(
        checkout_request_id="early-checkout",
        merchant_request_id="early-merchant",
    ).count() == 1

    order = Order.objects.create(
        customer_name="Early Callback Buyer",
        customer_email="early@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kiambu, Kenya",
        status=Order.Status.CONFIRMED,
        payment_method=Order.PaymentMethod.MPESA,
        payment_status=Order.PaymentStatus.PENDING,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("75.00"),
        delivery_fee_confirmed=True,
        total_amount=Decimal("575.00"),
    )

    payment = Payment.objects.create(
        order=order,
        amount=Decimal("575.00"),
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id="early-merchant",
        checkout_request_id="early-checkout",
    )

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: {
            "merchant_request_id": "early-merchant",
            "checkout_request_id": checkout_request_id,
            "result_code": "0",
            "result_description": "Verified by STK Query.",
        },
    )

    from apps.orders.payment_views import process_mpesa_callback_events

    process_mpesa_callback_events("early-checkout", "early-merchant")

    payment.refresh_from_db()
    order.refresh_from_db()

    assert payment.status == Payment.Status.SUCCESSFUL
    assert payment.mpesa_receipt_number == "ABC123XYZ"
    assert order.payment_status == Order.PaymentStatus.PAID


def test_duplicate_unknown_callback_is_stored_once(
    anon_client,
    successful_callback_payload,
):
    payload = successful_callback_payload
    payload["Body"]["stkCallback"]["CheckoutRequestID"] = "duplicate-early"

    first = anon_client.post(CALLBACK_URL, payload, format="json")
    second = anon_client.post(CALLBACK_URL, payload, format="json")

    assert first.status_code == 200
    assert second.status_code == 200

    assert PaymentCallbackInbox.objects.filter(
        checkout_request_id="duplicate-early",
    ).count() == 1


def test_conflicting_early_callbacks_block_automatic_processing(
    anon_client,
    successful_callback_payload,
    monkeypatch,
):
    payload = successful_callback_payload
    callback = payload["Body"]["stkCallback"]
    callback["CheckoutRequestID"] = "conflicting-early"
    callback["MerchantRequestID"] = "conflicting-merchant"

    first = anon_client.post(CALLBACK_URL, payload, format="json")
    assert first.status_code == 200

    conflicting_payload = {
        "Body": {
            "stkCallback": {
                **callback,
                "CallbackMetadata": {
                    "Item": [
                        {"Name": "Amount", "Value": 100},
                        {"Name": "MpesaReceiptNumber", "Value": "OTHER123"},
                        {"Name": "PhoneNumber", "Value": 254712345678},
                    ]
                },
            }
        }
    }

    second = anon_client.post(
        CALLBACK_URL,
        conflicting_payload,
        format="json",
    )
    assert second.status_code == 200

    assert PaymentCallbackInbox.objects.filter(
        checkout_request_id="conflicting-early",
        merchant_request_id="conflicting-merchant",
    ).count() == 2

    order = Order.objects.create(
        customer_name="Conflict Buyer",
        customer_email="conflict@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kiambu, Kenya",
        status=Order.Status.CONFIRMED,
        payment_method=Order.PaymentMethod.MPESA,
        payment_status=Order.PaymentStatus.PENDING,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("75.00"),
        delivery_fee_confirmed=True,
        total_amount=Decimal("575.00"),
    )

    payment = Payment.objects.create(
        order=order,
        amount=Decimal("575.00"),
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id="conflicting-merchant",
        checkout_request_id="conflicting-early",
    )

    query_called = {"value": False}

    def should_not_query(checkout_request_id):
        query_called["value"] = True
        return {
            "merchant_request_id": "conflicting-merchant",
            "checkout_request_id": checkout_request_id,
            "result_code": "0",
            "result_description": "Verified.",
        }

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        should_not_query,
    )

    from apps.orders.payment_views import process_mpesa_callback_events

    process_mpesa_callback_events(
        "conflicting-early",
        "conflicting-merchant",
    )

    payment.refresh_from_db()
    order.refresh_from_db()

    assert query_called["value"] is False
    assert payment.status == Payment.Status.PENDING
    assert payment.callback_result_code == ""
    assert order.payment_status == Order.PaymentStatus.PENDING
'''

        # -------------------------------------------------------------
        # 6. Write files, then ask Django to generate the migration.
        # -------------------------------------------------------------
        MODEL_FILE.write_text(model_source)
        VIEW_FILE.write_text(view_source)
        TEST_FILE.write_text(test_source)

        print("Source changes written. Generating Django migration...")

        subprocess.run(
            [sys.executable, "manage.py", "makemigrations", "orders"],
            cwd=BACKEND,
            check=True,
        )

        generated = set(MIGRATIONS.glob("*.py")) - migration_before
        require(
            len(generated) == 1,
            f"Expected one new migration, found {len(generated)}.",
        )

        print("\nM-Pesa callback patch applied successfully.")
        print(f"Backup directory: {backup_dir}")
        print(f"Migration created: {next(iter(generated)).name}")
        print("\nThe migration has NOT been applied to your database.")

    except Exception:
        print("\nPatch failed. Restoring original source files...", file=sys.stderr)

        for path, content in original.items():
            path.write_text(content)

        for migration in set(MIGRATIONS.glob("*.py")) - migration_before:
            migration.unlink(missing_ok=True)

        print(f"Original files restored. Backups retained at: {backup_dir}")
        raise


if __name__ == "__main__":
    main()
