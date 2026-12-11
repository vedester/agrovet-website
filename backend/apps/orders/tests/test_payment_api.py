import hashlib
import secrets
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.catalog.models import Category
from apps.catalog.tests.helpers import make_product
from apps.inventory.models import StockReservation
from apps.orders.models import Order, OrderItem, Payment
from apps.orders.mpesa import MpesaAPIError, MpesaRequestError


pytestmark = pytest.mark.django_db


@pytest.fixture
def guest_payment_order():
    raw_token = secrets.token_urlsafe(32)

    order = Order.objects.create(
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kiambu, Kenya",
        status=Order.Status.PENDING_CONFIRMATION,
        payment_method=Order.PaymentMethod.MPESA,
        payment_status=Order.PaymentStatus.UNPAID,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("75.00"),
        delivery_fee_confirmed=True,
        total_amount=Decimal("575.00"),
        payment_access_token_hash=hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest(),
    )

    category = Category.objects.create(name="Payment Test Category")
    product = make_product(
        category,
        "PAY-001",
        name="Payment Test Product",
        stock_quantity=10,
    )

    OrderItem.objects.create(
        order=order,
        product=product,
        product_name=product.name,
        sku=product.sku,
        pack_size=product.pack_size,
        quantity=5,
        unit_price=Decimal("100.00"),
        stock_tracked=True,
    )

    order.raw_payment_token = raw_token
    return order


@pytest.fixture
def payment_url(guest_payment_order):
    return f"/api/v1/orders/{guest_payment_order.reference}/mpesa/"


@pytest.fixture
def payment_payload():
    return {"phone_number": "0712345678"}


@pytest.fixture
def configured_mpesa(monkeypatch):
    monkeypatch.setattr(
        "apps.orders.payment_views.validate_configuration",
        lambda: None,
    )

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        lambda **kwargs: {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": "checkout-123",
            "customer_message": "Success. Request accepted.",
        },
    )


def test_guest_can_initiate_payment_with_valid_access_token(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    captured = {}

    def fake_stk_push(**kwargs):
        captured.update(kwargs)
        return {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": "checkout-123",
            "customer_message": "Success. Request accepted.",
        }

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        fake_stk_push,
    )

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 202
    assert response.data["payment_status"] == Order.PaymentStatus.PENDING

    payment = Payment.objects.get(order=guest_payment_order)

    assert payment.amount == Decimal("575.00")
    assert payment.phone_number == "254712345678"
    assert payment.status == Payment.Status.PENDING
    assert payment.merchant_request_id == "merchant-123"
    assert payment.checkout_request_id == "checkout-123"

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.PENDING

    assert captured == {
        "phone_number": "254712345678",
        "amount": Decimal("575.00"),
        "account_reference": "AGV" + guest_payment_order.reference[-9:],
        "description": f"Order {guest_payment_order.reference}",
    }


