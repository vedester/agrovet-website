
from django.urls import path
app_name = "website_admin"

from .views import (
    StaffDeliveryLocationDetailView,
    StaffDeliveryLocationListCreateView,
    StaffDeliveryZoneDetailView,
    StaffDeliveryZoneListCreateView,
    StaffSiteSettingsView,
)

urlpatterns = [
    path("", StaffSiteSettingsView.as_view(), name="staff-site-settings"),

    path(
        "delivery/zones/",
        StaffDeliveryZoneListCreateView.as_view(),
        name="staff-delivery-zones",
    ),
    path(
        "delivery/zones/<int:pk>/",
        StaffDeliveryZoneDetailView.as_view(),
        name="staff-delivery-zone-detail",
    ),
    path(
        "delivery/locations/",
        StaffDeliveryLocationListCreateView.as_view(),
        name="staff-delivery-locations",
    ),
    path(
        "delivery/locations/<int:pk>/",
        StaffDeliveryLocationDetailView.as_view(),
        name="staff-delivery-location-detail",
    ),
]