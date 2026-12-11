from django.urls import path

from .views import (
    PublicDeliveryOptionsView,
    PublicSiteSettingsView,
)

app_name = "website"

urlpatterns = [
    path("", PublicSiteSettingsView.as_view(), name="site-settings"),
    path(
        "delivery/",
        PublicDeliveryOptionsView.as_view(),
        name="public-delivery-options",
    ),
]