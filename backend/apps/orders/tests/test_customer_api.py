import uuid
import hashlib
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.website.models import DeliveryLocation, DeliveryZone

from apps.catalog.models import Category
from apps.catalog.tests.helpers import make_product
from apps.orders.models import Order, OrderDeliveryEvent, OrderItem, OrderStatusHistory
from apps.inventory.models import StockReservation
from apps.accounts.models import CustomerPhoneSession
from django.utils import timezone
from datetime import timedelta


pytestmark = pytest.mark.django_db

CUSTOMER_ORDERS_URL = "/api/v1/orders/"


@pytest.fixture
def customer_user(django_user_model):
    return django_user_model.objects.create_user(
        email="buyer@example.com",
        password="TestPassword123!",
    )


@pytest.fixture
def another_customer(django_user_model):
    return django_user_model.objects.create_user(
        email="another-buyer@example.com",
        password="TestPassword123!",
    )


@pytest.fixture
def customer_client(customer_user):
    client = APIClient()
    client.force_authenticate(user=customer_user)
    return client


@pytest.fixture
def category():
    return Category.objects.create(name="Customer Order Category")


@pytest.fixture
def product(category):
    return make_product(
        category,
        "CUST-001",
        name="Customer Order Product",
        pack_size="1 kg",
        stock_quantity=20,
    )


def checkout_payload(product, **overrides):
    zone, _ = DeliveryZone.objects.get_or_create(
        name="Juja",
    )

    location, _ = DeliveryLocation.objects.get_or_create(
        zone=zone,
        name="Juja Gate C",
        defaults={
            "delivery_fee": Decimal("75.00"),
        },
    )

    payload = {
        "customer_name": "Jane Buyer",
        "customer_email": "jane@example.com",
        "customer_phone": "0712345678",
        "fulfilment_method": Order.FulfilmentMethod.DELIVERY,
        "delivery_location_id": location.id,
        "delivery_address": "Juja, Kiambu, Kenya",
        "delivery_instructions": "Call before delivery.",
        "payment_method": Order.PaymentMethod.MPESA,
        "items": [
            {
                "product_id": product.id,
                "quantity": 2,
            }
        ],
    }
    payload.update(overrides)
    return payload

def post_checkout(client, payload, key=None, **kwargs):
    key = key or uuid.uuid4()
    request_format = kwargs.pop("format", "json")

    return client.post(
        CUSTOMER_ORDERS_URL,
        payload,
        format=request_format,
        HTTP_IDEMPOTENCY_KEY=str(key),
        **kwargs,
    )

def test_guest_can_place_order(anon_client, product):
    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert response.status_code == 201, response.data

    order = Order.objects.get(reference=response.data["order"]["reference"])

    raw_token = response.data["payment_access_token"]
    assert isinstance(raw_token, str)
    assert len(raw_token) >= 40
    assert order.payment_access_token_hash == hashlib.sha256(
        raw_token.encode("utf-8")
    ).hexdigest()
    assert order.payment_access_token_hash != raw_token

    assert order.customer is None
    assert order.customer_name == "Jane Buyer"
    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert order.payment_method == Order.PaymentMethod.MPESA
    assert order.payment_status == Order.PaymentStatus.UNPAID
    assert order.subtotal == product.price * 2
    assert order.fulfilment_method == Order.FulfilmentMethod.DELIVERY
    assert order.delivery_location_id is not None
    assert order.delivery_zone_name == "Juja"
    assert order.delivery_location_name == "Juja Gate C"
    assert order.delivery_fee == Decimal("75.00")
    assert order.delivery_fee_confirmed is True
    assert order.total_amount == order.subtotal + Decimal("75.00")

    item = OrderItem.objects.get(order=order)
    assert item.product == product
    assert item.quantity == 2
    assert item.unit_price == product.price

    reservation = StockReservation.objects.get(order_item=item)
    assert reservation.order == order
    assert reservation.product == product
    assert reservation.quantity == 2
    assert reservation.status == StockReservation.Status.ACTIVE

    history = OrderStatusHistory.objects.get(order=order)
    assert history.from_status == ""
    assert history.to_status == Order.Status.PENDING_CONFIRMATION
    assert history.actor is None

def test_checkout_retry_returns_original_order_and_token(
    anon_client,
    product,
):
    key = uuid.uuid4()
    payload = checkout_payload(product)

    first = post_checkout(anon_client, payload, key=key)
    assert first.status_code == 201, first.data

    second = post_checkout(anon_client, payload, key=key)
    assert second.status_code == 201, second.data

    assert second.data["order"]["reference"] == (
        first.data["order"]["reference"]
    )
    assert second.data["payment_access_token"] == (
        first.data["payment_access_token"]
    )

    assert Order.objects.count() == 1
    assert StockReservation.objects.count() == 1


