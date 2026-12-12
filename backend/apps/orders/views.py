
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import generics, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsStaffUser
from apps.orders.models import Order, OrderDeliveryEvent
from apps.orders.serializers import (
    OrderStatusTransitionSerializer,
    StaffOrderDeliveryEventCreateSerializer,
    StaffOrderDeliveryUpdateSerializer,
    StaffOrderDetailSerializer,
    StaffOrderListSerializer,
)
from apps.orders.services import transition_order_status


class StaffOrderListView(generics.ListAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffOrderListSerializer

    def get_queryset(self):
        queryset = (
            Order.objects.select_related(
                "customer",
                "confirmed_by",
            )
            .prefetch_related("payments")
            .annotate(item_count=Count("items", distinct=True))
            .order_by("-created_at", "-id")
        )

        order_status = self.request.query_params.get("status")
        payment_status = self.request.query_params.get("payment_status")
        search = self.request.query_params.get("search", "").strip()

        if order_status:
            queryset = queryset.filter(status=order_status)

        if payment_status:
            queryset = queryset.filter(payment_status=payment_status)

        overdue = self.request.query_params.get("overdue")

        if overdue:
            now = timezone.now()

            if overdue == "warning":
                queryset = queryset.filter(
                    status=Order.Status.PENDING_CONFIRMATION,
                    created_at__lte=now - timedelta(hours=24),
                    created_at__gt=now - timedelta(hours=48),
                )
            elif overdue == "escalated":
                queryset = queryset.filter(
                    status=Order.Status.PENDING_CONFIRMATION,
                    created_at__lte=now - timedelta(hours=48),
                )
            else:
                raise serializers.ValidationError({
                    "overdue": (
                        "Use 'warning' or 'escalated' for the overdue filter."
                    )
                })

        if search:
            queryset = queryset.filter(
                Q(reference__icontains=search)
                | Q(customer_name__icontains=search)
                | Q(customer_email__icontains=search)
                | Q(customer_phone__icontains=search)
            )

        return queryset


class StaffOrderDetailView(generics.RetrieveAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffOrderDetailSerializer
    queryset = (
        Order.objects.select_related(
            "customer",
            "confirmed_by",
        )
        .prefetch_related(
            "items",
            "status_history__actor",
            "payments",
            "delivery_events__actor",
        )
    )


class StaffOrderDeliveryUpdateView(APIView):
    permission_classes = [IsStaffUser]

    def patch(self, request, pk):
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                pk=pk,
            )

            serializer = StaffOrderDeliveryUpdateSerializer(
                data=request.data,
                context={"order": order},
            )
            serializer.is_valid(raise_exception=True)

            changes = {
                field: value
                for field, value in serializer.validated_data.items()
                if getattr(order, field) != value
            }

            if changes:
                for field, value in changes.items():
                    setattr(order, field, value)

                order.save(update_fields=list(changes.keys()) + ["updated_at"])

                OrderDeliveryEvent.objects.create(
                    order=order,
                    event_type=OrderDeliveryEvent.EventType.ETA_UPDATED,
                    message="Your estimated arrival has been updated.",
                    estimated_delivery_start=order.estimated_delivery_start,
                    estimated_delivery_end=order.estimated_delivery_end,
                    actor=request.user,
                )

            updated_order = (
                Order.objects.select_related("customer", "confirmed_by")
                .prefetch_related(
                    "items",
                    "status_history__actor",
                    "payments",
                    "delivery_events__actor",
                )
                .get(pk=order.pk)
            )

        return Response({
            "detail": "Delivery details updated successfully.",
            "order": StaffOrderDetailSerializer(
                updated_order,
                context={"request": request},
            ).data,
        })


class StaffOrderDeliveryEventCreateView(APIView):
    permission_classes = [IsStaffUser]

    def post(self, request, pk):
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update(),
                pk=pk,
            )

            serializer = StaffOrderDeliveryEventCreateSerializer(
                data=request.data,
                context={"order": order},
            )
            serializer.is_valid(raise_exception=True)

            OrderDeliveryEvent.objects.create(
                order=order,
                actor=request.user,
                **serializer.validated_data,
                estimated_delivery_start=order.estimated_delivery_start,
                estimated_delivery_end=order.estimated_delivery_end,
            )

            updated_order = (
                Order.objects.select_related("customer", "confirmed_by")
                .prefetch_related(
                    "items",
                    "status_history__actor",
                    "payments",
                    "delivery_events__actor",
                )
                .get(pk=order.pk)
            )

        return Response({
            "detail": "Delivery milestone recorded successfully.",
            "order": StaffOrderDetailSerializer(
                updated_order,
                context={"request": request},
            ).data,
        }, status=status.HTTP_201_CREATED)


class StaffOrderTransitionView(APIView):
    permission_classes = [IsStaffUser]

    def post(self, request, pk):
        order = get_object_or_404(Order, pk=pk)

        serializer = OrderStatusTransitionSerializer(
            data=request.data,
            context={"order": order},
        )
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        try:
            updated_order = transition_order_status(
                order_id=order.id,
                to_status=data["to_status"],
                actor=request.user,
                note=data.get("note", ""),
                manual_stock_verified=data["manual_stock_verified"],
                delivery_fee=data.get("delivery_fee"),
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                {"detail": exc.messages}
            )

        updated_order = (
            Order.objects.select_related(
                "customer",
                "confirmed_by",
            )
            .prefetch_related(
                "items",
                "status_history__actor",
                "payments",
                "delivery_events__actor",
            )
            .get(pk=updated_order.pk)
        )

        return Response(
            {
                "detail": "Order status updated successfully.",
                "order": StaffOrderDetailSerializer(
                    updated_order,
                    context={"request": request},
                ).data,
            },
            status=status.HTTP_200_OK,
        )
