from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from apps.orders.models import Order, Payment


pytestmark = pytest.mark.django_db


@pytest.fixture
def mpesa_order():
    return Order.objects.create(
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kiambu, Kenya",
        payment_method=Order.PaymentMethod.MPESA,
        payment_status=Order.PaymentStatus.PENDING,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("0.00"),
        total_amount=Decimal("500.00"),
    )


def test_payment_attempt_is_created_as_pending(mpesa_order):
    payment = Payment.objects.create(
        order=mpesa_order,
        amount=Decimal("500.00"),
        phone_number="254712345678",
    )

    assert payment.order == mpesa_order
    assert payment.amount == Decimal("500.00")
    assert payment.phone_number == "254712345678"
    assert payment.status == Payment.Status.PENDING
    assert payment.checkout_request_id is None
    assert payment.mpesa_receipt_number is None


def test_order_can_have_multiple_payment_attempts(mpesa_order):
    first = Payment.objects.create(
        order=mpesa_order,
        amount=Decimal("500.00"),
        phone_number="254712345678",
    )
    second = Payment.objects.create(
        order=mpesa_order,
        amount=Decimal("500.00"),
        phone_number="254712345678",
    )

    assert mpesa_order.payments.count() == 2
    assert first.id != second.id


def test_successful_payment_can_store_mpesa_receipt(mpesa_order):
    payment = Payment.objects.create(
        order=mpesa_order,
        amount=Decimal("500.00"),
        phone_number="254712345678",
        status=Payment.Status.SUCCESSFUL,
        merchant_request_id="merchant-123",
        checkout_request_id="checkout-123",
        mpesa_receipt_number="ABC123XYZ",
        result_code="0",
        result_description="Payment completed successfully",
    )

    payment.refresh_from_db()

    assert payment.status == Payment.Status.SUCCESSFUL
    assert payment.mpesa_receipt_number == "ABC123XYZ"
    assert payment.checkout_request_id == "checkout-123"
    assert payment.result_code == "0"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("checkout_request_id", "duplicate-checkout-id"),
        ("mpesa_receipt_number", "DUPLICATE123"),
    ],
)
def test_daraja_identifiers_must_be_unique(mpesa_order, field, value):
    Payment.objects.create(
        order=mpesa_order,
        amount=Decimal("500.00"),
        phone_number="254712345678",
        **{field: value},
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Payment.objects.create(
                order=mpesa_order,
                amount=Decimal("500.00"),
                phone_number="254712345678",
                **{field: value},
            )


@pytest.mark.parametrize("amount", [Decimal("0.00"), Decimal("-1.00")])
def test_payment_amount_must_be_positive(mpesa_order, amount):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Payment.objects.create(
                order=mpesa_order,
                amount=amount,
                phone_number="254712345678",
            )