def test_checkout_retry_returns_original_order_after_location_deactivation(
    anon_client,
    product,
):
    key = uuid.uuid4()
    payload = checkout_payload(product)

    first = post_checkout(anon_client, payload, key=key)
    assert first.status_code == 201, first.data

    original_reference = first.data["order"]["reference"]
    original_token = first.data["payment_access_token"]

    location = DeliveryLocation.objects.get(
        pk=payload["delivery_location_id"]
    )
    location.is_active = False
    location.save(update_fields=["is_active"])

    second = post_checkout(anon_client, payload, key=key)

    assert second.status_code == 201, second.data
    assert second.data["order"]["reference"] == original_reference
    assert second.data["payment_access_token"] == original_token

    assert Order.objects.count() == 1
    assert StockReservation.objects.count() == 1


def test_checkout_rejects_reused_key_with_changed_payload(
    anon_client,
    product,
):
    key = uuid.uuid4()

    first = post_checkout(
        anon_client,
        checkout_payload(product),
        key=key,
    )
    assert first.status_code == 201, first.data

    changed_payload = checkout_payload(
        product,
        customer_name="Different Customer",
    )

    second = post_checkout(
        anon_client,
        changed_payload,
        key=key,
    )

    assert second.status_code == 409
    assert Order.objects.count() == 1
    assert StockReservation.objects.count() == 1


def test_checkout_requires_valid_idempotency_key(
    anon_client,
    product,
):
    response = anon_client.post(
        CUSTOMER_ORDERS_URL,
        checkout_payload(product),
        format="json",
    )

    assert response.status_code == 400
    assert Order.objects.count() == 0

def test_guest_can_view_own_order_with_payment_access_token(
    anon_client,
    product,
):
    checkout_response = post_checkout(
        anon_client,
        checkout_payload(product),
    )
    assert checkout_response.status_code == 201

    reference = checkout_response.data["order"]["reference"]
    raw_token = checkout_response.data["payment_access_token"]

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}{reference}/",
        HTTP_X_ORDER_PAYMENT_TOKEN=raw_token,
    )

    assert response.status_code == 200
    assert response.data["reference"] == reference
    assert response.data["payment_timing"] == Order.PaymentTiming.UPFRONT



def test_guest_can_view_customer_safe_delivery_events(
    anon_client, product, customer_user
):
    checkout_response = post_checkout(
        anon_client,
        checkout_payload(product),
    )
    assert checkout_response.status_code == 201

    reference = checkout_response.data["order"]["reference"]
    token = checkout_response.data["payment_access_token"]
    order = Order.objects.get(reference=reference)

    OrderDeliveryEvent.objects.create(
        order=order,
        event_type=OrderDeliveryEvent.EventType.PREPARING,
        message="Your order is being prepared.",
        actor=customer_user,
    )

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}{reference}/",
        HTTP_X_ORDER_PAYMENT_TOKEN=token,
    )

    assert response.status_code == 200, response.data
    assert len(response.data["delivery_events"]) == 1

    event = response.data["delivery_events"][0]
    assert event["event_type"] == OrderDeliveryEvent.EventType.PREPARING
    assert event["message"] == "Your order is being prepared."
    assert "actor" not in event
    assert "actor_email" not in event


def test_guest_cannot_view_order_without_payment_access_token(
    anon_client,
    product,
):
    checkout_response = post_checkout(
        anon_client,
        checkout_payload(product),
    )
    assert checkout_response.status_code == 201

    reference = checkout_response.data["order"]["reference"]

    response = anon_client.get(f"{CUSTOMER_ORDERS_URL}{reference}/")

    assert response.status_code == 404


def test_guest_cannot_view_order_with_invalid_payment_access_token(
    anon_client,
    product,
):
    checkout_response = post_checkout(
        anon_client,
        checkout_payload(product),
    )
    assert checkout_response.status_code == 201

    reference = checkout_response.data["order"]["reference"]

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}{reference}/",
        HTTP_X_ORDER_PAYMENT_TOKEN="invalid-token",
    )

    assert response.status_code == 404


def test_authenticated_customer_order_is_linked_to_account(
    customer_client,
    customer_user,
    product,
):
    response = post_checkout(
        customer_client,
        checkout_payload(product),
    )

    assert response.status_code == 201, response.data

    order = Order.objects.get(reference=response.data["order"]["reference"])
    assert order.customer == customer_user

    history = OrderStatusHistory.objects.get(order=order)
    assert history.actor == customer_user


