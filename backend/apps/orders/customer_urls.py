
from django.urls import path

from apps.orders.customer_views import (
    CustomerOrderCreateView,
    CustomerOrderDetailView,
    CustomerOrderListView,
)

from apps.orders.payment_views import (
    CustomerMpesaPaymentInitiationView,
    CustomerMpesaPaymentReconciliationView,
    MpesaCallbackView,

)

urlpatterns = [
    path(
        "payment-callback/",
        MpesaCallbackView.as_view(),
        name="payment-callback",
    ),
    path(
        "mpesa/callback/",
        MpesaCallbackView.as_view(),
        name="mpesa-callback",
    ),

    path(
        "",
        CustomerOrderCreateView.as_view(),
        name="customer-order-create",
    ),
    path(
        "mine/",
        CustomerOrderListView.as_view(),
        name="customer-order-list",
    ),
    path(
        "<str:reference>/mpesa/",
        CustomerMpesaPaymentInitiationView.as_view(),
        name="customer-order-mpesa",
    ),
    path(
        "<str:reference>/",
        CustomerOrderDetailView.as_view(),
        name="customer-order-detail",
    ),

    path(
    "<str:reference>/mpesa/reconcile/",
    CustomerMpesaPaymentReconciliationView.as_view(),
    name="customer-order-mpesa-reconcile",
),
]
