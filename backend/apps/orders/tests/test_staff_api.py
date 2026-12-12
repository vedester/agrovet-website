from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.tests.helpers import make_product
from apps.inventory.models import InventoryMovement, StockReservation
from apps.orders.models import Order, OrderDeliveryEvent, OrderItem, OrderStatusHistory, Payment


pytestmark = pytest.mark.django_db

ORDERS_URL = "/api/v1/admin/orders/"


@pytest.fixture
def staff_user(django_user_model):
    return django_user_model.objects.create_user(
        email="orders-staff@example.com",
        password="TestPassword123!",
        is_staff=True,
    )


@pytest.fixture
def staff_client(staff_user):
    client = APIClient()
    client.force_authenticate(user=staff_user)
    return client


@pytest.fixture
def customer(django_user_model):
    return django_user_model.objects.create_user(
        email="customer@example.com",
        password="TestPassword123!",
    )


@pytest.fixture
def category(db):
    from apps.catalog.models import Category

    return Category.objects.create(name="Order Test Category")


@pytest.fixture
def product(category):
    return make_product(
        category,
        "ORD-001",
        name="Order Test Product",
        pack_size="1 kg",
    )


def make_order(customer, product, *, quantity=2, stock_tracked=True,
    payment_timing=Order.PaymentTiming.ON_DELIVERY,):
    order = Order.objects.create(
        customer=customer,
        customer_name="Test Customer",
        customer_email="customer@example.com",
        customer_phone="0712345678",
        delivery_address="Juja, Kenya",
        delivery_instructions="Call on arrival",
        payment_method=Order.PaymentMethod.MPESA,
        payment_timing=payment_timing,
        subtotal=Decimal("200.00"),
        delivery_fee=Decimal("50.00"),
        total_amount=Decimal("250.00"),
    )

    item = OrderItem.objects.create(
        order=order,
        product=product,
        product_name=product.name,
        sku=product.sku,
        pack_size=product.pack_size,
        quantity=quantity,
        unit_price=Decimal("100.00"),
        stock_tracked=stock_tracked,
    )

    return order, item


def test_order_list_requires_staff_access():
    anonymous_response = APIClient().get(ORDERS_URL)

    regular_client = APIClient()
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(
        email="regular@example.com",
        password="TestPassword123!",
    )
    regular_client.force_authenticate(user=user)

    regular_response = regular_client.get(ORDERS_URL)

    assert anonymous_response.status_code == 401
    assert regular_response.status_code == 403


def test_staff_can_list_orders(staff_client, customer, product):
    order, _ = make_order(customer, product)

    response = staff_client.get(ORDERS_URL)

    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["id"] == order.id
    assert response.data["results"][0]["reference"] == order.reference
    assert response.data["results"][0]["item_count"] == 1


def test_order_list_searches_reference_and_customer_details(
    staff_client, customer, product
):
    matching, _ = make_order(customer, product)
    make_order(customer, product)

    response = staff_client.get(
        ORDERS_URL,
        {"search": matching.reference},
    )

    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["id"] == matching.id

    response = staff_client.get(
        ORDERS_URL,
        {"search": "0712345678"},
    )

    assert response.data["count"] == 2


def test_order_list_filters_by_status_and_payment_status(
    staff_client, customer, product
):
    pending, _ = make_order(customer, product)
    cancelled, _ = make_order(customer, product)
    cancelled.status = Order.Status.CANCELLED
    cancelled.payment_status = Order.PaymentStatus.PAID
    cancelled.save(update_fields=["status", "payment_status"])

    response = staff_client.get(
        ORDERS_URL,
        {"status": Order.Status.PENDING_CONFIRMATION},
    )

    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["id"] == pending.id

    response = staff_client.get(
        ORDERS_URL,
        {"payment_status": Order.PaymentStatus.PAID},
    )

    assert response.data["count"] == 1
    assert response.data["results"][0]["id"] == cancelled.id


