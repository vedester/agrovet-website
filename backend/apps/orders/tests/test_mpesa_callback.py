
# import hashlib
# import secrets
from decimal import Decimal

import pytest
# from rest_framework.test import APIClient

from apps.orders.models import Order, Payment, PaymentCallbackInbox


pytestmark = pytest.mark.django_db

CALLBACK_URL = "/api/v1/orders/mpesa/callback/"


@pytest.fixture
def callback_payment():
    order = Order.objects.create(
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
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
        merchant_request_id="merchant-123",
        checkout_request_id="checkout-123",
    )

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


@pytest.fixture
def successful_query(monkeypatch):
    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": checkout_request_id,
            "result_code": "0",
            "result_description": "The service request is processed successfully.",
        },
    )


def test_verified_callback_marks_payment_and_order_paid(
    anon_client,
    callback_payment,
    successful_callback_payload,
    successful_query,
):
    original_order_status = callback_payment.order.status

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200
    assert response.data["ResultCode"] == 0

    callback_payment.refresh_from_db()
    callback_payment.order.refresh_from_db()

    assert callback_payment.status == Payment.Status.SUCCESSFUL
    assert callback_payment.result_code == "0"
    assert callback_payment.mpesa_receipt_number == "ABC123XYZ"

    assert callback_payment.order.payment_status == Order.PaymentStatus.PAID

    # Payment must not automatically fulfil the order.
    assert callback_payment.order.status == original_order_status


def test_callback_does_not_mark_payment_paid_when_query_fails(
    anon_client,
    callback_payment,
    successful_callback_payload,
    monkeypatch,
):
    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": checkout_request_id,
            "result_code": "1032",
            "result_description": "Request cancelled by user.",
        },
    )

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200

    callback_payment.refresh_from_db()
    callback_payment.order.refresh_from_db()

    assert callback_payment.status == Payment.Status.PENDING
    assert callback_payment.order.payment_status == Order.PaymentStatus.PENDING


def test_callback_keeps_payment_pending_if_query_is_unavailable(
    anon_client,
    callback_payment,
    successful_callback_payload,
    monkeypatch,
):
    from apps.orders.mpesa import MpesaRequestError

    def unavailable_query(checkout_request_id):
        raise MpesaRequestError("Temporary query failure")

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        unavailable_query,
    )

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200

    callback_payment.refresh_from_db()
    callback_payment.order.refresh_from_db()

    assert callback_payment.status == Payment.Status.PENDING
    assert callback_payment.order.payment_status == Order.PaymentStatus.PENDING

    assert callback_payment.callback_result_code == "0"
    assert callback_payment.callback_amount == Decimal("575")
    assert callback_payment.callback_phone_number == "254712345678"
    assert callback_payment.callback_receipt_number == "ABC123XYZ"


def test_callback_amount_mismatch_does_not_mark_payment_paid(
    anon_client,
    callback_payment,
    successful_callback_payload,
    successful_query,
):
    successful_callback_payload["Body"]["stkCallback"]["CallbackMetadata"]["Item"][0][
        "Value"
    ] = 100

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200

    callback_payment.refresh_from_db()
    assert callback_payment.status == Payment.Status.PENDING


def test_callback_phone_mismatch_does_not_mark_payment_paid(
    anon_client,
    callback_payment,
    successful_callback_payload,
    successful_query,
):
    successful_callback_payload["Body"]["stkCallback"]["CallbackMetadata"]["Item"][3][
        "Value"
    ] = 254711111111

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200

    callback_payment.refresh_from_db()
    assert callback_payment.status == Payment.Status.PENDING


def test_callback_merchant_mismatch_is_ignored(
    anon_client,
    callback_payment,
    successful_callback_payload,
    successful_query,
):
    successful_callback_payload["Body"]["stkCallback"][
        "MerchantRequestID"
    ] = "different-merchant"

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200

    callback_payment.refresh_from_db()
    assert callback_payment.status == Payment.Status.PENDING


def test_unknown_checkout_request_does_not_create_payment(
    anon_client,
    successful_callback_payload,
):
    successful_callback_payload["Body"]["stkCallback"][
        "CheckoutRequestID"
    ] = "unknown-checkout"

    response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert response.status_code == 200
    assert Payment.objects.count() == 0


def test_duplicate_successful_callback_is_idempotent(
    anon_client,
    callback_payment,
    successful_callback_payload,
    successful_query,
):
    first_response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    second_response = anon_client.post(
        CALLBACK_URL,
        successful_callback_payload,
        format="json",
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    callback_payment.refresh_from_db()
    callback_payment.order.refresh_from_db()

    assert callback_payment.status == Payment.Status.SUCCESSFUL
    assert callback_payment.mpesa_receipt_number == "ABC123XYZ"
    assert callback_payment.order.payment_status == Order.PaymentStatus.PAID


def test_malformed_callback_is_rejected(anon_client):
    response = anon_client.post(
        CALLBACK_URL,
        {"unexpected": "payload"},
        format="json",
    )

    assert response.status_code == 400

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

