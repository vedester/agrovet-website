
from django.urls import path

from apps.orders.customer_views import (
    CustomerOrderCreateView,
    CustomerOrderDetailView,
    CustomerOrderListView,
    PhoneSessionCustomerOrderListView,
    PhoneSessionCustomerOrderDetailView,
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
        "customer/phone/mine/",
        PhoneSessionCustomerOrderListView.as_view(),
        name="phone-customer-order-list",
    ),
    path(
        "customer/phone/<str:reference>/",
        PhoneSessionCustomerOrderDetailView.as_view(),
        name="phone-customer-order-detail",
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
