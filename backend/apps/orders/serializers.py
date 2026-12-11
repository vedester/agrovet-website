from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.orders.models import Order, OrderItem, OrderStatusHistory, Payment


class StaffOrderItemSerializer(serializers.ModelSerializer):
    line_total = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = OrderItem
        fields = (
            "id",
            "product",
            "product_name",
            "sku",
            "pack_size",
            "quantity",
            "unit_price",
            "line_total",
            "stock_tracked",
        )
        read_only_fields = fields


class StaffOrderStatusHistorySerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(
        source="actor.email",
        read_only=True,
        allow_null=True,
    )
    from_status_label = serializers.SerializerMethodField()
    to_status_label = serializers.SerializerMethodField()

    def get_from_status_label(self, obj):
        if not obj.from_status:
            return "Order placed"

        return dict(Order.Status.choices).get(
            obj.from_status,
            obj.from_status,
        )

    def get_to_status_label(self, obj):
        return dict(Order.Status.choices).get(
            obj.to_status,
            obj.to_status,
        )

    class Meta:
        model = OrderStatusHistory
        fields = (
            "id",
            "from_status",
            "from_status_label",
            "to_status",
            "to_status_label",
            "actor_email",
            "note",
            "created_at",
        )
        read_only_fields = fields


class StaffOrderPaymentAttemptSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    can_reconcile = serializers.SerializerMethodField()

    def get_can_reconcile(self, obj):
        return bool(obj.checkout_request_id)

    class Meta:
        model = Payment
        fields = (
            "id",
            "amount",
            "phone_number",
            "status",
            "status_label",
            "mpesa_receipt_number",
            "created_at",
            "can_reconcile",
        )
        read_only_fields = fields


def get_latest_payment_attempt(obj):
    attempts = obj.payments.all()
    latest = attempts[0] if attempts else None

    if latest is None:
        return None

    return StaffOrderPaymentAttemptSerializer(latest).data


class StaffOrderListSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    payment_method_label = serializers.CharField(
        source="get_payment_method_display",
        read_only=True,
    )
    payment_timing_label = serializers.CharField(
        source="get_payment_timing_display",
        read_only=True,
    )
    payment_status_label = serializers.CharField(
        source="get_payment_status_display",
        read_only=True,
    )
    latest_payment = serializers.SerializerMethodField()
    item_count = serializers.IntegerField(read_only=True)
    review_age_level = serializers.SerializerMethodField()

    def get_review_age_level(self, obj):
        if obj.status != Order.Status.PENDING_CONFIRMATION:
            return "normal"

        age = timezone.now() - obj.created_at

        if age >= timedelta(hours=48):
            return "escalated"

        if age >= timedelta(hours=24):
            return "warning"

        return "normal"

    def get_latest_payment(self, obj):
        return get_latest_payment_attempt(obj)

    class Meta:
        model = Order
        fields = (
            "id",
            "reference",
            "customer_name",
            "customer_email",
            "customer_phone",
            "status",
            "status_label",
            "payment_method",
            "payment_method_label",
            "payment_timing",
            "payment_timing_label",
            "payment_status",
            "payment_status_label",
            "latest_payment",
            "subtotal",
            "delivery_fee",
            "delivery_fee_confirmed",
            "total_amount",
            "item_count",
            "review_age_level",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class StaffOrderDetailSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    payment_method_label = serializers.CharField(
        source="get_payment_method_display",
        read_only=True,
    )
    payment_timing_label = serializers.CharField(
        source="get_payment_timing_display",
        read_only=True,
    )
    payment_status_label = serializers.CharField(
        source="get_payment_status_display",
        read_only=True,
    )
    latest_payment = serializers.SerializerMethodField()

    def get_latest_payment(self, obj):
        return get_latest_payment_attempt(obj)
    confirmed_by_email = serializers.EmailField(
        source="confirmed_by.email",
        read_only=True,
        allow_null=True,
    )
    items = StaffOrderItemSerializer(many=True, read_only=True)
    status_history = StaffOrderStatusHistorySerializer(
        many=True,
        read_only=True,
    )

    class Meta:
        model = Order
        fields = (
            "id",
            "reference",
            "customer",
            "customer_name",
            "customer_email",
            "customer_phone",
            "delivery_address",
            "delivery_instructions",
            "fulfilment_method",
            "status",
            "status_label",
            "payment_method",
            "payment_method_label",
            "payment_timing",
            "payment_timing_label",
            "payment_status",
            "payment_status_label",
            "latest_payment",
            "subtotal",
            "delivery_fee",
            "delivery_fee_confirmed",
            "total_amount",
            "seller_notes",
            "cancellation_reason",
            "confirmed_by",
            "confirmed_by_email",
            "confirmed_at",
            "delivered_at",
            "completed_at",
            "items",
            "status_history",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class OrderStatusTransitionSerializer(serializers.Serializer):
    to_status = serializers.ChoiceField(
        choices=Order.Status.choices,
    )
    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
        trim_whitespace=True,
    )
    manual_stock_verified = serializers.BooleanField(
        required=False,
        default=False,
    )
    delivery_fee = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
    )

    def validate(self, attrs):

        order = self.context.get("order")

        if attrs["to_status"] == Order.Status.CONFIRMED:
            # Legacy/manual orders still require the seller to enter a fee.
            # Checkout orders already have a server-calculated fee.
            if (
                order is None or not order.delivery_fee_confirmed
            ) and "delivery_fee" not in attrs:
                raise serializers.ValidationError({
                    "delivery_fee": (
                        "Enter the delivery fee before confirming this order."
                    )
                })

            if order and order.delivery_fee_confirmed and "delivery_fee" in attrs:
                raise serializers.ValidationError({
                    "delivery_fee": (
                        "This order's delivery fee was already confirmed "
                        "at checkout and cannot be changed here."
                    )
                })

        elif "delivery_fee" in attrs:
            raise serializers.ValidationError({
                "delivery_fee": (
                    "The delivery fee can only be set when confirming "
                    "an order that does not already have a confirmed fee."
                )
            })

        if (
            attrs.get("manual_stock_verified", False)
            and attrs["to_status"] != Order.Status.CONFIRMED
        ):
            raise serializers.ValidationError({
                "manual_stock_verified": (
                    "Manual stock verification is only applicable "
                    "when confirming an order."
                )
            })

        return attrs
