import hashlib
import secrets
from decimal import Decimal

import pytest

from apps.orders.models import Order, Payment
from apps.orders.mpesa import MpesaRequestError


pytestmark = pytest.mark.django_db

CALLBACK_URL = "/api/v1/orders/mpesa/callback/"


@pytest.fixture
def reconciliation_payment():
    raw_token = secrets.token_urlsafe(32)

    order = Order.objects.create(
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kiambu, Kenya",
        status=Order.Status.PENDING_CONFIRMATION,
        payment_method=Order.PaymentMethod.MPESA,
        payment_status=Order.PaymentStatus.PENDING,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("75.00"),
        delivery_fee_confirmed=True,
        total_amount=Decimal("575.00"),
        payment_access_token_hash=hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest(),
    )

    payment = Payment.objects.create(
        order=order,
        amount=Decimal("575.00"),
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id="merchant-123",
        checkout_request_id="checkout-123",
    )

    order.raw_payment_token = raw_token
    return payment


@pytest.fixture
def successful_callback_payload():
    return {
        "Body": {
            "stkCallback": {
                "MerchantRequestID": "merchant-123",
                "CheckoutRequestID": "checkout-123",
                "ResultCode": 0,
                "ResultDesc": "The service request is processed successfully.",
                "CallbackMetadata": {
                    "Item": [
                        {"Name": "Amount", "Value": 575},
                        {"Name": "MpesaReceiptNumber", "Value": "ABC123XYZ"},
                        {"Name": "TransactionDate", "Value": 20261203095500},
                        {"Name": "PhoneNumber", "Value": 254712345678},
                    ]
                },
            }
        }
    }


def test_customer_can_reconcile_payment_after_temporary_query_failure(
    anon_client,
    reconciliation_payment,
    successful_callback_payload,
    monkeypatch,
):
    payment = reconciliation_payment
    order = payment.order
    query_calls = []

    def query_with_temporary_failure(checkout_request_id):
        query_calls.append(checkout_request_id)

        if len(query_calls) == 1:
            raise MpesaRequestError("Temporary query failure")

        return {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": "checkout-123",
            "result_code": "0",
            "result_description": "The service request is processed successfully.",
        }

    def unexpected_stk_push(**kwargs):
        pytest.fail("Reconciliation must never initiate another STK Push.")

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        query_with_temporary_failure,
    )
    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        unexpected_stk_push,
    )

    # First, receive the callback while STK Query is temporarily unavailable.
    callback_response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert callback_response.status_code == 200

    payment.refresh_from_db()
    order.refresh_from_db()

    # Callback evidence must survive the temporary query failure.
    assert payment.status == Payment.Status.PENDING
    assert payment.callback_result_code == "0"
    assert payment.callback_amount == Decimal("575")
    assert payment.callback_phone_number == "254712345678"
    assert payment.callback_receipt_number == "ABC123XYZ"
    assert order.payment_status == Order.PaymentStatus.PENDING

    # Then the customer retries reconciliation using the same order token.
    reconciliation_url = (
        f"/api/v1/orders/{order.reference}/mpesa/reconcile/"
    )

    response = anon_client.post(
        reconciliation_url,
        {},
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=order.raw_payment_token,
    )

    assert response.status_code == 200
    assert response.data["payment_attempt_status"] == Payment.Status.SUCCESSFUL
    assert response.data["payment_status"] == Order.PaymentStatus.PAID

    payment.refresh_from_db()
    order.refresh_from_db()

    assert payment.status == Payment.Status.SUCCESSFUL
    assert payment.result_code == "0"
    assert payment.mpesa_receipt_number == "ABC123XYZ"
    assert order.payment_status == Order.PaymentStatus.PAID

    # Both queries must use the original checkout request.
    assert query_calls == ["checkout-123", "checkout-123"]

    # The order must not be fulfilled merely because payment succeeded.
    assert order.status == Order.Status.PENDING_CONFIRMATION


def test_guest_cannot_reconcile_without_valid_access_token(
    anon_client,
    reconciliation_payment,
):
    order = reconciliation_payment.order
    url = f"/api/v1/orders/{order.reference}/mpesa/reconcile/"

    response = anon_client.post(url, {}, format="json")

    assert response.status_code == 404
    reconciliation_payment.refresh_from_db()
    assert reconciliation_payment.status == Payment.Status.PENDING


def test_reconciliation_rejects_invalid_guest_access_token(
    anon_client,
    reconciliation_payment,
):
    order = reconciliation_payment.order
    url = f"/api/v1/orders/{order.reference}/mpesa/reconcile/"

    response = anon_client.post(
        url,
        {},
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN="invalid-token",
    )

    assert response.status_code == 404


def test_reconciliation_returns_conflict_without_pending_attempt(
    anon_client,
    reconciliation_payment,
    monkeypatch,
):
    payment = reconciliation_payment
    order = payment.order

    payment.status = Payment.Status.FAILED
    payment.save(update_fields=["status", "updated_at"])

    def unexpected_query(checkout_request_id):
        pytest.fail("No query should run without a pending payment attempt.")

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        unexpected_query,
    )

    url = f"/api/v1/orders/{order.reference}/mpesa/reconcile/"

    response = anon_client.post(
        url,
        {},
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=order.raw_payment_token,
    )

    assert response.status_code == 409
    assert "no pending" in response.data["detail"].lower()
