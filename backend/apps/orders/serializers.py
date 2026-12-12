from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.orders.models import (
    Order,
    OrderDeliveryEvent,
    OrderItem,
    OrderStatusHistory,
    Payment,
)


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



class StaffOrderDeliveryEventSerializer(serializers.ModelSerializer):
    event_type_label = serializers.CharField(
        source="get_event_type_display",
        read_only=True,
    )
    actor_email = serializers.EmailField(
        source="actor.email",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = OrderDeliveryEvent
        fields = (
            "id",
            "event_type",
            "event_type_label",
            "message",
            "estimated_delivery_start",
            "estimated_delivery_end",
            "actor",
            "actor_email",
            "created_at",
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
    delivery_events = StaffOrderDeliveryEventSerializer(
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
            "delivery_speed",
            "estimated_delivery_start",
            "estimated_delivery_end",
            "delivery_events",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields





class StaffOrderDeliveryUpdateSerializer(serializers.Serializer):
    delivery_speed = serializers.ChoiceField(
        choices=Order.DeliverySpeed.choices,
        required=False,
        allow_blank=True,
    )
    estimated_delivery_start = serializers.DateField(
        required=False,
        allow_null=True,
    )
    estimated_delivery_end = serializers.DateField(
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        order = self.context["order"]

        start = attrs.get(
            "estimated_delivery_start",
            order.estimated_delivery_start,
        )
        end = attrs.get(
            "estimated_delivery_end",
            order.estimated_delivery_end,
        )
        speed = attrs.get("delivery_speed", order.delivery_speed)

        if start and end and end < start:
            raise serializers.ValidationError({
                "estimated_delivery_end": (
                    "The estimated arrival end date cannot be before "
                    "the start date."
                )
            })

        if start and start < timezone.localdate():
            raise serializers.ValidationError({
                "estimated_delivery_start": (
                    "The estimated arrival date cannot be in the past."
                )
            })

        if order.fulfilment_method == Order.FulfilmentMethod.DELIVERY:
            if not speed:
                raise serializers.ValidationError({
                    "delivery_speed": (
                        "Select Standard or Express for delivery orders."
                    )
                })
        elif speed:
            raise serializers.ValidationError({
                "delivery_speed": (
                    "Delivery speed must be blank for collection orders."
                )
            })

        if order.status in (
            Order.Status.DELIVERED,
            Order.Status.COMPLETED,
            Order.Status.CANCELLED,
            Order.Status.REJECTED,
        ):
            raise serializers.ValidationError(
                "Delivery details cannot be changed for a closed order."
            )

        return attrs


class StaffOrderDeliveryEventCreateSerializer(serializers.Serializer):
    event_type = serializers.ChoiceField(
        choices=[
            choice
            for choice in OrderDeliveryEvent.EventType.choices
            if choice[0] != OrderDeliveryEvent.EventType.ETA_UPDATED
        ]
    )
    message = serializers.CharField(
        max_length=1000,
        trim_whitespace=True,
    )

    def validate(self, attrs):
        order = self.context["order"]
        event_type = attrs["event_type"]

        delivery_events = {
            OrderDeliveryEvent.EventType.DISPATCHED,
            OrderDeliveryEvent.EventType.ARRIVED_AT_DESTINATION,
        }
        collection_events = {
            OrderDeliveryEvent.EventType.READY_FOR_COLLECTION,
        }

        if (
            event_type in delivery_events
            and order.fulfilment_method != Order.FulfilmentMethod.DELIVERY
        ):
            raise serializers.ValidationError(
                "This milestone is only valid for delivery orders."
            )

        if (
            event_type in collection_events
            and order.fulfilment_method != Order.FulfilmentMethod.COLLECTION
        ):
            raise serializers.ValidationError(
                "This milestone is only valid for collection orders."
            )

        allowed_statuses = {
            OrderDeliveryEvent.EventType.PREPARING: {
                Order.Status.CONFIRMED,
                Order.Status.PROCESSING,
            },
            OrderDeliveryEvent.EventType.DISPATCHED: {
                Order.Status.PROCESSING,
                Order.Status.OUT_FOR_DELIVERY,
            },
            OrderDeliveryEvent.EventType.ARRIVED_AT_DESTINATION: {
                Order.Status.OUT_FOR_DELIVERY,
            },
            OrderDeliveryEvent.EventType.READY_FOR_COLLECTION: {
                Order.Status.CONFIRMED,
                Order.Status.PROCESSING,
            },
            OrderDeliveryEvent.EventType.DELIVERED: {
                Order.Status.DELIVERED,
                Order.Status.COMPLETED,
            },
            OrderDeliveryEvent.EventType.COLLECTED: {
                Order.Status.DELIVERED,
                Order.Status.COMPLETED,
            },
        }

        if order.status not in allowed_statuses[event_type]:
            raise serializers.ValidationError({
                "event_type": (
                    "This delivery milestone is not valid for the "
                    "order's current status."
                )
            })

        if (
            event_type == OrderDeliveryEvent.EventType.DELIVERED
            and order.fulfilment_method != Order.FulfilmentMethod.DELIVERY
        ):
            raise serializers.ValidationError(
                "Use the Collected milestone for collection orders."
            )

        if (
            event_type == OrderDeliveryEvent.EventType.COLLECTED
            and order.fulfilment_method != Order.FulfilmentMethod.COLLECTION
        ):
            raise serializers.ValidationError(
                "Use the Delivered milestone for delivery orders."
            )

        return attrs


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