def test_customer_cannot_override_server_calculated_prices(
    anon_client,
    product,
):
    payload = checkout_payload(product)
    payload["subtotal"] = "1.00"
    payload["delivery_fee"] = "0.00"
    payload["total_amount"] = "1.00"
    payload["payment_status"] = Order.PaymentStatus.PAID
    payload["status"] = Order.Status.CONFIRMED
    payload["items"][0]["unit_price"] = "0.50"

    response = post_checkout(
        anon_client,
        payload,
    )

    assert response.status_code == 201, response.data

    order = Order.objects.get(reference=response.data["order"]["reference"])

    assert order.subtotal == product.price * 2
    assert order.delivery_fee == Decimal("75.00")
    assert order.delivery_fee_confirmed is True
    assert order.total_amount == order.subtotal + Decimal("75.00")
    assert order.payment_status == Order.PaymentStatus.UNPAID
    assert order.status == Order.Status.PENDING_CONFIRMATION

    item = OrderItem.objects.get(order=order)
    assert item.unit_price == product.price


def test_customer_cannot_order_inactive_product(anon_client, product):
    product.is_active = False
    product.save(update_fields=["is_active"])

    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert response.status_code == 400
    assert not Order.objects.exists()


def test_customer_cannot_order_product_in_inactive_category(
    anon_client,
    category,
    product,
):
    category.is_active = False
    category.save(update_fields=["is_active"])

    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert response.status_code == 400
    assert not Order.objects.exists()


def test_customer_cannot_order_out_of_stock_product(anon_client, product):
    product.stock_quantity = 0
    product.save()

    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )
    assert response.status_code == 400
    assert not Order.objects.exists()


def test_customer_cannot_order_product_without_numerical_stock(
    anon_client,
    product,
):
    product.stock_quantity = None
    product.save(update_fields=["stock_quantity"])

    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert response.status_code == 400
    assert "items" in response.data
    assert not Order.objects.exists()
    assert not StockReservation.objects.exists()


def test_customer_checkout_rejects_insufficient_stock(
    anon_client,
    product,
):
    product.stock_quantity = 1
    product.save(update_fields=["stock_quantity"])

    response = post_checkout(
        anon_client,
        checkout_payload(product),
        format="json",
    )

    assert response.status_code == 400
    assert "items" in response.data
    assert not Order.objects.exists()
    assert not StockReservation.objects.exists()

    product.refresh_from_db()
    assert product.stock_quantity == 1


def test_customer_checkout_rejects_fractional_kes_total(
    anon_client,
    product,
):
    product.price = Decimal("100.25")
    product.save(update_fields=["price"])

    response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert response.status_code == 400
    assert "items" in response.data
    assert not Order.objects.exists()
    assert not StockReservation.objects.exists()


def test_customer_checkout_rejects_cash_on_delivery(anon_client, product):
    response = post_checkout(
        anon_client,
        checkout_payload(
            product,
            payment_method=Order.PaymentMethod.CASH_ON_DELIVERY,
        ),
    )

    assert response.status_code == 400
    assert "payment_method" in response.data
    assert not Order.objects.exists()


def test_customer_can_list_only_their_own_orders(
    customer_client,
    customer_user,
    another_customer,
    product,
):
    own_order = Order.objects.create(
        customer=customer_user,
        customer_name="Jane Buyer",
        customer_email="jane@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kenya",
        payment_method=Order.PaymentMethod.CASH_ON_DELIVERY,
        subtotal=Decimal("100.00"),
        delivery_fee=Decimal("0.00"),
        total_amount=Decimal("100.00"),
    )

    Order.objects.create(
        customer=another_customer,
        customer_name="Another Buyer",
        customer_email="another@example.com",
        customer_phone="0798765432",
        delivery_address="Nairobi, Kenya",
        payment_method=Order.PaymentMethod.CASH_ON_DELIVERY,
        subtotal=Decimal("200.00"),
        delivery_fee=Decimal("0.00"),
        total_amount=Decimal("200.00"),
    )

    response = customer_client.get(f"{CUSTOMER_ORDERS_URL}mine/")

    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["reference"] == own_order.reference


def test_customer_cannot_view_another_customers_order(
    customer_client,
    another_customer,
):
    other_order = Order.objects.create(
        customer=another_customer,
        customer_name="Another Buyer",
        customer_email="another@example.com",
        customer_phone="0798765432",
        delivery_address="Nairobi, Kenya",
        payment_method=Order.PaymentMethod.CASH_ON_DELIVERY,
        subtotal=Decimal("100.00"),
        delivery_fee=Decimal("0.00"),
        total_amount=Decimal("100.00"),
    )

    response = customer_client.get(
        f"{CUSTOMER_ORDERS_URL}{other_order.reference}/"
    )

    assert response.status_code == 404


def test_guest_cannot_access_customer_order_history(anon_client):
    response = anon_client.get(f"{CUSTOMER_ORDERS_URL}mine/")
    assert response.status_code == 401


@pytest.fixture
def delivery_zone():
    return DeliveryZone.objects.create(
        name="Juja",
    )