def test_guest_cannot_initiate_payment_without_access_token(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
    )

    assert response.status_code == 404
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_invalid_guest_access_token_is_rejected(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN="invalid-token",
    )

    assert response.status_code == 404
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_payment_is_rejected_after_order_leaves_pending_confirmation(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    guest_payment_order.status = Order.Status.PROCESSING
    guest_payment_order.save(update_fields=["status"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_payment_is_rejected_until_delivery_fee_is_confirmed(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    guest_payment_order.delivery_fee_confirmed = False
    guest_payment_order.save(update_fields=["delivery_fee_confirmed"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_cash_on_delivery_order_cannot_use_mpesa_endpoint(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    guest_payment_order.payment_method = Order.PaymentMethod.CASH_ON_DELIVERY
    guest_payment_order.save(update_fields=["payment_method"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_already_paid_order_cannot_start_another_payment(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    guest_payment_order.payment_status = Order.PaymentStatus.PAID
    guest_payment_order.save(update_fields=["payment_status"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 409
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_existing_pending_attempt_blocks_duplicate_stk_request(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    Payment.objects.create(
        order=guest_payment_order,
        amount=guest_payment_order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.PENDING,
    )

    guest_payment_order.payment_status = Order.PaymentStatus.PENDING
    guest_payment_order.save(update_fields=["payment_status"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 409
    assert Payment.objects.filter(order=guest_payment_order).count() == 1


def test_pending_order_status_without_pending_attempt_blocks_retry(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
):
    guest_payment_order.payment_status = Order.PaymentStatus.PENDING
    guest_payment_order.save(update_fields=["payment_status"])

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 409
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_invalid_phone_number_does_not_create_payment(
    anon_client,
    guest_payment_order,
    payment_url,
    configured_mpesa,
):
    response = anon_client.post(
        payment_url,
        {"phone_number": "12345"},
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=guest_payment_order).count() == 0


def test_definitive_stk_rejection_releases_reservation(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    def reject_request(**kwargs):
        raise MpesaAPIError("Daraja rejected the STK request.")

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        reject_request,
    )

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 502

    payment = Payment.objects.get(order=guest_payment_order)
    assert payment.status == Payment.Status.FAILED

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.FAILED

    order_item = guest_payment_order.items.get()
    reservation = StockReservation.objects.get(order_item=order_item)

    assert reservation.status == StockReservation.Status.RELEASED
    assert reservation.released_at is not None
    assert reservation.quantity == order_item.quantity

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10


def test_ambiguous_stk_request_keeps_reservation_active(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    def uncertain_request(**kwargs):
        raise MpesaRequestError("The request outcome is uncertain.")

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        uncertain_request,
    )

    response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert response.status_code == 202

    payment = Payment.objects.get(order=guest_payment_order)
    assert payment.status == Payment.Status.PENDING

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.PENDING

    order_item = guest_payment_order.items.get()
    reservation = StockReservation.objects.get(order_item=order_item)

    assert reservation.status == StockReservation.Status.ACTIVE
    assert reservation.released_at is None
    assert reservation.quantity == order_item.quantity

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10


def test_retry_reactivates_existing_reservation_after_definitive_failure(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    def reject_request(**kwargs):
        raise MpesaAPIError("Daraja rejected the first STK request.")

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        reject_request,
    )

    first_response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert first_response.status_code == 502

    order_item = guest_payment_order.items.get()
    original_reservation = StockReservation.objects.get(order_item=order_item)
    original_reservation_id = original_reservation.id

    assert original_reservation.status == StockReservation.Status.RELEASED

    def accept_request(**kwargs):
        return {
            "merchant_request_id": "merchant-retry-001",
            "checkout_request_id": "checkout-retry-001",
            "customer_message": "STK push sent.",
        }

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        accept_request,
    )

    second_response = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )

    assert second_response.status_code == 202
    assert Payment.objects.filter(order=guest_payment_order).count() == 2
    assert Payment.objects.filter(
        order=guest_payment_order,
        status=Payment.Status.FAILED,
    ).count() == 1
    assert Payment.objects.filter(
        order=guest_payment_order,
        status=Payment.Status.PENDING,
    ).count() == 1

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.PENDING

    reservations = StockReservation.objects.filter(order=guest_payment_order)
    assert reservations.count() == 1

    reservation = reservations.get()
    assert reservation.id == original_reservation_id
    assert reservation.status == StockReservation.Status.ACTIVE
    assert reservation.released_at is None
    assert reservation.quantity == order_item.quantity

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10


def _submit_verified_failed_callback(anon_client, order, monkeypatch):
    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: {
            "merchant_request_id": "merchant-123",
            "checkout_request_id": "checkout-123",
            "result_code": "1032",
            "result_description": "Request cancelled by user.",
        },
    )

    payload = {
        "Body": {
            "stkCallback": {
                "MerchantRequestID": "merchant-123",
                "CheckoutRequestID": "checkout-123",
                "ResultCode": 1032,
                "ResultDesc": "Request cancelled by user.",
            }
        }
    }

    return anon_client.post(
        "/api/v1/orders/mpesa/callback/",
        payload,
        format="json",
    )


def test_verified_failed_callback_releases_reservation(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    initiation = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )
    assert initiation.status_code == 202

    order_item = guest_payment_order.items.get()
    reservation = StockReservation.objects.get(order_item=order_item)
    assert reservation.status == StockReservation.Status.ACTIVE

    callback = _submit_verified_failed_callback(
        anon_client,
        guest_payment_order,
        monkeypatch,
    )
    assert callback.status_code == 200

    payment = Payment.objects.get(order=guest_payment_order)
    assert payment.status == Payment.Status.FAILED
    assert payment.callback_result_code == "1032"
    assert payment.result_code == "1032"

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.FAILED

    reservation.refresh_from_db()
    assert reservation.status == StockReservation.Status.RELEASED
    assert reservation.released_at is not None

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10


def test_retry_after_verified_failed_callback_reuses_reservation(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
):
    first_initiation = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )
    assert first_initiation.status_code == 202

    order_item = guest_payment_order.items.get()
    original_reservation = StockReservation.objects.get(order_item=order_item)
    original_reservation_id = original_reservation.id

    callback = _submit_verified_failed_callback(
        anon_client,
        guest_payment_order,
        monkeypatch,
    )
    assert callback.status_code == 200

    original_reservation.refresh_from_db()
    assert original_reservation.status == StockReservation.Status.RELEASED

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.FAILED

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        lambda **kwargs: {
            "merchant_request_id": "merchant-retry-001",
            "checkout_request_id": "checkout-retry-001",
            "customer_message": "Retry accepted.",
        },
    )

    second_initiation = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )
    assert second_initiation.status_code == 202

    assert Payment.objects.filter(order=guest_payment_order).count() == 2
    assert Payment.objects.filter(
        order=guest_payment_order,
        status=Payment.Status.FAILED,
    ).count() == 1
    assert Payment.objects.filter(
        order=guest_payment_order,
        status=Payment.Status.PENDING,
    ).count() == 1

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.PENDING

    reservations = StockReservation.objects.filter(order=guest_payment_order)
    assert reservations.count() == 1

    reservation = reservations.get()
    assert reservation.id == original_reservation_id
    assert reservation.status == StockReservation.Status.ACTIVE
    assert reservation.released_at is None
    assert reservation.quantity == order_item.quantity

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10


def test_late_success_callback_does_not_revive_failed_payment(
    anon_client,
    guest_payment_order,
    payment_url,
    payment_payload,
    configured_mpesa,
    monkeypatch,
    caplog,
):
    import logging

    def reject_request(**kwargs):
        raise MpesaAPIError("Daraja rejected the STK request.")

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        reject_request,
    )

    initiation = anon_client.post(
        payment_url,
        payment_payload,
        format="json",
        HTTP_X_ORDER_PAYMENT_TOKEN=guest_payment_order.raw_payment_token,
    )
    assert initiation.status_code == 502

    payment = Payment.objects.get(order=guest_payment_order)
    assert payment.status == Payment.Status.FAILED

    # Simulate a failed attempt for which the provider identifiers are
    # available, allowing a subsequent callback to be correlated.
    payment.merchant_request_id = "merchant-123"
    payment.checkout_request_id = "checkout-123"
    payment.save(
        update_fields=[
            "merchant_request_id",
            "checkout_request_id",
            "updated_at",
        ]
    )

    order_item = guest_payment_order.items.get()
    reservation = StockReservation.objects.get(order_item=order_item)
    assert reservation.status == StockReservation.Status.RELEASED

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: pytest.fail(
            "A failed payment must not be reconciled automatically."
        ),
    )

    caplog.set_level(
        logging.CRITICAL,
        logger="apps.orders.payment_views",
    )

    late_success_payload = {
        "Body": {
            "stkCallback": {
                "MerchantRequestID": "merchant-123",
                "CheckoutRequestID": "checkout-123",
                "ResultCode": 0,
                "ResultDesc": "The service request is processed successfully.",
                "CallbackMetadata": {
                    "Item": [
                        {"Name": "Amount", "Value": 575},
                        {"Name": "MpesaReceiptNumber", "Value": "LATE123XYZ"},
                        {"Name": "PhoneNumber", "Value": 254712345678},
                    ]
                },
            }
        }
    }

    callback = anon_client.post(
        "/api/v1/orders/mpesa/callback/",
        late_success_payload,
        format="json",
    )
    assert callback.status_code == 200

    payment.refresh_from_db()
    assert payment.status == Payment.Status.FAILED
    assert payment.callback_result_code == "0"
    assert payment.callback_amount == Decimal("575")
    assert payment.callback_phone_number == "254712345678"
    assert payment.callback_receipt_number == "LATE123XYZ"

    guest_payment_order.refresh_from_db()
    assert guest_payment_order.payment_status == Order.PaymentStatus.FAILED

    reservation.refresh_from_db()
    assert reservation.status == StockReservation.Status.RELEASED
    assert reservation.released_at is not None

    order_item.product.refresh_from_db()
    assert order_item.product.stock_quantity == 10

    critical_messages = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.CRITICAL
    ]
    assert any(
        str(payment.pk) in message
        and str(guest_payment_order.pk) in message
        for message in critical_messages
    ), "Expected a critical log identifying the failed payment and order."
