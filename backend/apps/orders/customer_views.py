import hashlib
import json
import uuid

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.crypto import salted_hmac
from django.db.models import Count
from django.shortcuts import get_object_or_404

from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework.exceptions import AuthenticationFailed, NotFound

from apps.orders.payment_views import can_access_order
from apps.accounts.phone_otp import get_active_phone_session

from apps.core.permissions import IsCustomerUser
from apps.orders.customer_serializers import (
    CustomerOrderCreateSerializer,
    CustomerOrderDetailSerializer,
    CustomerOrderListSerializer,
)
from apps.orders.models import Order


class CustomerOrderCreateView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        raw_key = request.headers.get("Idempotency-Key", "").strip()

        try:
            idempotency_key = uuid.UUID(raw_key)
        except (ValueError, TypeError, AttributeError):
            return Response(
                {
                    "detail": (
                        "A valid Idempotency-Key UUID header is required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = CustomerOrderCreateSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        # Fingerprint validated input rather than untrusted raw JSON.
        fingerprint_data = dict(serializer.validated_data)

        selected_location = fingerprint_data.pop(
            "selected_delivery_location",
            None,
        )
        if selected_location is not None:
            fingerprint_data["selected_delivery_location_id"] = (
                selected_location.pk
            )

        fingerprint_data["customer_id"] = (
            request.user.pk if request.user.is_authenticated else None
        )

        canonical_payload = json.dumps(
            fingerprint_data,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )

        request_hash = hashlib.sha256(
            canonical_payload.encode("utf-8")
        ).hexdigest()

        # Deterministic, server-secret-derived token. Only its hash is stored.
        payment_access_token = salted_hmac(
            "orders.checkout.guest-access",
            str(idempotency_key),
            secret=settings.SECRET_KEY,
        ).hexdigest()

        existing_order = Order.objects.filter(
            checkout_idempotency_key=idempotency_key,
        ).first()

        if existing_order is not None:
            return self._existing_order_response(
                existing_order,
                request_hash,
                payment_access_token,
            )

        try:
            with transaction.atomic():
                order = serializer.save(
                    checkout_idempotency_key=idempotency_key,
                    checkout_request_hash=request_hash,
                    payment_access_token=payment_access_token,
                )

        except IntegrityError:
            # Another request may have inserted the same unique key first.
            existing_order = Order.objects.filter(
                checkout_idempotency_key=idempotency_key,
            ).first()

            if existing_order is None:
                raise

            return self._existing_order_response(
                existing_order,
                request_hash,
                payment_access_token,
            )

        return self._created_order_response(
            order,
            payment_access_token,
        )

    def _existing_order_response(
        self,
        order,
        request_hash,
        payment_access_token,
    ):
        if order.checkout_request_hash != request_hash:
            return Response(
                {
                    "detail": (
                        "This checkout key has already been used "
                        "with different order details. Start a new checkout."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return self._created_order_response(
            order,
            payment_access_token,
        )

    def _created_order_response(self, order, payment_access_token):
        order = (
            Order.objects.prefetch_related("items")
            .get(pk=order.pk)
        )

        return Response(
            {
                "detail": (
                    "Your order has been submitted. "
                    "The seller will review and accept your order, "
                    "then contact you to confirm fulfilment arrangements."
                ),
                "order": CustomerOrderDetailSerializer(order).data,
                "payment_access_token": payment_access_token,
            },
            status=status.HTTP_201_CREATED,
        )


class CustomerOrderListView(generics.ListAPIView):
    permission_classes = [IsCustomerUser]
    serializer_class = CustomerOrderListSerializer

    def get_queryset(self):
        return (
            Order.objects.filter(customer=self.request.user)
            .annotate(item_count=Count("items", distinct=True))
            .order_by("-created_at", "-id")
        )


class PhoneSessionRequiredMixin:
    """Authenticate customer order-history requests with an OTP session."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)

        raw_token = request.headers.get(
            "X-Customer-Phone-Session",
            "",
        ).strip()

        self.phone_session = get_active_phone_session(raw_token)

        if self.phone_session is None:
            raise AuthenticationFailed(
                "A valid customer phone session is required."
            )


class PhoneSessionCustomerOrderListView(
    PhoneSessionRequiredMixin,
    generics.ListAPIView,
):
    permission_classes = [AllowAny]
    serializer_class = CustomerOrderListSerializer

    def get_queryset(self):
        return (
            Order.objects.filter(
                customer_phone_normalized=self.phone_session.phone_number,
                customer_email__iexact=self.phone_session.email,
            )
            .annotate(item_count=Count("items", distinct=True))
            .order_by("-created_at", "-id")
        )


class PhoneSessionCustomerOrderDetailView(
    PhoneSessionRequiredMixin,
    APIView,
):
    permission_classes = [AllowAny]

    def get(self, request, reference):
        order = get_object_or_404(
            Order.objects.prefetch_related("items", "delivery_events"),
            reference=reference,
            customer_phone_normalized=self.phone_session.phone_number,
            customer_email__iexact=self.phone_session.email,
        )

        return Response(CustomerOrderDetailSerializer(order).data)


class CustomerOrderDetailView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, reference):
        order = get_object_or_404(
            Order.objects.prefetch_related("items"),
            reference=reference,
        )

        if not can_access_order(request, order):
            raise NotFound("Order not found.")

        return Response(CustomerOrderDetailSerializer(order).data)


# class CustomerOrderDetailView(generics.RetrieveAPIView):
#     permission_classes = [IsCustomerUser]
#     serializer_class = CustomerOrderDetailSerializer
#     lookup_field = "reference"
#     lookup_url_kwarg = "reference"

#     def get_queryset(self):
#         return (
#             Order.objects.filter(customer=self.request.user)
#             .prefetch_related("items")
#         )
