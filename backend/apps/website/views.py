from rest_framework import generics
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsStaffUser
from apps.core.views import PublicReadOnlyMixin

from django.db.models import Prefetch

from .models import DeliveryLocation, DeliveryZone, SiteSettings
from .serializers import (
    PublicDeliveryZoneSerializer,
    PublicSiteSettingsSerializer,
    StaffDeliveryLocationSerializer,
    StaffDeliveryZoneSerializer,
    StaffSiteSettingsSerializer,
)


class PublicSiteSettingsView(PublicReadOnlyMixin, APIView):
    def get(self, request):
        return Response(PublicSiteSettingsSerializer(SiteSettings.current()).data)


class StaffSiteSettingsView(RetrieveUpdateAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffSiteSettingsSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return SiteSettings.load()


class PublicDeliveryOptionsView(PublicReadOnlyMixin, APIView):
    def get(self, request):
        active_locations = DeliveryLocation.objects.filter(
            is_active=True,
        ).order_by("sort_order", "name")

        zones = (
            DeliveryZone.objects
            .filter(
                is_active=True,
                locations__is_active=True,
            )
            .prefetch_related(
                Prefetch(
                    "locations",
                    queryset=active_locations,
                    to_attr="active_locations",
                )
            )
            .distinct()
        )

        return Response({
            "zones": PublicDeliveryZoneSerializer(
                zones,
                many=True,
            ).data
        })


class StaffDeliveryZoneListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffDeliveryZoneSerializer
    queryset = DeliveryZone.objects.all()
    http_method_names = ["get", "post", "head", "options"]


class StaffDeliveryZoneDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffDeliveryZoneSerializer
    queryset = DeliveryZone.objects.all()
    http_method_names = ["get", "patch", "head", "options"]


class StaffDeliveryLocationListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffDeliveryLocationSerializer
    queryset = DeliveryLocation.objects.select_related("zone").all()
    http_method_names = ["get", "post", "head", "options"]


class StaffDeliveryLocationDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsStaffUser]
    serializer_class = StaffDeliveryLocationSerializer
    queryset = DeliveryLocation.objects.select_related("zone").all()
    http_method_names = ["get", "patch", "head", "options"]