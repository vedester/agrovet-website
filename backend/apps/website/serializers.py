from rest_framework import serializers

from apps.core.serializers import ModelCleanSerializerMixin
from .models import (
    DeliveryLocation,
    DeliveryZone,
    SiteSettings,
)
from .phone import normalise_whatsapp
from .validators import https_url, validate_opening_hours

BUSINESS_FIELDS = (
    "business_name",
    "tagline",
    "about_text",
    "phone",
    "whatsapp_number",
    "whatsapp_greeting",
    "email",
    "address",
    "google_maps_url",
    "opening_hours",
    "hours_note",
    "facebook_url",
    "instagram_url",
    "tiktok_url",
    "order_note",
    "seo_title",
    "seo_description",
)


def _whatsapp_url(obj) -> str:
    return f"https://wa.me/{obj.whatsapp_number}" if obj.whatsapp_number else ""


def _link_field(max_length: int) -> serializers.CharField:
    """A link that must start with https://.

    Declared explicitly because DRF replaces any URLValidator found on a model
    URLField with its own, which would quietly re-allow http:// links.
    """
    return serializers.CharField(
        max_length=max_length,
        allow_blank=True,
        required=False,
        validators=[https_url],
    )


class PublicSiteSettingsSerializer(serializers.ModelSerializer):
    """What the storefront sees. Every field here is public by design."""

    whatsapp_url = serializers.SerializerMethodField()

    class Meta:
        model = SiteSettings
        fields = (*BUSINESS_FIELDS, "whatsapp_url")
        read_only_fields = fields

    def get_whatsapp_url(self, obj):
        return _whatsapp_url(obj)


class StaffSiteSettingsSerializer(ModelCleanSerializerMixin, serializers.ModelSerializer):
    opening_hours = serializers.JSONField(validators=[validate_opening_hours])
    google_maps_url = _link_field(500)
    facebook_url = _link_field(300)
    instagram_url = _link_field(300)
    tiktok_url = _link_field(300)
    whatsapp_url = serializers.SerializerMethodField()

    class Meta:
        model = SiteSettings
        fields = (*BUSINESS_FIELDS, "whatsapp_url", "updated_at")
        read_only_fields = ("updated_at",)

    def get_whatsapp_url(self, obj):
        return _whatsapp_url(obj)

    def validate_whatsapp_number(self, value):
        if not value:
            return ""
        try:
            return normalise_whatsapp(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class PublicDeliveryLocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryLocation
        fields = (
            "id",
            "name",
            "delivery_fee",
            "free_delivery_threshold",
        )
        read_only_fields = fields


class PublicDeliveryZoneSerializer(serializers.ModelSerializer):
    locations = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryZone
        fields = ("id", "name", "locations")
        read_only_fields = fields

    def get_locations(self, obj):
        return PublicDeliveryLocationSerializer(
            obj.active_locations,
            many=True,
        ).data


class StaffDeliveryZoneSerializer(
    ModelCleanSerializerMixin,
    serializers.ModelSerializer,

):
    def validate_name(self, value):
        duplicates = DeliveryZone.objects.filter(name__iexact=value)

        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)

        if duplicates.exists():
            raise serializers.ValidationError(
                "A delivery zone with this name already exists."
            )

        return value
    class Meta:
        model = DeliveryZone
        fields = (
            "id",
            "name",
            "is_active",
            "sort_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class StaffDeliveryLocationSerializer(
    ModelCleanSerializerMixin,
    serializers.ModelSerializer,
):
    zone_name = serializers.CharField(
        source="zone.name",
        read_only=True,
    )

    delivery_fee = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
    )

    free_delivery_threshold = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = DeliveryLocation
        fields = (
            "id",
            "zone",
            "zone_name",
            "name",
            "delivery_fee",
            "free_delivery_threshold",
            "is_active",
            "sort_order",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "zone_name",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        attrs = super().validate(attrs)

        zone = attrs.get(
            "zone",
            self.instance.zone if self.instance else None,
        )
        name = attrs.get(
            "name",
            self.instance.name if self.instance else None,
        )

        if zone and name:
            duplicates = DeliveryLocation.objects.filter(
                zone=zone,
                name__iexact=name,
            )

            if self.instance:
                duplicates = duplicates.exclude(pk=self.instance.pk)

            if duplicates.exists():
                raise serializers.ValidationError({
                    "name": (
                        "A delivery location with this name "
                        "already exists in this zone."
                    )
                })

        return attrs