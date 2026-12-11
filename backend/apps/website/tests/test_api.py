import pytest

from apps.website.models import (
    DeliveryLocation,
    DeliveryZone,
    SiteSettings,
)
from apps.website.validators import default_opening_hours

pytestmark = pytest.mark.django_db

PUBLIC = "/api/v1/site/"
STAFF = "/api/v1/admin/site/"

# Pinned on purpose: adding a field to the public response must be a deliberate choice.
PUBLIC_FIELDS = {
    "business_name",
    "tagline",
    "about_text",
    "phone",
    "whatsapp_number",
    "whatsapp_url",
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
}


def test_public_settings_have_a_fixed_shape_and_never_write(anon_client):
    response = anon_client.get(PUBLIC)

    assert response.status_code == 200
    assert set(response.data) == PUBLIC_FIELDS
    assert response.data["whatsapp_url"] == ""
    assert len(response.data["opening_hours"]) == 7
    assert "public" in response["Cache-Control"]
    assert SiteSettings.objects.count() == 0


def test_public_settings_ignore_bad_tokens_and_are_read_only(anon_client):
    anon_client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
    assert anon_client.get(PUBLIC).status_code == 200
    assert anon_client.post(PUBLIC, {"business_name": "x"}, format="json").status_code == 405


def test_public_settings_need_one_query(anon_client, django_assert_max_num_queries):
    SiteSettings.load()
    with django_assert_max_num_queries(1):
        assert anon_client.get(PUBLIC).status_code == 200


@pytest.mark.parametrize("method", ["get", "patch"])
def test_staff_endpoint_requires_staff(method, anon_client, plain_client):
    assert getattr(anon_client, method)(STAFF).status_code == 401
    assert getattr(plain_client, method)(STAFF).status_code == 403


def test_staff_update_normalises_whatsapp_and_the_storefront_sees_it(staff_client, anon_client):
    hours = default_opening_hours()
    hours[6] = {"day": "sun", "closed": False, "opens": "09:00", "closes": "13:00"}

    response = staff_client.patch(
        STAFF,
        {
            "business_name": "Mwangaza Agrovet",
            "whatsapp_number": "0712 345 678",
            "phone": "+254 712 345 678",
            "facebook_url": "https://facebook.com/mwangaza",
            "opening_hours": hours,
        },
        format="json",
    )

    assert response.status_code == 200, response.data
    assert response.data["whatsapp_number"] == "254712345678"
    assert response.data["whatsapp_url"] == "https://wa.me/254712345678"

    public = anon_client.get(PUBLIC).data
    assert public["business_name"] == "Mwangaza Agrovet"
    assert public["whatsapp_url"] == "https://wa.me/254712345678"
    assert public["opening_hours"][6]["opens"] == "09:00"


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"whatsapp_number": "12345"}, "whatsapp_number"),
        ({"phone": "call me maybe"}, "phone"),
        ({"email": "not-an-email"}, "email"),
        ({"facebook_url": "http://facebook.com/x"}, "facebook_url"),
        ({"instagram_url": "javascript:alert(1)"}, "instagram_url"),
        ({"opening_hours": [{"day": "mon"}]}, "opening_hours"),
    ],
)
def test_staff_update_rejects_bad_values(staff_client, payload, field):
    response = staff_client.patch(STAFF, payload, format="json")
    assert response.status_code == 400
    assert field in response.data


def test_partial_update_keeps_other_fields_and_put_is_not_allowed(staff_client):
    staff_client.patch(
        STAFF,
        {"business_name": "Mwangaza", "tagline": "Farm inputs you can trust"},
        format="json",
    )
    staff_client.patch(STAFF, {"tagline": "New tagline"}, format="json")

    current = staff_client.get(STAFF).data
    assert current["business_name"] == "Mwangaza"
    assert current["tagline"] == "New tagline"
    assert "updated_at" in current
    assert staff_client.put(STAFF, {}, format="json").status_code == 405




DELIVERY_PUBLIC = f"{PUBLIC}delivery/"
DELIVERY_ZONES = f"{STAFF}delivery/zones/"
DELIVERY_LOCATIONS = f"{STAFF}delivery/locations/"


def test_public_delivery_options_only_show_active_zones_and_locations(
    anon_client,
):
    active_zone = DeliveryZone.objects.create(name="Juja")
    inactive_zone = DeliveryZone.objects.create(
        name="Thika",
        is_active=False,
    )
    empty_zone = DeliveryZone.objects.create(name="Ruiru")

    DeliveryLocation.objects.create(
        zone=active_zone,
        name="Juja Gate",
        delivery_fee="100.00",
        free_delivery_threshold="2000.00",
    )
    DeliveryLocation.objects.create(
        zone=active_zone,
        name="Juja Town",
        delivery_fee="150.00",
        is_active=False,
    )
    DeliveryLocation.objects.create(
        zone=inactive_zone,
        name="Thika Town",
        delivery_fee="200.00",
    )

    response = anon_client.get(DELIVERY_PUBLIC)

    assert response.status_code == 200
    assert "public" in response["Cache-Control"]
    assert len(response.data["zones"]) == 1

    zone = response.data["zones"][0]
    assert zone["id"] == active_zone.id
    assert zone["name"] == "Juja"
    assert zone["locations"] == [
        {
            "id": active_zone.locations.get(name="Juja Gate").id,
            "name": "Juja Gate",
            "delivery_fee": "100.00",
            "free_delivery_threshold": "2000.00",
        }
    ]