def test_order_list_supports_page_size(staff_client, customer, product):
    for _ in range(3):
        make_order(customer, product)

    response = staff_client.get(
        ORDERS_URL,
        {"page_size": 2},
    )

    assert response.status_code == 200
    assert response.data["count"] == 3
    assert len(response.data["results"]) == 2
    assert response.data["next"] is not None


def test_staff_can_view_order_details(
    staff_client, customer, product
):
    order, item = make_order(customer, product)

    OrderStatusHistory.objects.create(
        order=order,
        from_status="",
        to_status=Order.Status.PENDING_CONFIRMATION,
        note="Order received",
    )

    response = staff_client.get(f"{ORDERS_URL}{order.id}/")

    assert response.status_code == 200
    assert response.data["reference"] == order.reference
    assert response.data["customer_name"] == "Test Customer"
    assert response.data["delivery_address"] == "Juja, Kenya"
    assert len(response.data["items"]) == 1
    assert response.data["items"][0]["id"] == item.id
    assert response.data["items"][0]["line_total"] == "200.00"
    assert len(response.data["status_history"]) == 1

    history_entry = response.data["status_history"][0]
    assert history_entry["from_status"] == ""
    assert history_entry["from_status_label"] == "Order placed"
    assert history_entry["to_status"] == Order.Status.PENDING_CONFIRMATION
    assert history_entry["to_status_label"] == "Pending confirmation"



