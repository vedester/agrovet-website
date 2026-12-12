import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


def generate_order_reference():
    return f"AGV-{uuid.uuid4().hex[:12].upper()}"


class Order(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING_CONFIRMATION = "pending_confirmation", "Pending confirmation"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
        DELIVERED = "delivered", "Delivered"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        REJECTED = "rejected", "Rejected"

    class PaymentMethod(models.TextChoices):
        MPESA = "mpesa", "M-Pesa"
        CASH_ON_DELIVERY = "cash_on_delivery", "Cash on delivery"

    class PaymentTiming(models.TextChoices):
        UPFRONT = "upfront", "Pay now"
        ON_DELIVERY = "on_delivery", "Pay on delivery"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    class FulfilmentMethod(models.TextChoices):
        DELIVERY = "delivery", "Delivery"
        COLLECTION = "collection", "Collection"

    reference = models.CharField(
        max_length=20,
        unique=True,
        default=generate_order_reference,
        editable=False,
    )

    payment_access_token_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="SHA-256 hash used to authorize guest order payment access.",
    )

    checkout_idempotency_key = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
        editable=False,
    )

    checkout_request_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        editable=False,
    )

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="customer_orders",
    )

    # Customer details are snapshots so historical orders remain readable.
    customer_name = models.CharField(max_length=200)
    customer_email = models.EmailField(blank=True)
    customer_phone = models.CharField(max_length=30)
    customer_phone_normalized = models.CharField(
        max_length=12,
        blank=True,
        default="",
        db_index=True,
        help_text="Normalized Kenyan mobile number used for customer order lookup.",
    )

    fulfilment_method = models.CharField(
        max_length=20,
        choices=FulfilmentMethod.choices,
        default=FulfilmentMethod.DELIVERY,
    )

    delivery_location = models.ForeignKey(
        "website.DeliveryLocation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )

    # Preserve the selected delivery details as order-time snapshots.
    delivery_zone_name = models.CharField(max_length=120, blank=True)
    delivery_location_name = models.CharField(max_length=120, blank=True)

    class DeliverySpeed(models.TextChoices):
        STANDARD = "standard", "Standard"
        EXPRESS = "express", "Express"

    # Blank values preserve historical orders created before delivery tracking.
    delivery_speed = models.CharField(
        max_length=20,
        choices=DeliverySpeed.choices,
        blank=True,
        default="",
    )
    estimated_delivery_start = models.DateField(
        null=True,
        blank=True,
    )
    estimated_delivery_end = models.DateField(
        null=True,
        blank=True,
    )

    delivery_address = models.TextField(blank=True)
    delivery_instructions = models.TextField(blank=True)

    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.PENDING_CONFIRMATION,
        db_index=True,
    )

    payment_method = models.CharField(
        max_length=30,
        choices=PaymentMethod.choices,
    )

    payment_timing = models.CharField(
        max_length=20,
        choices=PaymentTiming.choices,
        default=PaymentTiming.UPFRONT,
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.UNPAID,
        db_index=True,
    )





    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    delivery_fee = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
    )
    delivery_fee_confirmed = models.BooleanField(
        default=False,
        help_text="Whether the seller has confirmed the delivery fee.",
    )
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)

    seller_notes = models.TextField(blank=True)
    cancellation_reason = models.TextField(blank=True)

    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="confirmed_orders",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    delivered_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="order_status_created_idx",
            ),
            models.Index(
                fields=["customer", "created_at"],
                name="order_customer_created_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal__gte=0),
                name="order_subtotal_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(delivery_fee__gte=0),
                name="order_delivery_fee_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0),
                name="order_total_gte_0",
            ),
        ]

    def __str__(self):
        return self.reference


class OrderItem(TimeStampedModel):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )

    # Preserve the order if a catalog product is later removed.
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
    )

    # Product details are snapshots from checkout time.
    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=40)
    pack_size = models.CharField(max_length=50, blank=True)

    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)

    stock_tracked = models.BooleanField(
        default=True,
        help_text="Whether this product used numerical stock tracking at checkout.",
    )

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="order_item_quantity_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="order_item_price_gte_0",
            ),
        ]

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"

    @property
    def line_total(self):
        return self.unit_price * self.quantity


class OrderStatusHistory(TimeStampedModel):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="status_history",
    )

    from_status = models.CharField(max_length=30)
    to_status = models.CharField(max_length=30)

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_status_changes",
    )

    note = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(
                fields=["order", "created_at"],
                name="order_history_created_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.order.reference}: "
            f"{self.from_status} -> {self.to_status}"
        )

class OrderDeliveryEvent(TimeStampedModel):
    """Auditable, customer-visible delivery tracking event."""

    class EventType(models.TextChoices):
        ETA_UPDATED = "eta_updated", "Estimated arrival updated"
        PREPARING = "preparing", "Preparing order"
        DISPATCHED = "dispatched", "Dispatched"
        ARRIVED_AT_DESTINATION = (
            "arrived_at_destination",
            "Arrived at destination",
        )
        READY_FOR_COLLECTION = (
            "ready_for_collection",
            "Ready for collection",
        )
        DELIVERED = "delivered", "Delivered"
        COLLECTED = "collected", "Collected"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="delivery_events",
    )
    event_type = models.CharField(
        max_length=32,
        choices=EventType.choices,
    )
    message = models.TextField()
    estimated_delivery_start = models.DateField(
        null=True,
        blank=True,
    )
    estimated_delivery_end = models.DateField(
        null=True,
        blank=True,
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_delivery_events",
    )

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(
                fields=["order", "created_at"],
                name="order_deliv_event_created_idx",
            ),
        ]

    def __str__(self):
        return f"{self.order.reference}: {self.get_event_type_display()}"


class Payment(TimeStampedModel):
    """A single payment attempt made against a customer order."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESSFUL = "successful", "Successful"
        FAILED = "failed", "Failed"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="payments",
    )

    amount = models.DecimalField(max_digits=12, decimal_places=2)
    phone_number = models.CharField(max_length=30)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    merchant_request_id = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
    )
    checkout_request_id = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        default=None,
        unique=True,
    )
    mpesa_receipt_number = models.CharField(
        max_length=30,
        blank=True,
        null=True,
        default=None,
        unique=True,
    )

        # Callback data is retained until the transaction is independently
    # verified through Safaricom STK Query.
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
    callback_result_code = models.CharField(
        max_length=20,
        blank=True,
    )
    callback_result_description = models.TextField(blank=True)

    result_code = models.CharField(max_length=20, blank=True)
    result_description = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["order", "status"],
                name="payment_order_status_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="payment_amount_gt_0",
            ),
        ]

    def __str__(self):
        return f"Payment attempt for {self.order.reference} ({self.status})"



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