def test_public_delivery_options_ignore_invalid_tokens_and_are_read_only(
    anon_client,
):
    anon_client.credentials(
        HTTP_AUTHORIZATION="Bearer not-a-real-token"
    )

    assert anon_client.get(DELIVERY_PUBLIC).status_code == 200
    assert anon_client.post(
        DELIVERY_PUBLIC,
        {},
        format="json",
    ).status_code == 405


@pytest.mark.parametrize(
    "url",
    [
        DELIVERY_ZONES,
        f"{DELIVERY_ZONES}1/",
        DELIVERY_LOCATIONS,
        f"{DELIVERY_LOCATIONS}1/",
    ],
)
def test_delivery_management_requires_staff(
    anon_client,
    plain_client,
    url,
):
    assert anon_client.get(url).status_code == 401
    assert plain_client.get(url).status_code == 403


def test_staff_can_create_and_update_delivery_zone(staff_client):
    response = staff_client.post(
        DELIVERY_ZONES,
        {
            "name": "Juja",
            "is_active": True,
            "sort_order": 1,
        },
        format="json",
    )

    assert response.status_code == 201, response.data
    zone_id = response.data["id"]

    update = staff_client.patch(
        f"{DELIVERY_ZONES}{zone_id}/",
        {
            "name": "Juja and Surrounding Areas",
            "sort_order": 2,
        },
        format="json",
    )

    assert update.status_code == 200, update.data
    assert update.data["name"] == "Juja and Surrounding Areas"
    assert update.data["sort_order"] == 2


def test_staff_can_create_and_update_delivery_location(staff_client):
    zone = DeliveryZone.objects.create(name="Juja")

    response = staff_client.post(
        DELIVERY_LOCATIONS,
        {
            "zone": zone.id,
            "name": "Juja Gate",
            "delivery_fee": "100.00",
            "free_delivery_threshold": "2000.00",
            "is_active": True,
            "sort_order": 1,
        },
        format="json",
    )

    assert response.status_code == 201, response.data
    location_id = response.data["id"]
    assert response.data["zone_name"] == "Juja"

    update = staff_client.patch(
        f"{DELIVERY_LOCATIONS}{location_id}/",
        {
            "delivery_fee": "150.00",
            "free_delivery_threshold": None,
        },
        format="json",
    )

    assert update.status_code == 200, update.data
    assert update.data["delivery_fee"] == "150.00"
    assert update.data["free_delivery_threshold"] is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("delivery_fee", "-1.00"),
        ("free_delivery_threshold", "-1.00"),
    ],
)
def test_staff_cannot_create_location_with_negative_amounts(
    staff_client,
    field,
    value,
):
    zone = DeliveryZone.objects.create(name="Juja")

    payload = {
        "zone": zone.id,
        "name": "Juja Gate",
        "delivery_fee": "100.00",
        "free_delivery_threshold": "2000.00",
    }
    payload[field] = value

    response = staff_client.post(
        DELIVERY_LOCATIONS,
        payload,
        format="json",
    )

    assert response.status_code == 400
    assert field in response.data


def test_staff_cannot_create_duplicate_location_name_in_same_zone(
    staff_client,
):
    zone = DeliveryZone.objects.create(name="Juja")

    DeliveryLocation.objects.create(
        zone=zone,
        name="Juja Gate",
        delivery_fee="100.00",
    )

    response = staff_client.post(
        DELIVERY_LOCATIONS,
        {
            "zone": zone.id,
            "name": "juja gate",
            "delivery_fee": "150.00",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "name" in response.data


def test_same_location_name_is_allowed_in_different_zones(staff_client):
    first_zone = DeliveryZone.objects.create(name="Juja")
    second_zone = DeliveryZone.objects.create(name="Thika")

    DeliveryLocation.objects.create(
        zone=first_zone,
        name="Town Centre",
        delivery_fee="100.00",
    )

    response = staff_client.post(
        DELIVERY_LOCATIONS,
        {
            "zone": second_zone.id,
            "name": "Town Centre",
            "delivery_fee": "150.00",
        },
        format="json",
    )

    assert response.status_code == 201, response.data


def test_delivery_management_does_not_allow_put_or_delete(staff_client):
    zone = DeliveryZone.objects.create(name="Juja")

    location = DeliveryLocation.objects.create(
        zone=zone,
        name="Juja Gate",
        delivery_fee="100.00",
    )

    assert staff_client.put(
        f"{DELIVERY_ZONES}{zone.id}/",
        {},
        format="json",
    ).status_code == 405

    assert staff_client.delete(
        f"{DELIVERY_ZONES}{zone.id}/",
    ).status_code == 405

    assert staff_client.put(
        f"{DELIVERY_LOCATIONS}{location.id}/",
        {},
        format="json",
    ).status_code == 405

    assert staff_client.delete(
        f"{DELIVERY_LOCATIONS}{location.id}/",
    ).status_code == 405

def test_staff_cannot_create_duplicate_zone_name_case_insensitively(
    staff_client,
):
    DeliveryZone.objects.create(name="Juja")

    response = staff_client.post(
        DELIVERY_ZONES,
        {
            "name": "juja",
            "is_active": True,
            "sort_order": 0,
        },
        format="json",
    )

    assert response.status_code == 400
    assert "name" in response.data