def test_staff_can_update_delivery_eta_and_record_event(
    staff_client, staff_user, customer, product
):
    order, _ = make_order(customer, product)
    start = timezone.localdate() + timedelta(days=3)
    end = timezone.localdate() + timedelta(days=4)

    response = staff_client.patch(
        f"{ORDERS_URL}{order.id}/delivery/",
        {
            "delivery_speed": Order.DeliverySpeed.STANDARD,
            "estimated_delivery_start": start.isoformat(),
            "estimated_delivery_end": end.isoformat(),
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    event = OrderDeliveryEvent.objects.get(order=order)

    assert order.delivery_speed == Order.DeliverySpeed.STANDARD
    assert order.estimated_delivery_start == start
    assert order.estimated_delivery_end == end
    assert event.event_type == OrderDeliveryEvent.EventType.ETA_UPDATED
    assert event.actor == staff_user
    assert event.estimated_delivery_start == start
    assert event.estimated_delivery_end == end
    assert response.data["order"]["delivery_events"][0]["event_type"] == (
        OrderDeliveryEvent.EventType.ETA_UPDATED
    )


def test_staff_cannot_set_eta_end_before_start(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)
    start = timezone.localdate() + timedelta(days=4)
    end = timezone.localdate() + timedelta(days=3)

    response = staff_client.patch(
        f"{ORDERS_URL}{order.id}/delivery/",
        {
            "delivery_speed": Order.DeliverySpeed.EXPRESS,
            "estimated_delivery_start": start.isoformat(),
            "estimated_delivery_end": end.isoformat(),
        },
        format="json",
    )

    assert response.status_code == 400
    order.refresh_from_db()
    assert order.delivery_speed == ""
    assert order.estimated_delivery_start is None
    assert order.estimated_delivery_end is None
    assert not OrderDeliveryEvent.objects.filter(order=order).exists()


def test_staff_cannot_record_dispatch_before_order_is_processing(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/delivery/events/",
        {
            "event_type": OrderDeliveryEvent.EventType.DISPATCHED,
            "message": "Your order has been dispatched.",
        },
        format="json",
    )

    assert response.status_code == 400
    assert not OrderDeliveryEvent.objects.filter(order=order).exists()


def test_staff_cannot_record_collection_milestone_for_delivery_order(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)
    order.status = Order.Status.PROCESSING
    order.save(update_fields=["status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/delivery/events/",
        {
            "event_type": OrderDeliveryEvent.EventType.READY_FOR_COLLECTION,
            "message": "Your order is ready for collection.",
        },
        format="json",
    )

    assert response.status_code == 400
    assert not OrderDeliveryEvent.objects.filter(order=order).exists()


def test_order_detail_returns_404_for_unknown_order(staff_client):
    response = staff_client.get(f"{ORDERS_URL}999999/")

    assert response.status_code == 404


def test_staff_can_confirm_order_and_reserve_stock(
    staff_client, staff_user, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])
    order, item = make_order(customer, product, quantity=3)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED, "delivery_fee": "75.00"},
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    product.refresh_from_db()

    reservation = StockReservation.objects.get(order_item=item)

    assert order.status == Order.Status.CONFIRMED
    assert order.confirmed_by_id == staff_user.id
    assert order.confirmed_at is not None
    assert order.delivery_fee == Decimal("75.00")
    assert order.delivery_fee_confirmed is True
    assert order.total_amount == Decimal("275.00")
    assert product.stock_quantity == 10
    assert reservation.quantity == 3
    assert reservation.status == StockReservation.Status.ACTIVE
    assert OrderStatusHistory.objects.filter(
        order=order,
        to_status=Order.Status.CONFIRMED,
    ).exists()


def test_upfront_unpaid_order_cannot_be_confirmed(
    staff_client, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    order, _ = make_order(
        customer,
        product,
        payment_timing=Order.PaymentTiming.UPFRONT,
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "Upfront payment must be verified" in str(response.data)

    order.refresh_from_db()

    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert order.payment_status == Order.PaymentStatus.UNPAID
    assert not StockReservation.objects.filter(order=order).exists()
    assert not OrderStatusHistory.objects.filter(order=order).exists()


def test_upfront_paid_order_can_be_confirmed_without_changing_fee(
    staff_client, staff_user, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    order, item = make_order(
        customer,
        product,
        payment_timing=Order.PaymentTiming.UPFRONT,
    )

    order.delivery_fee_confirmed = True
    order.payment_status = Order.PaymentStatus.PAID
    order.save(
        update_fields=["delivery_fee_confirmed", "payment_status"]
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED},
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()

    assert order.status == Order.Status.CONFIRMED
    assert order.confirmed_by_id == staff_user.id
    assert order.payment_status == Order.PaymentStatus.PAID
    assert order.delivery_fee == Decimal("50.00")
    assert order.total_amount == Decimal("250.00")
    assert StockReservation.objects.filter(
        order_item=item,
        status=StockReservation.Status.ACTIVE,
    ).exists()


def test_on_delivery_unpaid_order_can_be_confirmed(
    staff_client, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    order, _ = make_order(
        customer,
        product,
        payment_timing=Order.PaymentTiming.ON_DELIVERY,
    )

    order.delivery_fee_confirmed = True
    order.save(update_fields=["delivery_fee_confirmed"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED},
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()

    assert order.status == Order.Status.CONFIRMED
    assert order.payment_status == Order.PaymentStatus.UNPAID
def test_confirmation_requires_delivery_fee(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED},
        format="json",
    )

    assert response.status_code == 400
    assert "delivery_fee" in response.data

    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert order.delivery_fee_confirmed is False


@pytest.mark.parametrize("invalid_fee", ["-1.00", "-0.01"])
def test_confirmation_rejects_negative_delivery_fee(
    staff_client, customer, product, invalid_fee
):
    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": invalid_fee,
        },
        format="json",
    )

    assert response.status_code == 400
    assert "delivery_fee" in response.data

    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert order.delivery_fee == Decimal("50.00")
    assert order.delivery_fee_confirmed is False


def test_delivery_fee_cannot_be_changed_after_confirmation(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    confirmed = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
        },
        format="json",
    )
    assert confirmed.status_code == 200, confirmed.data

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.PROCESSING,
            "delivery_fee": "100.00",
        },
        format="json",
    )

    assert response.status_code == 400

    order.refresh_from_db()
    assert order.delivery_fee == Decimal("75.00")
    assert order.total_amount == Decimal("275.00")


def test_confirmation_rejects_insufficient_stock(
    staff_client, customer, product
):
    product.stock_quantity = 1
    product.save(update_fields=["stock_quantity"])
    order, _ = make_order(customer, product, quantity=3)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED, "delivery_fee": "75.00"},
        format="json",
    )

    assert response.status_code == 400

    order.refresh_from_db()

    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert order.delivery_fee == Decimal("50.00")
    assert order.delivery_fee_confirmed is False
    assert order.total_amount == Decimal("250.00")
    assert not StockReservation.objects.filter(order=order).exists()
    assert not OrderStatusHistory.objects.filter(order=order).exists()


