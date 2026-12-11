from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.inventory.services import (
    consume_order_stock,
    release_order_stock,
    reserve_order_stock,
)
from apps.orders.models import Order, OrderStatusHistory, Payment


ALLOWED_TRANSITIONS = {
    Order.Status.PENDING_CONFIRMATION: {
        Order.Status.CONFIRMED,
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    },
    Order.Status.CONFIRMED: {
        Order.Status.PROCESSING,
        Order.Status.CANCELLED,
    },
    Order.Status.PROCESSING: {
        Order.Status.OUT_FOR_DELIVERY,
        Order.Status.CANCELLED,
    },
    Order.Status.OUT_FOR_DELIVERY: {
        Order.Status.DELIVERED,
    },
    Order.Status.DELIVERED: {
        Order.Status.COMPLETED,
    },
    Order.Status.COMPLETED: set(),
    Order.Status.CANCELLED: set(),
    Order.Status.REJECTED: set(),
}


@transaction.atomic
def transition_order_status(
    *,
    order_id,
    to_status,
    actor,
    note="",
    manual_stock_verified=False,
    delivery_fee=None,
):
    """
    Perform a valid order status transition.

    Stock reservations, stock consumption, order updates, and status
    history are committed or rolled back together.
    """
    order = (
        Order.objects.select_for_update()
        .get(pk=order_id)
    )

    note = (note or "").strip()

    valid_statuses = Order.Status.values

    if to_status not in valid_statuses:
        raise ValidationError("The requested order status is invalid.")

    current_status = order.status

    # Remember whether checkout or an earlier operation already confirmed
    # the delivery fee. This value must not change during this transition.
    delivery_fee_was_confirmed = order.delivery_fee_confirmed

    allowed = ALLOWED_TRANSITIONS.get(current_status, set())

    if to_status not in allowed:
        raise ValidationError(
            f"An order cannot move from "
            f"'{order.get_status_display()}' to "
            f"'{dict(Order.Status.choices).get(to_status, to_status)}'."
        )

    if to_status in {
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    } and not note:
        raise ValidationError(
            "A reason is required when rejecting or cancelling an order."
        )

    # Never release stock or reject/cancel an order while a payment
    # is pending or has succeeded. Check every attempt, not only the
    # latest one: a newer failed attempt must not hide an older success.
    if to_status in {
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    }:
        unresolved_payment_exists = order.payments.filter(
            status__in=[
                Payment.Status.PENDING,
                Payment.Status.SUCCESSFUL,
            ]
        ).exists()

        if (
            order.payment_status in {
                Order.PaymentStatus.PENDING,
                Order.PaymentStatus.PAID,
            }
            or unresolved_payment_exists
        ):
            raise ValidationError(
                "This order has a pending or successful payment attempt. "
                "Reconcile or review the payment before rejecting or "
                "cancelling it."
            )

    if (
        to_status == Order.Status.CONFIRMED
        and order.payment_timing == Order.PaymentTiming.UPFRONT
        and order.payment_status != Order.PaymentStatus.PAID
    ):
        raise ValidationError(
            "Upfront payment must be verified before confirming this order."
        )

    # M-Pesa payments collected at handover must be verified before
    # an order can be marked complete.
    if (
        to_status == Order.Status.COMPLETED
        and order.payment_method == Order.PaymentMethod.MPESA
        and order.payment_timing == Order.PaymentTiming.ON_DELIVERY
        and order.payment_status != Order.PaymentStatus.PAID
    ):
        raise ValidationError(
            "Verify the M-Pesa payment before completing this order."
        )

    now = timezone.now()

    # Legacy/manual orders still require the seller to provide a delivery
    # fee. Checkout orders already have a server-calculated confirmed fee.
    if (
        to_status == Order.Status.CONFIRMED
        and not delivery_fee_was_confirmed
        and delivery_fee is None
    ):
        raise ValidationError(
            "Enter the delivery fee before confirming this order."
        )

    # Do not allow an already-confirmed checkout fee to be overwritten.
    if (
        to_status == Order.Status.CONFIRMED
        and delivery_fee_was_confirmed
        and delivery_fee is not None
    ):
        raise ValidationError(
            "The delivery fee was already confirmed and cannot be changed."
        )

    # Confirming an order reserves tracked stock.
    # Manual-stock products require explicit seller verification.
    if to_status == Order.Status.CONFIRMED:
        reserve_order_stock(
            order_id=order.id,
            actor=actor,
            manual_stock_verified=manual_stock_verified,
        )

        order.confirmed_by = actor
        order.confirmed_at = now

        # Only legacy/manual orders need their fee and total set here.
        if not delivery_fee_was_confirmed:
            order.delivery_fee = delivery_fee
            order.delivery_fee_confirmed = True
            order.total_amount = order.subtotal + delivery_fee

    # Rejection and cancellation release any active reservations.
    if to_status in {
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    }:
        release_order_stock(
            order_id=order.id,
            actor=actor,
            reason=(
                f"Stock released because order {order.reference} "
                f"was {to_status}."
            ),
        )

    # Physical stock is deducted only when the order is delivered.
    # Manual-stock items have no numerical reservations to consume.
    if to_status == Order.Status.DELIVERED:
        has_tracked_items = order.items.filter(
            stock_tracked=True
        ).exists()

        if has_tracked_items:
            consume_order_stock(
                order_id=order.id,
                actor=actor,
            )

        order.delivered_at = now

    if to_status == Order.Status.COMPLETED:
        order.completed_at = now

    if to_status in {
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    }:
        order.cancellation_reason = note

    order.status = to_status

    update_fields = [
        "status",
        "updated_at",
    ]

    if to_status == Order.Status.CONFIRMED:
        update_fields.extend([
            "confirmed_by",
            "confirmed_at",
        ])

        # Save fee-related fields only when confirmation actually set them.
        if not delivery_fee_was_confirmed:
            update_fields.extend([
                "delivery_fee",
                "delivery_fee_confirmed",
                "total_amount",
            ])

    if to_status == Order.Status.DELIVERED:
        update_fields.append("delivered_at")

    if to_status == Order.Status.COMPLETED:
        update_fields.append("completed_at")

    if to_status in {
        Order.Status.REJECTED,
        Order.Status.CANCELLED,
    }:
        update_fields.append("cancellation_reason")

    order.save(update_fields=update_fields)

    OrderStatusHistory.objects.create(
        order=order,
        from_status=current_status,
        to_status=to_status,
        actor=actor,
        note=note,
    )

    return order
