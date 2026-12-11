
import hashlib
import json
import hmac
import logging
from decimal import Decimal, InvalidOperation

from rest_framework.permissions import AllowAny

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsStaffUser
from apps.orders.models import (
    Order,
    Payment,
    PaymentCallbackInbox,
    PaymentCallbackLock,
)
from apps.inventory.services import reserve_order_stock, release_order_stock
from apps.orders.mpesa import (
    MpesaAPIError,
    MpesaConfigurationError,
    MpesaRequestError,
    initiate_stk_push,
    query_stk_push,
    normalize_phone_number,
    validate_configuration,
)


class MpesaPaymentInitiationSerializer(serializers.Serializer):
    phone_number = serializers.CharField(
        max_length=30,
        trim_whitespace=True,
    )

    def validate_phone_number(self, value):
        try:
            return normalize_phone_number(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


def can_access_order(request, order):
    """Check customer ownership or the secure guest payment token."""
    user = request.user

    if (
        user
        and user.is_authenticated
        and user.is_active
        and not user.is_staff
        and not user.is_superuser
        and order.customer_id == user.id
    ):
        return True

    supplied_token = request.headers.get(
        "X-Order-Payment-Token",
        "",
    )

    if not supplied_token or not order.payment_access_token_hash:
        return False

    supplied_hash = hashlib.sha256(
        supplied_token.encode("utf-8")
    ).hexdigest()

    return hmac.compare_digest(
        supplied_hash,
        order.payment_access_token_hash,
    )


def mark_payment_attempt_failed(payment_id, order_id, reason):
    """Mark a definitively rejected attempt and release stock if it was final."""
    with transaction.atomic():
        # Keep the lock order consistent with payment initiation and
        # reconciliation: Order first, then Payment.
        failed_order = Order.objects.select_for_update().get(pk=order_id)
        failed_payment = Payment.objects.select_for_update().get(
            pk=payment_id,
            order_id=order_id,
        )

        # Another process may already have finalized this attempt.
        if failed_payment.status != Payment.Status.PENDING:
            return

        failed_payment.status = Payment.Status.FAILED
        failed_payment.result_description = str(reason)[:255]
        failed_payment.save(
            update_fields=[
                "status",
                "result_description",
                "updated_at",
            ]
        )

        has_pending_attempt = failed_order.payments.filter(
            status=Payment.Status.PENDING
        ).exists()
        has_successful_attempt = failed_order.payments.filter(
            status=Payment.Status.SUCCESSFUL
        ).exists()

        if (
            failed_order.payment_status != Order.PaymentStatus.PAID
            and not has_pending_attempt
            and not has_successful_attempt
        ):
            failed_order.payment_status = Order.PaymentStatus.FAILED
            failed_order.save(
                update_fields=["payment_status", "updated_at"]
            )

            # Do not release stock if the order has already entered fulfilment.
            if failed_order.status == Order.Status.PENDING_CONFIRMATION:
                release_order_stock(
                    order_id=failed_order.id,
                    actor=None,
                    reason="Final M-Pesa payment attempt failed",
                )


class CustomerMpesaPaymentInitiationView(APIView):
    """
    Initiate an M-Pesa STK Push for an eligible customer order.

    Customers authenticate through account ownership or the guest
    payment-access token supplied by the server-side storefront proxy.
    """

    permission_classes = []

    def _can_access_order(self, request, order):
        return can_access_order(request, order)

    def post(self, request, reference):
        order = get_object_or_404(Order, reference=reference)

        # Return 404 rather than revealing whether another customer's
        # order reference exists.
        if not self._can_access_order(request, order):
            return Response(
                {"detail": "Order not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = MpesaPaymentInitiationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]

        if order.payment_method != Order.PaymentMethod.MPESA:
            return Response(
                {"detail": "This order is not configured for M-Pesa payment."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if order.payment_timing != Order.PaymentTiming.UPFRONT:
            return Response(
                {
                    "detail": (
                        "This order is configured for payment on delivery. "
                        "The seller will request M-Pesa payment after delivery."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.status != Order.Status.PENDING_CONFIRMATION:
            return Response(
                {
                    "detail": (
                        "This order is no longer awaiting customer payment."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not order.delivery_fee_confirmed:
            return Response(
                {
                    "detail": (
                        "The delivery fee must be confirmed before "
                        "you can make payment."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == Order.PaymentStatus.PAID:
            return Response(
                {"detail": "This order has already been paid."},
                status=status.HTTP_409_CONFLICT,
            )

        if order.payment_status not in {
            Order.PaymentStatus.UNPAID,
            Order.PaymentStatus.FAILED,
            Order.PaymentStatus.PENDING,
        }:
            return Response(
                {"detail": "This order cannot currently accept payment."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Daraja STK Push accepts whole KES amounts only.
        if (
            order.total_amount <= 0
            or order.total_amount != order.total_amount.to_integral_value()
        ):
            return Response(
                {
                    "detail": (
                        "The order total must be a positive whole-KES "
                        "amount before M-Pesa payment can be initiated."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            validate_configuration()
        except MpesaConfigurationError:
            return Response(
                {
                    "detail": (
                        "M-Pesa payment is temporarily unavailable. "
                        "Please contact the seller."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Reserve a pending attempt before contacting Safaricom. The database
        # transaction is deliberately short; no external request is made
        # while holding the order lock.
        with transaction.atomic():
            locked_order = (
                Order.objects.select_for_update()
                .get(pk=order.pk)
            )

            if locked_order.payment_status == Order.PaymentStatus.PAID:
                return Response(
                    {"detail": "This order has already been paid."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_method != Order.PaymentMethod.MPESA:
                return Response(
                    {"detail": "This order is no longer configured for M-Pesa."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_timing != Order.PaymentTiming.UPFRONT:
                return Response(
                    {
                        "detail": (
                            "This order is configured for payment on delivery."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.status != Order.Status.PENDING_CONFIRMATION:
                return Response(
                    {
                        "detail": (
                            "This order is no longer awaiting customer payment."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if not locked_order.delivery_fee_confirmed:
                return Response(
                    {"detail": "The delivery fee is not confirmed."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_status not in {
                Order.PaymentStatus.UNPAID,
                Order.PaymentStatus.FAILED,
                Order.PaymentStatus.PENDING,
            }:
                return Response(
                    {"detail": "This order cannot currently accept payment."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payments.filter(
                status=Payment.Status.PENDING
            ).exists():
                return Response(
                    {
                        "detail": (
                            "A payment attempt is already pending. "
                            "Check its status before trying again."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_status == Order.PaymentStatus.PENDING:
                return Response(
                    {
                        "detail": (
                            "The payment status is still pending "
                            "reconciliation. Please contact the seller."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if (
                locked_order.total_amount <= 0
                or locked_order.total_amount
                != locked_order.total_amount.to_integral_value()
            ):
                return Response(
                    {
                        "detail": (
                            "The order total must be a positive whole-KES "
                            "amount before M-Pesa payment can be initiated."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            # A previous definitive payment failure may have released
            # this order's reservations. Re-establish them before allowing
            # another STK Push.
            if locked_order.payments.filter(
                status=Payment.Status.SUCCESSFUL
            ).exists():
                return Response(
                    {
                        "detail": (
                            "A successful payment already exists for this "
                            "order. Please contact the seller."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            try:
                reserve_order_stock(
                    order_id=locked_order.id,
                    actor=(
                        request.user
                        if request.user.is_authenticated
                        else None
                    ),
                )
            except DjangoValidationError as exc:
                return Response(
                    {"detail": "; ".join(exc.messages)},
                    status=status.HTTP_409_CONFLICT,
                )

            payment = Payment.objects.create(
                order=locked_order,
                amount=locked_order.total_amount,
                phone_number=phone_number,
                status=Payment.Status.PENDING,
            )

            locked_order.payment_status = Order.PaymentStatus.PENDING
            locked_order.save(update_fields=["payment_status", "updated_at"])

            amount = locked_order.total_amount
            account_reference = "AGV" + locked_order.reference[-9:]

        try:
            result = initiate_stk_push(
                phone_number=phone_number,
                amount=amount,
                account_reference=account_reference,
                description=f"Order {reference}",
            )

        except MpesaRequestError:
            # Safaricom may have received the request. Keep the attempt
            # pending to prevent duplicate STK prompts until reconciliation.
            return Response(
                {
                    "detail": (
                        "The payment request was submitted but its outcome "
                        "is not yet known. Please check the payment status "
                        "before trying again."
                    ),
                    "payment_status": Order.PaymentStatus.PENDING,
                    "payment_attempt_id": payment.id,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        except MpesaAPIError as exc:
            # Safaricom explicitly rejected the request.
            mark_payment_attempt_failed(payment.id, order.id, exc)

            return Response(
                {
                    "detail": (
                        "Safaricom did not accept the payment request. "
                        "You may try again."
                    )
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        except MpesaConfigurationError as exc:
            # Configuration errors are definitive: no STK request was sent.
            mark_payment_attempt_failed(payment.id, order.id, exc)

            return Response(
                {
                    "detail": (
                        "M-Pesa payment is temporarily unavailable. "
                        "Please contact the seller."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        payment.merchant_request_id = result["merchant_request_id"]
        payment.checkout_request_id = result["checkout_request_id"]
        payment.save(
            update_fields=[
                "merchant_request_id",
                "checkout_request_id",
                "updated_at",
            ]
        )

        process_mpesa_callback_events(
            payment.checkout_request_id,
            payment.merchant_request_id,
        )

        return Response(
            {
                "detail": (
                    "The payment request has been accepted. "
                    "Check your phone and enter your M-Pesa PIN."
                ),
                "payment_status": Order.PaymentStatus.PENDING,
                "payment_attempt_id": payment.id,
                "customer_message": result["customer_message"],
            },
            status=status.HTTP_202_ACCEPTED,
        )

logger = logging.getLogger(__name__)


def mpesa_callback_acknowledgement():
    """Return the acknowledgement expected by Safaricom."""
    return Response(
        {
            "ResultCode": 0,
            "ResultDesc": "Accepted",
        },
        status=status.HTTP_200_OK,
    )


def get_callback_metadata(callback):
    """Convert Safaricom callback metadata into a name/value dictionary."""
    metadata = callback.get("CallbackMetadata")

    if not isinstance(metadata, dict):
        return {}

    items = metadata.get("Item")

    if not isinstance(items, list):
        return {}

    return {
        item.get("Name"): item.get("Value")
        for item in items
        if isinstance(item, dict) and item.get("Name")
    }

def reconcile_payment_attempt(payment_id):
    """
    Verify a pending payment against Safaricom and its saved callback data.

    Never mark a payment successful using callback data alone.
    Never initiate a new STK Push during reconciliation.
    """
    payment = Payment.objects.select_related("order").get(pk=payment_id)

    if (
        payment.status != Payment.Status.PENDING
        or not payment.checkout_request_id
    ):
        return

    try:
        query_result = query_stk_push(payment.checkout_request_id)
    except (MpesaAPIError, MpesaConfigurationError, MpesaRequestError):
        logger.warning(
            "Could not reconcile M-Pesa payment %s yet.",
            payment.pk,
            exc_info=True,
        )
        return

    if (
        query_result.get("checkout_request_id")
        != payment.checkout_request_id
    ):
        logger.error(
            "STK Query returned a different CheckoutRequestID for payment %s.",
            payment.pk,
        )
        return

    if (
        query_result.get("merchant_request_id")
        != payment.merchant_request_id
    ):
        logger.error(
            "STK Query merchant identifier did not match payment %s.",
            payment.pk,
        )
        return

    query_result_code = str(query_result.get("result_code", "")).strip()

    # A successful query is insufficient without matching callback evidence.
    if query_result_code == "0":
        if (
            payment.callback_result_code != "0"
            or payment.callback_amount != payment.amount
            or payment.callback_phone_number != payment.phone_number
            or not payment.callback_receipt_number
        ):
            logger.warning(
                "M-Pesa payment %s is missing matching callback evidence.",
                payment.pk,
            )
            return

        with transaction.atomic():
            locked_order = Order.objects.select_for_update().get(
                pk=payment.order_id
            )
            locked_payment = Payment.objects.select_for_update().get(
                pk=payment.pk,
                order_id=locked_order.pk,
            )

            if locked_payment.status != Payment.Status.PENDING:
                return

            if locked_order.payment_status == Order.PaymentStatus.PAID:
                logger.error(
                    "Payment %s was verified, but its order is already paid.",
                    locked_payment.pk,
                )
                return

            locked_payment.status = Payment.Status.SUCCESSFUL
            locked_payment.result_code = "0"
            locked_payment.result_description = (
                query_result.get("result_description")
                or locked_payment.callback_result_description
            )
            locked_payment.mpesa_receipt_number = (
                locked_payment.callback_receipt_number
            )
            locked_payment.save(
                update_fields=[
                    "status",
                    "result_code",
                    "result_description",
                    "mpesa_receipt_number",
                    "updated_at",
                ]
            )

            locked_order.payment_status = Order.PaymentStatus.PAID
            locked_order.save(
                update_fields=["payment_status", "updated_at"]
            )

        return

    # Only mark an attempt failed when the callback and query agree.
    if (
        not query_result_code
        or not payment.callback_result_code
        or payment.callback_result_code == "0"
        or payment.callback_result_code != query_result_code
    ):
        logger.warning(
            "Callback and STK Query results do not confirm failure "
            "for payment %s.",
            payment.pk,
        )
        return

    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(
            pk=payment.order_id
        )
        locked_payment = Payment.objects.select_for_update().get(
            pk=payment.pk,
            order_id=locked_order.pk,
        )

        if locked_payment.status != Payment.Status.PENDING:
            return

        locked_payment.status = Payment.Status.FAILED
        locked_payment.result_code = query_result_code
        locked_payment.result_description = (
            query_result.get("result_description")
            or locked_payment.callback_result_description
        )
        locked_payment.save(
            update_fields=[
                "status",
                "result_code",
                "result_description",
                "updated_at",
            ]
        )

        has_pending_attempt = locked_order.payments.filter(
            status=Payment.Status.PENDING
        ).exists()
        has_successful_attempt = locked_order.payments.filter(
            status=Payment.Status.SUCCESSFUL
        ).exists()

        if (
            locked_order.payment_status != Order.PaymentStatus.PAID
            and not has_pending_attempt
            and not has_successful_attempt
        ):
            locked_order.payment_status = Order.PaymentStatus.FAILED
            locked_order.save(
                update_fields=["payment_status", "updated_at"]
            )

            if locked_order.status == Order.Status.PENDING_CONFIRMATION:
                release_order_stock(
                    order_id=locked_order.id,
                    actor=None,
                    reason="Final M-Pesa payment attempt failed",
                )


class CustomerMpesaPaymentReconciliationView(APIView):
    """
    Reconcile an existing pending M-Pesa payment attempt.

    This endpoint never initiates a new STK Push.
    """

    permission_classes = []

    def post(self, request, reference):
        order = get_object_or_404(Order, reference=reference)

        if not can_access_order(request, order):
            return Response(
                {"detail": "Order not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        if order.payment_method != Order.PaymentMethod.MPESA:
            return Response(
                {"detail": "This order is not configured for M-Pesa."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == Order.PaymentStatus.PAID:
            return Response(
                {
                    "detail": "This order has already been paid.",
                    "payment_status": order.payment_status,
                },
                status=status.HTTP_200_OK,
            )

        payment = (
            Payment.objects.filter(
                order=order,
                status=Payment.Status.PENDING,
            )
            .exclude(checkout_request_id__isnull=True)
            .exclude(checkout_request_id="")
            .order_by("-created_at", "-id")
            .first()
        )

        if payment is None:
            return Response(
                {
                    "detail": (
                        "There is no pending M-Pesa payment attempt "
                        "available for reconciliation. Please contact "
                        "the seller if you have already made payment."
                    ),
                    "payment_status": order.payment_status,
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Query the existing Safaricom checkout request only.
        reconcile_payment_attempt(payment.pk)

        payment.refresh_from_db()
        order.refresh_from_db()

        if payment.status == Payment.Status.SUCCESSFUL:
            detail = "Your M-Pesa payment has been verified successfully."
        elif payment.status == Payment.Status.FAILED:
            detail = "The M-Pesa payment attempt was unsuccessful."
        else:
            detail = (
                "Your payment is still being verified. "
                "Please check again shortly."
            )

        return Response(
            {
                "detail": detail,
                "payment_status": order.payment_status,
                "payment_attempt_status": payment.status,
            },
            status=status.HTTP_200_OK
            if payment.status != Payment.Status.PENDING
            else status.HTTP_202_ACCEPTED,
        )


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


def process_mpesa_callback_events(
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
    skip_reconciliation = False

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
        ):
            logger.critical(
                "Late successful M-Pesa callback received for failed "
                "payment %s on order %s. Evidence is retained for "
                "manual resolution; automatic reconciliation is skipped.",
                locked_payment.pk,
                locked_payment.order_id,
            )
            skip_reconciliation = True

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
    if payment_id is not None and not skip_reconciliation:
        reconcile_payment_attempt(payment_id)

class MpesaCallbackView(APIView):
    """
    Receive callback evidence durably before attempting payment association.

    The public callback is untrusted input. It cannot mark an order paid
    without exact identifier matching and independent STK Query verification.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def post(self, request):
        # Safaricom retries must not be rejected by the generic
        # anonymous-user DRF throttle. Bound the body before parsing.
        content_length = request.META.get('CONTENT_LENGTH')
        if content_length:
            try:
                if int(content_length) > 64 * 1024:
                    return Response(
                        {"detail": "Callback payload is too large."},
                        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    )
            except (TypeError, ValueError):
                return Response(
                    {"detail": "Invalid content length."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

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

        return mpesa_callback_acknowledgement()


class StaffDeliveryMpesaPaymentInitiationView(APIView):
    """
    Request M-Pesa payment for an order configured for payment on delivery.

    Payment can only be requested after the order has been delivered.
    The saved customer phone number and order total are authoritative.
    """

    permission_classes = [IsStaffUser]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)

        if order.payment_method != Order.PaymentMethod.MPESA:
            return Response(
                {"detail": "This order is not configured for M-Pesa."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_timing != Order.PaymentTiming.ON_DELIVERY:
            return Response(
                {"detail": "This order is not configured for payment on delivery."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.status != Order.Status.DELIVERED:
            return Response(
                {"detail": "Payment can only be requested after delivery."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == Order.PaymentStatus.PAID:
            return Response(
                {"detail": "This order has already been paid."},
                status=status.HTTP_409_CONFLICT,
            )

        if order.payment_status not in {
            Order.PaymentStatus.UNPAID,
            Order.PaymentStatus.FAILED,
            Order.PaymentStatus.PENDING,
        }:
            return Response(
                {"detail": "This order cannot currently accept payment."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Check existing attempts before depending on Safaricom availability.
        # The locked checks below remain authoritative for concurrent requests.
        if order.payments.filter(status=Payment.Status.PENDING).exists():
            return Response(
                {
                    "detail": (
                        "A payment attempt is already pending. "
                        "Reconcile its status before requesting another payment."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        if order.payment_status == Order.PaymentStatus.PENDING:
            return Response(
                {
                    "detail": (
                        "The payment status is awaiting reconciliation. "
                        "Do not initiate another payment."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        if order.payments.filter(status=Payment.Status.SUCCESSFUL).exists():
            return Response(
                {"detail": "A successful payment already exists for this order."},
                status=status.HTTP_409_CONFLICT,
            )

        if (
            order.total_amount <= 0
            or order.total_amount != order.total_amount.to_integral_value()
        ):
            return Response(
                {"detail": "The order total must be a positive whole-KES amount."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            phone_number = normalize_phone_number(order.customer_phone)
        except ValueError:
            return Response(
                {"detail": "The customer's saved phone number is invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            validate_configuration()
        except MpesaConfigurationError:
            return Response(
                {
                    "detail": (
                        "M-Pesa payment is temporarily unavailable. "
                        "Please try again later."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Lock the order before checking attempts and creating a new one.
        # This prevents concurrent staff requests from creating duplicate pushes.
        with transaction.atomic():
            locked_order = Order.objects.select_for_update().get(pk=order.pk)

            if locked_order.payment_method != Order.PaymentMethod.MPESA:
                return Response(
                    {"detail": "This order is no longer configured for M-Pesa."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_timing != Order.PaymentTiming.ON_DELIVERY:
                return Response(
                    {"detail": "This order is not configured for payment on delivery."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.status != Order.Status.DELIVERED:
                return Response(
                    {"detail": "Payment can only be requested after delivery."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_status == Order.PaymentStatus.PAID:
                return Response(
                    {"detail": "This order has already been paid."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_status not in {
                Order.PaymentStatus.UNPAID,
                Order.PaymentStatus.FAILED,
                Order.PaymentStatus.PENDING,
            }:
                return Response(
                    {"detail": "This order cannot currently accept payment."},
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payments.filter(
                status=Payment.Status.PENDING
            ).exists():
                return Response(
                    {
                        "detail": (
                            "A payment attempt is already pending. "
                            "Reconcile its status before requesting another payment."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payment_status == Order.PaymentStatus.PENDING:
                return Response(
                    {
                        "detail": (
                            "The payment status is awaiting reconciliation. "
                            "Do not initiate another payment."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if locked_order.payments.filter(
                status=Payment.Status.SUCCESSFUL
            ).exists():
                return Response(
                    {"detail": "A successful payment already exists for this order."},
                    status=status.HTTP_409_CONFLICT,
                )

            if (
                locked_order.total_amount <= 0
                or locked_order.total_amount
                != locked_order.total_amount.to_integral_value()
            ):
                return Response(
                    {"detail": "The order total must be a positive whole-KES amount."},
                    status=status.HTTP_409_CONFLICT,
                )

            try:
                phone_number = normalize_phone_number(
                    locked_order.customer_phone
                )
            except ValueError:
                return Response(
                    {"detail": "The customer's saved phone number is invalid."},
                    status=status.HTTP_409_CONFLICT,
                )

            amount = locked_order.total_amount
            account_reference = "AGV" + locked_order.reference[-9:]
            reference = locked_order.reference

            payment = Payment.objects.create(
                order=locked_order,
                amount=amount,
                phone_number=phone_number,
                status=Payment.Status.PENDING,
            )

            locked_order.payment_status = Order.PaymentStatus.PENDING
            locked_order.save(
                update_fields=["payment_status", "updated_at"]
            )

        # Do not hold database locks during the Safaricom request.
        try:
            result = initiate_stk_push(
                phone_number=phone_number,
                amount=amount,
                account_reference=account_reference,
                description=f"Order {reference}",
            )

        except MpesaRequestError:
            # Safaricom may have received the request.
            # Keep it pending and prevent another STK Push.
            return Response(
                {
                    "detail": (
                        "The payment request was submitted, but its outcome "
                        "is not yet known. Reconcile the payment before retrying."
                    ),
                    "payment_status": Order.PaymentStatus.PENDING,
                    "payment_attempt_id": payment.id,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        except MpesaAPIError as exc:
            mark_payment_attempt_failed(payment.id, order.id, exc)

            return Response(
                {
                    "detail": (
                        "Safaricom did not accept the payment request. "
                        "You may retry after confirming the failed attempt."
                    )
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        except MpesaConfigurationError as exc:
            mark_payment_attempt_failed(payment.id, order.id, exc)

            return Response(
                {
                    "detail": (
                        "M-Pesa payment is temporarily unavailable."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        payment.merchant_request_id = result["merchant_request_id"]
        payment.checkout_request_id = result["checkout_request_id"]
        payment.save(
            update_fields=[
                "merchant_request_id",
                "checkout_request_id",
                "updated_at",
            ]
        )

        process_mpesa_callback_events(
            payment.checkout_request_id,
            payment.merchant_request_id,
        )

        return Response(
            {
                "detail": (
                    "The M-Pesa payment request has been accepted. "
                    "The customer should check their phone and enter their PIN."
                ),
                "payment_status": Order.PaymentStatus.PENDING,
                "payment_attempt_status": Payment.Status.PENDING,
                "payment_attempt_id": payment.id,
                "amount": str(amount),
                "phone_number": phone_number,
                "customer_message": result["customer_message"],
            },
            status=status.HTTP_202_ACCEPTED,
        )


class StaffDeliveryMpesaPaymentReconciliationView(APIView):
    """
    Reconcile an existing payment-on-delivery STK attempt.

    This endpoint never creates another payment request.
    """

    permission_classes = [IsStaffUser]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)

        if order.payment_method != Order.PaymentMethod.MPESA:
            return Response(
                {"detail": "This order is not configured for M-Pesa."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_timing != Order.PaymentTiming.ON_DELIVERY:
            return Response(
                {"detail": "This order is not configured for payment on delivery."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if order.payment_status == Order.PaymentStatus.PAID:
            return Response(
                {
                    "detail": "This order has already been paid.",
                    "payment_status": order.payment_status,
                },
                status=status.HTTP_200_OK,
            )

        payment = (
            Payment.objects.filter(
                order=order,
                status=Payment.Status.PENDING,
            )
            .exclude(checkout_request_id__isnull=True)
            .exclude(checkout_request_id="")
            .order_by("-created_at", "-id")
            .first()
        )

        if payment is None:
            return Response(
                {
                    "detail": (
                        "There is no pending M-Pesa attempt with a "
                        "Safaricom checkout reference available for reconciliation."
                    ),
                    "payment_status": order.payment_status,
                },
                status=status.HTTP_409_CONFLICT,
            )

        reconcile_payment_attempt(payment.pk)

        payment.refresh_from_db()
        order.refresh_from_db()

        if payment.status == Payment.Status.SUCCESSFUL:
            detail = "The customer's M-Pesa payment has been verified."
        elif payment.status == Payment.Status.FAILED:
            detail = "The M-Pesa payment attempt was unsuccessful. A new request may be made."
        else:
            detail = (
                "The payment is still being verified. "
                "Do not initiate another payment yet."
            )

        return Response(
            {
                "detail": detail,
                "payment_status": order.payment_status,
                "payment_attempt_status": payment.status,
                "payment_attempt_id": payment.id,
            },
            status=(
                status.HTTP_202_ACCEPTED
                if payment.status == Payment.Status.PENDING
                else status.HTTP_200_OK
            ),
        )