def test_manual_stock_requires_explicit_verification(
    staff_client, customer, product
):
    order, _ = make_order(
        customer,
        product,
        stock_tracked=False,
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
        },
        format="json",
    )

    assert response.status_code == 400
    assert order.status == Order.Status.PENDING_CONFIRMATION

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
            "manual_stock_verified": True,
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()

    assert order.status == Order.Status.CONFIRMED
    assert not StockReservation.objects.filter(order=order).exists()


def test_mixed_order_reserves_only_tracked_items(
    staff_client, customer, product, category
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    manual_product = make_product(
        category,
        "ORD-002",
        name="Manual Stock Product",
    )

    order, tracked_item = make_order(
        customer,
        product,
        quantity=3,
        stock_tracked=True,
    )

    OrderItem.objects.create(
        order=order,
        product=manual_product,
        product_name=manual_product.name,
        sku=manual_product.sku,
        pack_size=manual_product.pack_size,
        quantity=2,
        unit_price=Decimal("100.00"),
        stock_tracked=False,
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
            "manual_stock_verified": True,
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    assert StockReservation.objects.filter(
        order_item=tracked_item,
        status=StockReservation.Status.ACTIVE,
    ).exists()

    assert StockReservation.objects.filter(order=order).count() == 1


@pytest.mark.parametrize(
    "to_status",
    [Order.Status.REJECTED, Order.Status.CANCELLED],
)
def test_pending_payment_blocks_rejection_and_cancellation(
    staff_client, staff_user, customer, product, to_status
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])
    order, item = make_order(customer, product, quantity=3)

    if to_status == Order.Status.CANCELLED:
        confirmed = staff_client.post(
            f"{ORDERS_URL}{order.id}/transition/",
            {
                "to_status": Order.Status.CONFIRMED,
                "delivery_fee": "50.00",
            },
            format="json",
        )
        assert confirmed.status_code == 200, confirmed.data
    else:
        from apps.inventory.services import reserve_order_stock

        reserve_order_stock(order_id=order.id, actor=staff_user)

    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id=f"pending-merchant-{order.id}",
        checkout_request_id=f"pending-checkout-{order.id}",
    )
    order.payment_status = Order.PaymentStatus.PENDING
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": to_status,
            "note": "Attempted order closure.",
        },
        format="json",
    )

    assert response.status_code == 400, response.data

    order.refresh_from_db()
    assert order.status != to_status
    assert StockReservation.objects.filter(
        order_item=item,
        status=StockReservation.Status.ACTIVE,
    ).exists()


def test_successful_payment_attempt_blocks_rejection(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.SUCCESSFUL,
        merchant_request_id=f"success-merchant-{order.id}",
        checkout_request_id=f"success-checkout-{order.id}",
    )
    order.payment_status = Order.PaymentStatus.PAID
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.REJECTED,
            "note": "Attempted rejection.",
        },
        format="json",
    )

    assert response.status_code == 400, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_CONFIRMATION


def test_older_successful_attempt_is_not_hidden_by_latest_failure(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.SUCCESSFUL,
        merchant_request_id=f"old-success-merchant-{order.id}",
        checkout_request_id=f"old-success-checkout-{order.id}",
    )
    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.FAILED,
        merchant_request_id=f"new-failed-merchant-{order.id}",
        checkout_request_id=f"new-failed-checkout-{order.id}",
    )

    order.payment_status = Order.PaymentStatus.FAILED
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.REJECTED,
            "note": "Attempted rejection.",
        },
        format="json",
    )

    assert response.status_code == 400, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_CONFIRMATION


