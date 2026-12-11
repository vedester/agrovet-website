
from django.urls import path

from apps.orders.views import (
    StaffOrderDetailView,
    StaffOrderListView,
    StaffOrderTransitionView,
)
from apps.orders.payment_views import (
    StaffDeliveryMpesaPaymentInitiationView,
    StaffDeliveryMpesaPaymentReconciliationView,
)

urlpatterns = [
    path(
        "",
        StaffOrderListView.as_view(),
        name="staff-orders",
    ),
    path(
        "<int:pk>/",
        StaffOrderDetailView.as_view(),
        name="staff-order-detail",
    ),
    path(
        "<int:pk>/transition/",
        StaffOrderTransitionView.as_view(),
        name="staff-order-transition",
    ),
    path(
        "<int:pk>/payment/request/",
        StaffDeliveryMpesaPaymentInitiationView.as_view(),
        name="staff-order-payment-request",
    ),
    path(
        "<int:pk>/payment/reconcile/",
        StaffDeliveryMpesaPaymentReconciliationView.as_view(),
        name="staff-order-payment-reconcile",
    ),
]
