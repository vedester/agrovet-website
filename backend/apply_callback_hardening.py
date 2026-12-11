from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path.cwd()

FILES = [
    Path("apps/orders/models.py"),
    Path("apps/orders/payment_views.py"),
    Path("config/settings/base.py"),
    Path("apps/orders/tests/test_mpesa_callback.py"),
]

timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
backup_dir = ROOT / ".patch-backups" / f"callback-hardening-{timestamp}"
backup_dir.mkdir(parents=True)

originals = {}
migration_files_before = set(
    Path("apps/orders/migrations").glob("*.py")
)

def replace_once(content, old, new, label):
    count = content.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: expected exactly one anchor, found {count}"
        )
    return content.replace(old, new, 1)


def replace_between(content, start, end, replacement, label):
    start_count = content.count(start)
    end_count = content.count(end)

    if start_count != 1 or end_count != 1:
        raise RuntimeError(
            f"{label}: expected one start and one end anchor; "
            f"found {start_count} and {end_count}"
        )

    start_index = content.index(start)
    end_index = content.index(end, start_index)

    if end_index <= start_index:
        raise RuntimeError(f"{label}: invalid anchor ordering")

    return content[:start_index] + replacement + content[end_index:]


try:
    for path in FILES:
        if not path.is_file():
            raise FileNotFoundError(path)

        original = path.read_text()
        originals[path] = original

        destination = backup_dir / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)

    # ---------------------------------------------------------
    # 1. Add a database-backed lock for each callback pair.
    # ---------------------------------------------------------
    path = Path("apps/orders/models.py")
    content = originals[path]

    lock_model = '''

class PaymentCallbackLock(TimeStampedModel):
    """
    Serialize callback intake and processing for one Safaricom request.

    Rows are retained so concurrent callbacks and post-initiation processing
    always coordinate through the same database record.
    """

    checkout_request_id = models.CharField(max_length=100)
    merchant_request_id = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["checkout_request_id", "merchant_request_id"],
                name="mpesa_callback_pair_uniq",
            ),
        ]

    def __str__(self):
        return f"M-Pesa callback lock {self.checkout_request_id}"
'''

    content = replace_once(
        content,
        '\nclass PaymentCallbackInbox(TimeStampedModel):',
        lock_model + '\n\nclass PaymentCallbackInbox(TimeStampedModel):',
        "Insert PaymentCallbackLock model",
    )

    path.write_text(content)

    # ---------------------------------------------------------
    # 2. Update payment callback imports and processing.
    # ---------------------------------------------------------
    path = Path("apps/orders/payment_views.py")
    content = originals[path]

    content = replace_once(
        content,
        "from apps.orders.models import Order, Payment, PaymentCallbackInbox",
        (
            "from apps.orders.models import (\n"
            "    Order,\n"
            "    Payment,\n"
            "    PaymentCallbackInbox,\n"
            "    PaymentCallbackLock,\n"
            ")"
        ),
        "Import PaymentCallbackLock",
    )

    new_processor = '''def process_mpesa_callback_events(
    checkout_request_id,
    merchant_request_id,
    callback_event=None,
):
    """
    Record and process callback evidence under one pair-specific DB lock.

    Callback intake and post-initiation processing use this same function.
    This prevents concurrent callback requests from independently counting
    inbox events and processing conflicting evidence.

    STK Query remains mandatory before a payment can become successful.
    """
    payment_id = None

    with transaction.atomic():
        lock, _ = PaymentCallbackLock.objects.get_or_create(
            checkout_request_id=checkout_request_id,
            merchant_request_id=merchant_request_id,
        )

        # This lock serializes callback insertion and event inspection for
        # this exact Safaricom identifier pair.
        PaymentCallbackLock.objects.select_for_update().get(pk=lock.pk)

        if callback_event is not None:
            PaymentCallbackInbox.objects.get_or_create(
                fingerprint=callback_event["fingerprint"],
                defaults=callback_event["defaults"],
            )

        payment = Payment.objects.filter(
            checkout_request_id=checkout_request_id,
            merchant_request_id=merchant_request_id,
        ).first()

        # An early callback is retained even when initiation has not yet
        # saved the Safaricom identifiers on its Payment record.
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

        # Preserve the established lock order: Order, then Payment.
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
            return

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

        payment_id = locked_payment.pk

    # Do not hold database locks during the external Safaricom query.
    if payment_id is not None:
        reconcile_payment_attempt(payment_id)


'''

    content = replace_between(
        content,
        "def process_mpesa_callback_events(",
        "\n\nclass MpesaCallbackView(APIView):",
        new_processor.rstrip(),
        "Replace callback processor",
    )

    # Explicitly exempt Safaricom callbacks from generic DRF throttling.
    content = replace_once(
        content,
        (
            "    authentication_classes = []\n"
            "    permission_classes = [AllowAny]\n\n"
            "    def post(self, request):\n"
            "        body = request.data"
        ),
        (
            "    authentication_classes = []\n"
            "    permission_classes = [AllowAny]\n"
            "    throttle_classes = []\n\n"
            "    def post(self, request):\n"
            "        # Safaricom retries must not be rejected by the generic\n"
            "        # anonymous-user DRF throttle. Bound the body before parsing.\n"
            "        content_length = request.META.get('CONTENT_LENGTH')\n"
            "        if content_length:\n"
            "            try:\n"
            "                if int(content_length) > 64 * 1024:\n"
            "                    return Response(\n"
            "                        {\"detail\": \"Callback payload is too large.\"},\n"
            "                        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,\n"
            "                    )\n"
            "            except (TypeError, ValueError):\n"
            "                return Response(\n"
            "                    {\"detail\": \"Invalid content length.\"},\n"
            "                    status=status.HTTP_400_BAD_REQUEST,\n"
            "                )\n\n"
            "        body = request.data"
        ),
        "Add callback request limit and throttle exemption",
    )

    # Replace inbox insertion and subsequent processing with one call that
    # records the event and processes it inside the same pair-lock transaction.
    callback_start = "        fingerprint = _callback_fingerprint("
    callback_end = "        return mpesa_callback_acknowledgement()"

    callback_replacement = '''        fingerprint = _callback_fingerprint(
            checkout_request_id,
            merchant_request_id,
            callback_result_code,
            callback_amount,
            callback_phone_number,
            callback_receipt_number,
        )

        # Intake and processing share one transaction and pair-specific lock.
        process_mpesa_callback_events(
            checkout_request_id,
            merchant_request_id,
            callback_event={
                "fingerprint": fingerprint,
                "defaults": {
                    "checkout_request_id": checkout_request_id,
                    "merchant_request_id": merchant_request_id,
                    "callback_result_code": callback_result_code,
                    "callback_result_description": description,
                    "callback_amount": callback_amount,
                    "callback_phone_number": callback_phone_number,
                    "callback_receipt_number": callback_receipt_number,
                },
            },
        )

'''

    content = replace_between(
        content,
        callback_start,
        callback_end,
        callback_replacement,
        "Replace callback intake",
    )

    path.write_text(content)

    # ---------------------------------------------------------
    # 3. Bound Django request bodies globally as a fallback.
    # ---------------------------------------------------------
    path = Path("config/settings/base.py")
    content = originals[path]

    content = replace_once(
        content,
        "\nREST_FRAMEWORK = {",
        (
            "\n# Bound request bodies, including JSON API requests.\n"
            "DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024\n"
            "\nREST_FRAMEWORK = {"
        ),
        "Add Django request-body limit",
    )

    path.write_text(content)

    # ---------------------------------------------------------
    # 4. Add a callback-specific oversized-body regression test.
    # ---------------------------------------------------------
    path = Path("apps/orders/tests/test_mpesa_callback.py")
    content = originals[path]

    new_test = '''

def test_oversized_callback_is_rejected_before_parsing(anon_client):
    response = anon_client.post(
        CALLBACK_URL,
        {
            "Body": {
                "stkCallback": {
                    "MerchantRequestID": "oversized-merchant",
                    "CheckoutRequestID": "oversized-checkout",
                    "ResultCode": 0,
                }
            },
            "padding": "x" * (65 * 1024),
        },
        format="json",
    )

    assert response.status_code == 413
    assert PaymentCallbackInbox.objects.count() == 0

'''

    if "def test_oversized_callback_is_rejected_before_parsing(" in content:
        raise RuntimeError("Oversized callback test already exists")

    content = content.rstrip() + "\n" + new_test
    path.write_text(content)

    # ---------------------------------------------------------
    # 5. Syntax-check source before generating migration.
    # ---------------------------------------------------------
    compile(
        Path("apps/orders/models.py").read_text(),
        "apps/orders/models.py",
        "exec",
    )
    compile(
        Path("apps/orders/payment_views.py").read_text(),
        "apps/orders/payment_views.py",
        "exec",
    )
    compile(
        Path("config/settings/base.py").read_text(),
        "config/settings/base.py",
        "exec",
    )
    compile(
        Path("apps/orders/tests/test_mpesa_callback.py").read_text(),
        "apps/orders/tests/test_mpesa_callback.py",
        "exec",
    )

    # ---------------------------------------------------------
    # 6. Generate the next migration.
    # ---------------------------------------------------------
    result = subprocess.run(
        [sys.executable, "manage.py", "makemigrations", "orders"],
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError("Django migration generation failed")

    print("\nCallback hardening patch applied.")
    print(f"Backups: {backup_dir}")
    print("Review the generated migration before applying it.")

except Exception as exc:
    print(f"\nPATCH FAILED: {exc}", file=sys.stderr)
    print("Restoring original source files...", file=sys.stderr)

    for path, original in originals.items():
        path.write_text(original)

    for migration in set(
        Path("apps/orders/migrations").glob("*.py")
    ) - migration_files_before:
        migration.unlink()

    print("Original source files restored.", file=sys.stderr)
    print(f"Backups retained at: {backup_dir}", file=sys.stderr)
    raise