def test_failed_only_payment_attempt_allows_cancellation(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.FAILED,
        merchant_request_id=f"failed-merchant-{order.id}",
        checkout_request_id=f"failed-checkout-{order.id}",
    )
    order.payment_status = Order.PaymentStatus.FAILED
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CANCELLED,
            "note": "Payment attempt failed.",
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.CANCELLED


def test_review_age_levels_use_24_and_48_hour_thresholds(
    staff_client, customer, product
):
    now = timezone.now()
    normal, _ = make_order(customer, product)
    warning, _ = make_order(customer, product)
    escalated, _ = make_order(customer, product)

    Order.objects.filter(pk=normal.pk).update(
        created_at=now - timedelta(hours=23)
    )
    Order.objects.filter(pk=warning.pk).update(
        created_at=now - timedelta(hours=24)
    )
    Order.objects.filter(pk=escalated.pk).update(
        created_at=now - timedelta(hours=48)
    )

    response = staff_client.get(ORDERS_URL)

    assert response.status_code == 200
    levels = {
        item["id"]: item["review_age_level"]
        for item in response.data["results"]
    }

    assert levels[normal.id] == "normal"
    assert levels[warning.id] == "warning"
    assert levels[escalated.id] == "escalated"


def test_overdue_filter_applies_before_pagination(
    staff_client, customer, product
):
    normal, _ = make_order(customer, product)
    warning, _ = make_order(customer, product)
    escalated, _ = make_order(customer, product)

    now = timezone.now()

    Order.objects.filter(pk=normal.pk).update(
        created_at=now - timedelta(hours=10)
    )
    Order.objects.filter(pk=warning.pk).update(
        created_at=now - timedelta(hours=30)
    )
    Order.objects.filter(pk=escalated.pk).update(
        created_at=now - timedelta(hours=50)
    )

    warning_response = staff_client.get(
        ORDERS_URL,
        {"overdue": "warning", "page_size": 1},
    )
    escalated_response = staff_client.get(
        ORDERS_URL,
        {"overdue": "escalated"},
    )

    assert warning_response.status_code == 200
    assert warning_response.data["count"] == 1
    assert len(warning_response.data["results"]) == 1
    assert warning_response.data["results"][0]["id"] == warning.id

    assert escalated_response.status_code == 200
    assert escalated_response.data["count"] == 1
    assert escalated_response.data["results"][0]["id"] == escalated.id


def test_invalid_overdue_filter_is_rejected(staff_client):
    response = staff_client.get(
        ORDERS_URL,
        {"overdue": "invalid"},
    )

    assert response.status_code == 400


def test_rejection_requires_reason_and_records_it(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.REJECTED},
        format="json",
    )

    assert response.status_code == 400

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.REJECTED,
            "note": "Product is unavailable.",
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()

    assert order.status == Order.Status.REJECTED
    assert order.cancellation_reason == "Product is unavailable."
    assert OrderStatusHistory.objects.filter(
        order=order,
        to_status=Order.Status.REJECTED,
        note="Product is unavailable.",
    ).exists()


def test_cancellation_releases_reservations(
    staff_client, staff_user, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])
    order, item = make_order(customer, product, quantity=3)

    confirmed = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CONFIRMED, "delivery_fee": "75.00"},
        format="json",
    )
    assert confirmed.status_code == 200, confirmed.data

    cancelled = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CANCELLED,
            "note": "Customer requested cancellation.",
        },
        format="json",
    )

    assert cancelled.status_code == 200, cancelled.data

    order.refresh_from_db()
    product.refresh_from_db()
    reservation = StockReservation.objects.get(order_item=item)

    assert order.status == Order.Status.CANCELLED
    assert order.cancellation_reason == "Customer requested cancellation."
    assert product.stock_quantity == 10
    assert reservation.status == StockReservation.Status.RELEASED
    assert InventoryMovement.objects.filter(
        order=order,
        movement_type=InventoryMovement.MovementType.RELEASE,
    ).exists()


