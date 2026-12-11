import hashlib

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from apps.website.models import DeliveryLocation

from apps.catalog.queries import public_products
from apps.orders.models import Order, OrderItem, OrderStatusHistory
from apps.inventory.services import reserve_order_stock


class CustomerOrderItemInputSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=10000)



class CustomerOrderCreateSerializer(serializers.Serializer):
    customer_name = serializers.CharField(max_length=200, trim_whitespace=True)
    customer_email = serializers.EmailField(
        required=False,
        allow_blank=True,
    )
    customer_phone = serializers.CharField(max_length=30, trim_whitespace=True)

    fulfilment_method = serializers.ChoiceField(
        choices=Order.FulfilmentMethod.choices,
    )
    delivery_location_id = serializers.IntegerField(
        required=False,
        min_value=1,
    )
    delivery_address = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=2000,
    )
    delivery_instructions = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
    )

    payment_method = serializers.ChoiceField(
        choices=Order.PaymentMethod.choices,
    )
    payment_timing = serializers.ChoiceField(
        choices=Order.PaymentTiming.choices,
        default=Order.PaymentTiming.UPFRONT,
    )
    items = CustomerOrderItemInputSerializer(many=True, allow_empty=False)

    def validate_customer_name(self, value):
        if not value.strip():
            raise serializers.ValidationError("Customer name is required.")
        return value.strip()

    def validate_customer_phone(self, value):
        if not value.strip():
            raise serializers.ValidationError("Customer phone number is required.")
        return value.strip()

    def validate_payment_method(self, value):
        if value != Order.PaymentMethod.MPESA:
            raise serializers.ValidationError(
                "Only M-Pesa is available for new customer orders."
            )
        return value

    def validate_items(self, items):
        product_ids = [item["product_id"] for item in items]

        if len(product_ids) != len(set(product_ids)):
            raise serializers.ValidationError(
                "A product may only appear once. "
                "Update its quantity instead of adding duplicate lines."
            )

        return items

    def validate(self, attrs):
        request = self.context.get("request")

        if (
            request
            and request.user.is_authenticated
            and (
                request.user.is_staff
                or request.user.is_superuser
                or not request.user.is_active
            )
        ):
            raise serializers.ValidationError(
                "Staff accounts cannot place customer orders."
            )

        fulfilment_method = attrs["fulfilment_method"]
        location_id = attrs.get("delivery_location_id")
        address = attrs.get("delivery_address", "").strip()

        if fulfilment_method == Order.FulfilmentMethod.DELIVERY:
            if not location_id:
                raise serializers.ValidationError({
                    "delivery_location_id": (
                        "Select a delivery location."
                    )
                })

            if not address:
                raise serializers.ValidationError({
                    "delivery_address": (
                        "Enter your delivery address or landmark."
                    )
                })

            location = (
                DeliveryLocation.objects
                .select_related("zone")
                .filter(pk=location_id)
                .first()
            )

            if location is None:
                raise serializers.ValidationError({
                    "delivery_location_id": (
                        "This delivery location is unavailable. "
                        "Please select another location."
                    )
                })

            attrs["selected_delivery_location"] = location

        elif fulfilment_method == Order.FulfilmentMethod.COLLECTION:
            if location_id is not None:
                raise serializers.ValidationError({
                    "delivery_location_id": (
                        "A delivery location is not required for collection."
                    )
                })

            if address:
                raise serializers.ValidationError({
                    "delivery_address": (
                        "A delivery address is not required for collection."
                    )
                })

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        request = self.context["request"]
        user = request.user

        checkout_idempotency_key = validated_data.pop(
            "checkout_idempotency_key"
        )
        checkout_request_hash = validated_data.pop(
            "checkout_request_hash"
        )
        payment_access_token = validated_data.pop(
            "payment_access_token"
        )

        items_data = validated_data.pop("items")
        fulfilment_method = validated_data["fulfilment_method"]

        selected_location = validated_data.pop(
            "selected_delivery_location",
            None,
        )
        validated_data.pop("delivery_location_id", None)

        product_ids = [item["product_id"] for item in items_data]

        # Lock and retrieve only products currently visible in the storefront.
        products = list(
            public_products()
            .select_for_update(of=("self",))
            .select_related("category", "category__parent")
            .filter(id__in=product_ids)
        )
        products_by_id = {product.id: product for product in products}

        unavailable_ids = [
            product_id
            for product_id in product_ids
            if product_id not in products_by_id
        ]

        if unavailable_ids:
            raise serializers.ValidationError({
                "items": (
                    "One or more selected products are unavailable. "
                    "Refresh the catalogue and try again."
                )
            })

        out_of_stock = [
            products_by_id[item["product_id"]].name
            for item in items_data
            if not products_by_id[item["product_id"]].is_in_stock
        ]

        if out_of_stock:
            raise serializers.ValidationError({
                "items": (
                    "The following products are currently unavailable: "
                    + ", ".join(out_of_stock)
                )
            })

        untracked_products = [
            products_by_id[item["product_id"]].name
            for item in items_data
            if products_by_id[item["product_id"]].stock_quantity is None
        ]

        if untracked_products:
            raise serializers.ValidationError({
                "items": (
                    "Online payment is unavailable for products without "
                    "numerical stock tracking: "
                    + ", ".join(untracked_products)
                    + ". Please contact the seller."
                )
            })

        subtotal = sum(
            (
                products_by_id[item["product_id"]].price * item["quantity"]
                for item in items_data
            ),
            start=0,
        )

        delivery_location = None
        delivery_zone_name = ""
        delivery_location_name = ""
        delivery_address = ""
        delivery_instructions = ""
        delivery_fee = 0

        if fulfilment_method == Order.FulfilmentMethod.DELIVERY:
            # Recheck the selected location inside the transaction.
            delivery_location = (
                DeliveryLocation.objects
                .select_for_update()
                .select_related("zone")
                .filter(pk=selected_location.pk)
                .first()
            )

            if (
                delivery_location is None
                or not delivery_location.is_active
                or not delivery_location.zone.is_active
            ):
                raise serializers.ValidationError({
                    "delivery_location_id": (
                        "This delivery location is no longer available. "
                        "Please refresh and try again."
                    )
                })

            delivery_fee = delivery_location.delivery_fee

            threshold = delivery_location.free_delivery_threshold

            if threshold is not None and subtotal >= threshold:
                delivery_fee = 0

            delivery_zone_name = delivery_location.zone.name
            delivery_location_name = delivery_location.name
            delivery_address = validated_data.get("delivery_address", "")
            delivery_instructions = validated_data.get(
                "delivery_instructions",
                "",
            )

        total_amount = subtotal + delivery_fee

        # Daraja STK Push accepts positive whole-KES amounts only.
        if (
            total_amount <= 0
            or total_amount != total_amount.to_integral_value()
        ):
            raise serializers.ValidationError({
                "items": (
                    "The order total must be a positive whole-KES amount "
                    "to use M-Pesa. Please adjust the order or contact "
                    "the seller."
                )
            })

        payment_access_token_hash = hashlib.sha256(
            payment_access_token.encode("utf-8")
        ).hexdigest()

        order = Order.objects.create(
            payment_access_token_hash=payment_access_token_hash,
            customer=user if user.is_authenticated else None,
            customer_name=validated_data["customer_name"],
            customer_email=validated_data.get("customer_email", ""),
            customer_phone=validated_data["customer_phone"],
            fulfilment_method=fulfilment_method,
            delivery_location=delivery_location,
            delivery_zone_name=delivery_zone_name,
            delivery_location_name=delivery_location_name,
            delivery_address=delivery_address,
            delivery_instructions=delivery_instructions,
            payment_method=validated_data["payment_method"],
            payment_timing=validated_data["payment_timing"],
            payment_status=Order.PaymentStatus.UNPAID,
            status=Order.Status.PENDING_CONFIRMATION,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            delivery_fee_confirmed=True,
            total_amount=total_amount,
            checkout_idempotency_key=checkout_idempotency_key,
            checkout_request_hash=checkout_request_hash,
        )

        OrderItem.objects.bulk_create([
            OrderItem(
                order=order,
                product=products_by_id[item["product_id"]],
                product_name=products_by_id[item["product_id"]].name,
                sku=products_by_id[item["product_id"]].sku,
                pack_size=products_by_id[item["product_id"]].pack_size,
                quantity=item["quantity"],
                unit_price=products_by_id[item["product_id"]].price,
                stock_tracked=(
                    products_by_id[item["product_id"]].stock_quantity is not None
                ),
            )
            for item in items_data
        ])

        # Reserve stock before checkout succeeds. This runs inside the
        # checkout transaction, so a reservation failure rolls back the
        # order and its items as well.
        try:
            reserve_order_stock(
                order_id=order.id,
                actor=user if user.is_authenticated else None,
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError({
                "items": exc.messages,
            }) from exc

        OrderStatusHistory.objects.create(
            order=order,
            from_status="",
            to_status=Order.Status.PENDING_CONFIRMATION,
            actor=user if user.is_authenticated else None,
            note="Order placed by customer.",
        )

        return order



# class CustomerOrderCreateSerializer(serializers.Serializer):
#     customer_name = serializers.CharField(max_length=200, trim_whitespace=True)
#     customer_email = serializers.EmailField(
#         required=False,
#         allow_blank=True,
#     )
#     customer_phone = serializers.CharField(max_length=30, trim_whitespace=True)
#     delivery_address = serializers.CharField(
#         trim_whitespace=True,
#         max_length=2000,
#     )
#     delivery_instructions = serializers.CharField(
#         required=False,
#         allow_blank=True,
#         max_length=2000,
#     )
#     payment_method = serializers.ChoiceField(
#         choices=Order.PaymentMethod.choices,
#     )
#     items = CustomerOrderItemInputSerializer(many=True, allow_empty=False)

#     def validate_customer_name(self, value):
#         if not value.strip():
#             raise serializers.ValidationError("Customer name is required.")
#         return value.strip()

#     def validate_customer_phone(self, value):
#         if not value.strip():
#             raise serializers.ValidationError("Customer phone number is required.")
#         return value.strip()

#     def validate_delivery_address(self, value):
#         if not value.strip():
#             raise serializers.ValidationError("Delivery address is required.")
#         return value.strip()

#     def validate_payment_method(self, value):
#         if value != Order.PaymentMethod.CASH_ON_DELIVERY:
#             raise serializers.ValidationError(
#                 "M-Pesa payments are not available yet. "
#                 "Please select Cash on Delivery."
#             )
#         return value

#     def validate_items(self, items):
#         product_ids = [item["product_id"] for item in items]

#         if len(product_ids) != len(set(product_ids)):
#             raise serializers.ValidationError(
#                 "A product may only appear once. "
#                 "Update its quantity instead of adding duplicate lines."
#             )

#         return items

#     def validate(self, attrs):
#         request = self.context.get("request")

#         if (
#             request
#             and request.user.is_authenticated
#             and (
#                 request.user.is_staff
#                 or request.user.is_superuser
#                 or not request.user.is_active
#             )
#         ):
#             raise serializers.ValidationError(
#                 "Staff accounts cannot place customer orders."
#             )

#         return attrs

#     @transaction.atomic
#     def create(self, validated_data):
#         request = self.context["request"]
#         user = request.user

#         items_data = validated_data.pop("items")
#         product_ids = [item["product_id"] for item in items_data]

#         # Lock and retrieve only products currently visible in the storefront.
#         products = list(
#             public_products()
#             .select_for_update(of=("self",))
#             .select_related("category", "category__parent")
#             .filter(id__in=product_ids)
#         )
#         products_by_id = {product.id: product for product in products}

#         unavailable_ids = [
#             product_id
#             for product_id in product_ids
#             if product_id not in products_by_id
#         ]

#         if unavailable_ids:
#             raise serializers.ValidationError({
#                 "items": (
#                     "One or more selected products are unavailable. "
#                     "Refresh the catalogue and try again."
#                 )
#             })

#         out_of_stock = [
#             products_by_id[item["product_id"]].name
#             for item in items_data
#             if not products_by_id[item["product_id"]].is_in_stock
#         ]

#         if out_of_stock:
#             raise serializers.ValidationError({
#                 "items": (
#                     "The following products are currently unavailable: "
#                     + ", ".join(out_of_stock)
#                 )
#             })

#         subtotal = sum(
#             (
#                 products_by_id[item["product_id"]].price * item["quantity"]
#                 for item in items_data
#             ),
#             start=0,
#         )

#         payment_access_token = secrets.token_urlsafe(32)
#         payment_access_token_hash = hashlib.sha256(
#             payment_access_token.encode("utf-8")
#         ).hexdigest()

#         order = Order.objects.create(
#             payment_access_token_hash=payment_access_token_hash,
#             customer=user if user.is_authenticated else None,
#             customer_name=validated_data["customer_name"],
#             customer_email=validated_data.get("customer_email", ""),
#             customer_phone=validated_data["customer_phone"],
#             delivery_address=validated_data["delivery_address"],
#             delivery_instructions=validated_data.get(
#                 "delivery_instructions",
#                 "",
#             ),
#             payment_method=validated_data["payment_method"],
#             payment_status=Order.PaymentStatus.UNPAID,
#             status=Order.Status.PENDING_CONFIRMATION,
#             subtotal=subtotal,
#             delivery_fee=0,
#             delivery_fee_confirmed=False,
#             total_amount=subtotal,
#         )

#         OrderItem.objects.bulk_create([
#             OrderItem(
#                 order=order,
#                 product=products_by_id[item["product_id"]],
#                 product_name=products_by_id[item["product_id"]].name,
#                 sku=products_by_id[item["product_id"]].sku,
#                 pack_size=products_by_id[item["product_id"]].pack_size,
#                 quantity=item["quantity"],
#                 unit_price=products_by_id[item["product_id"]].price,
#                 stock_tracked=(
#                     products_by_id[item["product_id"]].stock_quantity is not None
#                 ),
#             )
#             for item in items_data
#         ])

#         OrderStatusHistory.objects.create(
#             order=order,
#             from_status="",
#             to_status=Order.Status.PENDING_CONFIRMATION,
#             actor=user if user.is_authenticated else None,
#             note="Order placed by customer.",
#         )

#         # The raw token is passed only to the server-side checkout proxy.
#         # It is not stored on the model or included in order serializers.
#         order._payment_access_token = payment_access_token

#         return order


class CustomerOrderItemSerializer(serializers.ModelSerializer):
    line_total = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = OrderItem
        fields = (
            "id",
            "product_name",
            "sku",
            "pack_size",
            "quantity",
            "unit_price",
            "line_total",
        )
        read_only_fields = fields


class CustomerOrderListSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    payment_method_label = serializers.CharField(
        source="get_payment_method_display",
        read_only=True,
    )
    item_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Order
        fields = (
            "reference",
            "status",
            "status_label",
            "payment_method",
            "payment_method_label",
            "payment_status",
            "subtotal",
            "delivery_fee",
            "delivery_fee_confirmed",
            "total_amount",
            "item_count",
            "created_at",
            "fulfilment_method",
            "delivery_zone_name",
            "delivery_location_name",
        )
        read_only_fields = fields


class CustomerOrderDetailSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    payment_method_label = serializers.CharField(
        source="get_payment_method_display",
        read_only=True,
    )
    payment_status_label = serializers.CharField(
        source="get_payment_status_display",
        read_only=True,
    )
    items = CustomerOrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = (
            "reference",
            "customer_name",
            "customer_email",
            "customer_phone",
            "delivery_address",
            "delivery_instructions",
            "status",
            "status_label",
            "payment_method",
            "payment_method_label",
            "payment_timing",
            "payment_status",
            "payment_status_label",
            "subtotal",
            "delivery_fee",
            "delivery_fee_confirmed",
            "total_amount",
            "items",
            "created_at",
            "updated_at",
            "fulfilment_method",
            "delivery_zone_name",
            "delivery_location_name",
        )
        read_only_fields = fields