@pytest.fixture
def delivery_location(delivery_zone):
    return DeliveryLocation.objects.create(
        zone=delivery_zone,
        name="Juja Gate C",
        delivery_fee=Decimal("75.00"),
    )

def test_guest_can_view_order_with_payment_access_token(anon_client, product):
    checkout_response = post_checkout(
        anon_client,
        checkout_payload(product),
    )

    assert checkout_response.status_code == 201

    reference = checkout_response.data["order"]["reference"]
    token = checkout_response.data["payment_access_token"]

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}{reference}/",
        HTTP_X_ORDER_PAYMENT_TOKEN=token,
    )

    assert response.status_code == 200
    assert response.data["reference"] == reference
    assert response.data["payment_timing"] == Order.PaymentTiming.UPFRONT


PHONE_ORDER_LIST_URL = (
    f"{CUSTOMER_ORDERS_URL}customer/phone/mine/"
)


@pytest.fixture
def phone_session():
    raw_token = "test-customer-phone-session-token"
    session = CustomerPhoneSession.objects.create(
        phone_number="254712345678",
        email="phone-customer@example.com",
        token_hash=hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest(),
        expires_at=timezone.now() + timedelta(days=30),
    )
    return raw_token, session


def make_phone_order(
    phone,
    name="Phone Customer",
    email="phone-customer@example.com",
):
    return Order.objects.create(
        customer_name=name,
        customer_email=email,
        customer_phone=phone,
        customer_phone_normalized=phone,
        delivery_address="Juja, Kenya",
        payment_method=Order.PaymentMethod.MPESA,
        subtotal=Decimal("100.00"),
        delivery_fee=Decimal("75.00"),
        delivery_fee_confirmed=True,
        total_amount=Decimal("175.00"),
    )


def test_phone_session_lists_only_orders_for_its_phone(
    anon_client,
    phone_session,
):
    raw_token, _ = phone_session

    own_order = make_phone_order("254712345678")
    make_phone_order("254798765432", name="Different Customer")

    response = anon_client.get(
        PHONE_ORDER_LIST_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 200, response.data
    assert response.data["count"] == 1
    assert response.data["results"][0]["reference"] == own_order.reference


def test_phone_session_cannot_access_orders_with_same_phone_but_different_email(
    anon_client,
    phone_session,
):
    raw_token, _ = phone_session

    own_order = make_phone_order("254712345678")
    other_order = make_phone_order(
        "254712345678",
        name="Different Email Customer",
        email="different@example.com",
    )

    list_response = anon_client.get(
        PHONE_ORDER_LIST_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert list_response.status_code == 200, list_response.data
    assert list_response.data["count"] == 1
    assert list_response.data["results"][0]["reference"] == own_order.reference

    detail_response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}customer/phone/{other_order.reference}/",
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert detail_response.status_code == 404


def test_phone_session_can_view_own_order_detail(
    anon_client,
    phone_session,
):
    raw_token, _ = phone_session
    order = make_phone_order("254712345678")

    OrderDeliveryEvent.objects.create(
        order=order,
        event_type=OrderDeliveryEvent.EventType.PREPARING,
        message="Your order is being prepared.",
    )

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}customer/phone/{order.reference}/",
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 200, response.data
    assert response.data["reference"] == order.reference
    assert len(response.data["delivery_events"]) == 1
    assert response.data["delivery_events"][0]["message"] == (
        "Your order is being prepared."
    )


def test_phone_session_cannot_view_another_phone_order(
    anon_client,
    phone_session,
):
    raw_token, _ = phone_session
    other_order = make_phone_order("254798765432")

    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}customer/phone/{other_order.reference}/",
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 404


def test_phone_order_history_requires_session(anon_client):
    response = anon_client.get(PHONE_ORDER_LIST_URL)
    assert response.status_code == 401


def test_phone_order_history_rejects_invalid_session(anon_client):
    response = anon_client.get(
        PHONE_ORDER_LIST_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION="invalid-session",
    )
    assert response.status_code == 401


def test_phone_order_history_rejects_expired_session(
    anon_client,
    phone_session,
):
    raw_token, session = phone_session
    session.expires_at = timezone.now() - timedelta(seconds=1)
    session.save(update_fields=["expires_at"])

    response = anon_client.get(
        PHONE_ORDER_LIST_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 401


def test_phone_order_history_rejects_revoked_session(
    anon_client,
    phone_session,
):
    raw_token, session = phone_session
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])

    response = anon_client.get(
        PHONE_ORDER_LIST_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 401


def test_phone_session_does_not_replace_guest_payment_token(
    anon_client,
    phone_session,
):
    raw_token, _ = phone_session
    order = make_phone_order("254712345678")

    # The phone session is deliberately not accepted by the existing
    # guest order-detail endpoint.
    response = anon_client.get(
        f"{CUSTOMER_ORDERS_URL}{order.reference}/",
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 404