def test_delivery_consumes_reserved_physical_stock(
    staff_client, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])
    order, item = make_order(customer, product, quantity=3)

    transitions = [
        (Order.Status.CONFIRMED, {"delivery_fee": "75.00"}),
        (Order.Status.PROCESSING, {}),
        (Order.Status.OUT_FOR_DELIVERY, {}),
        (Order.Status.DELIVERED, {}),
    ]

    for to_status, extra in transitions:
        response = staff_client.post(
            f"{ORDERS_URL}{order.id}/transition/",
            {"to_status": to_status, **extra},
            format="json",
        )
        assert response.status_code == 200, response.data

    order.refresh_from_db()
    product.refresh_from_db()
    reservation = StockReservation.objects.get(order_item=item)

    assert order.status == Order.Status.DELIVERED
    assert order.delivered_at is not None
    assert product.stock_quantity == 7
    assert reservation.status == StockReservation.Status.CONSUMED
    assert InventoryMovement.objects.filter(
        order=order,
        movement_type=InventoryMovement.MovementType.SALE,
    ).exists()


def test_invalid_transition_does_not_change_order(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.DELIVERED},
        format="json",
    )

    assert response.status_code == 400

    order.refresh_from_db()

    assert order.status == Order.Status.PENDING_CONFIRMATION
    assert not OrderStatusHistory.objects.filter(order=order).exists()


def test_completed_order_cannot_transition_again(
    staff_client, customer, product
):
    order, _ = make_order(customer, product)
    order.status = Order.Status.COMPLETED
    order.save(update_fields=["status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.CANCELLED, "note": "Too late"},
        format="json",
    )

    assert response.status_code == 400

    order.refresh_from_db()
    assert order.status == Order.Status.COMPLETED


def test_transition_does_not_allow_payment_status_changes(
    staff_client, customer, product
):
    product.stock_quantity = 10
    product.save(update_fields=["stock_quantity"])

    order, _ = make_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {
            "to_status": Order.Status.CONFIRMED,
            "delivery_fee": "75.00",
            "payment_status": Order.PaymentStatus.PAID,
        },
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    assert order.payment_status == Order.PaymentStatus.UNPAID


def make_delivery_payment_order(customer, product):
    order, item = make_order(customer, product)

    order.payment_timing = Order.PaymentTiming.ON_DELIVERY
    order.status = Order.Status.DELIVERED
    order.delivery_fee_confirmed = True
    order.save(
        update_fields=[
            "payment_timing",
            "status",
            "delivery_fee_confirmed",
        ]
    )

    return order, item


def test_unpaid_on_delivery_mpesa_order_cannot_be_completed(
    staff_client, customer, product
):
    order, _ = make_delivery_payment_order(customer, product)

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.COMPLETED},
        format="json",
    )

    assert response.status_code == 400, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.DELIVERED
    assert order.payment_status == Order.PaymentStatus.UNPAID
    assert order.completed_at is None
    assert not OrderStatusHistory.objects.filter(order=order).exists()


def test_paid_on_delivery_mpesa_order_can_be_completed(
    staff_client, customer, product
):
    order, _ = make_delivery_payment_order(customer, product)
    order.payment_status = Order.PaymentStatus.PAID
    order.save(update_fields=["payment_status"])

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/transition/",
        {"to_status": Order.Status.COMPLETED},
        format="json",
    )

    assert response.status_code == 200, response.data

    order.refresh_from_db()
    assert order.status == Order.Status.COMPLETED
    assert order.payment_status == Order.PaymentStatus.PAID
    assert order.completed_at is not None
    assert OrderStatusHistory.objects.filter(
        order=order,
        from_status=Order.Status.DELIVERED,
        to_status=Order.Status.COMPLETED,
    ).exists()


def test_staff_can_request_mpesa_payment_after_delivery(
    staff_client, customer, product, monkeypatch
):
    order, _ = make_delivery_payment_order(customer, product)
    captured = {}

    monkeypatch.setattr(
        "apps.orders.payment_views.validate_configuration",
        lambda: None,
    )

    def fake_stk_push(**kwargs):
        captured.update(kwargs)
        return {
            "merchant_request_id": "delivery-merchant-123",
            "checkout_request_id": "delivery-checkout-123",
            "customer_message": "Payment request accepted.",
        }

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        fake_stk_push,
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/payment/request/",
        {},
        format="json",
    )

    assert response.status_code == 202, response.data

    payment = Payment.objects.get(order=order)

    assert payment.amount == Decimal("250.00")
    assert payment.phone_number == "254712345678"
    assert payment.status == Payment.Status.PENDING
    assert payment.merchant_request_id == "delivery-merchant-123"
    assert payment.checkout_request_id == "delivery-checkout-123"

    order.refresh_from_db()

    assert order.payment_status == Order.PaymentStatus.PENDING
    assert order.status == Order.Status.DELIVERED

    assert captured == {
        "phone_number": "254712345678",
        "amount": Decimal("250.00"),
        "account_reference": "AGV" + order.reference[-9:],
        "description": f"Order {order.reference}",
    }


def test_staff_cannot_request_payment_before_delivery(
    staff_client, customer, product, monkeypatch
):
    order, _ = make_delivery_payment_order(customer, product)
    order.status = Order.Status.PROCESSING
    order.save(update_fields=["status"])

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        lambda **kwargs: pytest.fail(
            "STK Push must not be initiated before delivery."
        ),
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/payment/request/",
        {},
        format="json",
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=order).count() == 0

    order.refresh_from_db()
    assert order.payment_status == Order.PaymentStatus.UNPAID


def test_staff_cannot_use_delivery_payment_for_upfront_order(
    staff_client, customer, product, monkeypatch
):
    order, _ = make_delivery_payment_order(customer, product)
    order.payment_timing = Order.PaymentTiming.UPFRONT
    order.save(update_fields=["payment_timing"])

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        lambda **kwargs: pytest.fail(
            "Upfront orders must not use the delivery payment endpoint."
        ),
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/payment/request/",
        {},
        format="json",
    )

    assert response.status_code == 400
    assert Payment.objects.filter(order=order).count() == 0


def test_staff_cannot_request_duplicate_pending_delivery_payment(
    staff_client, customer, product, monkeypatch
):
    order, _ = make_delivery_payment_order(customer, product)
    order.payment_status = Order.PaymentStatus.PENDING
    order.save(update_fields=["payment_status"])

    Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id="existing-merchant",
        checkout_request_id="existing-checkout",
    )

    monkeypatch.setattr(
        "apps.orders.payment_views.initiate_stk_push",
        lambda **kwargs: pytest.fail(
            "A second STK Push must not be initiated."
        ),
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/payment/request/",
        {},
        format="json",
    )

    assert response.status_code == 409
    assert Payment.objects.filter(order=order).count() == 1


def test_staff_reconciliation_marks_delivery_payment_paid_without_changing_status(
    staff_client, customer, product, monkeypatch
):
    order, _ = make_delivery_payment_order(customer, product)
    order.payment_status = Order.PaymentStatus.PENDING
    order.save(update_fields=["payment_status"])

    payment = Payment.objects.create(
        order=order,
        amount=order.total_amount,
        phone_number="254712345678",
        status=Payment.Status.PENDING,
        merchant_request_id="delivery-merchant-123",
        checkout_request_id="delivery-checkout-123",
        callback_result_code="0",
        callback_amount=Decimal("250.00"),
        callback_phone_number="254712345678",
        callback_receipt_number="QWE123ABC",
    )

    monkeypatch.setattr(
        "apps.orders.payment_views.query_stk_push",
        lambda checkout_request_id: {
            "merchant_request_id": "delivery-merchant-123",
            "checkout_request_id": "delivery-checkout-123",
            "result_code": "0",
            "result_description": "The service request is processed successfully.",
        },
    )

    response = staff_client.post(
        f"{ORDERS_URL}{order.id}/payment/reconcile/",
        {},
        format="json",
    )

    assert response.status_code == 200, response.data

    payment.refresh_from_db()
    order.refresh_from_db()

    assert payment.status == Payment.Status.SUCCESSFUL
    assert payment.mpesa_receipt_number == "QWE123ABC"
    assert order.payment_status == Order.PaymentStatus.PAID
    assert order.status == Order.Status.DELIVERED
