import re
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CustomerPhoneSession, PhoneOTPChallenge
from apps.accounts.phone_otp import (
    InvalidPhoneOTP,
    _hash_code,
    request_phone_otp,
    verify_phone_otp,
)
from apps.orders.models import Order


pytestmark = pytest.mark.django_db

PHONE = "0712345678"
NORMALIZED_PHONE = "254712345678"
EMAIL = "jane@example.com"

REQUEST_URL = "/api/v1/auth/customer/phone/request-otp/"
VERIFY_URL = "/api/v1/auth/customer/phone/verify-otp/"
LOGOUT_URL = "/api/v1/auth/customer/phone/logout/"

GENERIC_RESPONSE = (
    "If an order matches the supplied phone number and email address, "
    "a one-time code has been sent."
)


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def matching_order():
    return Order.objects.create(
        customer_name="Jane Buyer",
        customer_email=EMAIL,
        customer_phone=PHONE,
        customer_phone_normalized=NORMALIZED_PHONE,
        payment_method=Order.PaymentMethod.MPESA,
        subtotal=Decimal("100.00"),
        delivery_fee=Decimal("0.00"),
        total_amount=Decimal("100.00"),
    )


def extract_code():
    assert len(mail.outbox) == 1
    match = re.search(r"one-time code is (\d{6})", mail.outbox[0].body)
    assert match, "Email did not contain a six-digit OTP."
    return match.group(1)


def test_request_otp_emails_code_without_exposing_it(api, matching_order):
    mail.outbox.clear()

    response = api.post(
        REQUEST_URL,
        {"phone_number": PHONE, "email": EMAIL},
        format="json",
    )

    assert response.status_code == 200
    assert response.data == {"detail": GENERIC_RESPONSE}
    assert EMAIL not in str(response.data)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [EMAIL]

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert challenge.consumed_at is None
    assert challenge.email == EMAIL
    assert challenge.code_hash != extract_code()


def test_unknown_phone_gets_same_generic_response(api):
    mail.outbox.clear()

    response = api.post(
        REQUEST_URL,
        {"phone_number": "0798765432", "email": EMAIL},
        format="json",
    )

    assert response.status_code == 200
    assert response.data == {"detail": GENERIC_RESPONSE}
    assert mail.outbox == []

    challenge = PhoneOTPChallenge.objects.get(
        phone_number="254798765432"
    )
    assert challenge.consumed_at is not None



def test_wrong_email_gets_same_generic_response_without_sending_otp(
    api,
    matching_order,
):
    mail.outbox.clear()

    response = api.post(
        REQUEST_URL,
        {"phone_number": PHONE, "email": "wrong@example.com"},
        format="json",
    )

    assert response.status_code == 200
    assert response.data == {"detail": GENERIC_RESPONSE}
    assert mail.outbox == []

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert challenge.email == "wrong@example.com"
    assert challenge.consumed_at is not None


def test_otp_cannot_be_verified_with_a_different_email(matching_order):
    request_phone_otp(PHONE, EMAIL)
    code = extract_code()

    with pytest.raises(InvalidPhoneOTP):
        verify_phone_otp(PHONE, "wrong@example.com", code)

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert challenge.attempts == 0
    assert challenge.consumed_at is None
    assert CustomerPhoneSession.objects.count() == 0

    raw_token, normalized_phone = verify_phone_otp(PHONE, EMAIL, code)

    assert normalized_phone == NORMALIZED_PHONE
    session = CustomerPhoneSession.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert session.email == EMAIL
    assert session.token_hash != raw_token


def test_email_failure_consumes_challenge(matching_order):
    with patch("apps.accounts.phone_otp.send_mail", return_value=0):
        request_phone_otp(PHONE, EMAIL)

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert challenge.consumed_at is not None


def test_email_exception_consumes_challenge(matching_order):
    with patch(
        "apps.accounts.phone_otp.send_mail",
        side_effect=RuntimeError("SMTP unavailable"),
    ):
        request_phone_otp(PHONE, EMAIL)

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert challenge.consumed_at is not None


def test_request_cooldown_prevents_duplicate_email(matching_order):
    mail.outbox.clear()

    request_phone_otp(PHONE, EMAIL)
    request_phone_otp(PHONE, EMAIL)

    assert len(mail.outbox) == 1
    assert PhoneOTPChallenge.objects.filter(
        phone_number=NORMALIZED_PHONE
    ).count() == 1


def test_wrong_otp_increments_attempts_and_consumes_after_five(
    matching_order,
):
    request_phone_otp(PHONE, EMAIL)

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )

    for expected_attempt in range(1, 6):
        with pytest.raises(InvalidPhoneOTP):
            verify_phone_otp(PHONE, EMAIL, "000000")

        challenge.refresh_from_db()
        assert challenge.attempts == expected_attempt

    assert challenge.consumed_at is not None
    assert CustomerPhoneSession.objects.count() == 0


def test_expired_otp_is_rejected(matching_order):
    request_phone_otp(PHONE, EMAIL)

    challenge = PhoneOTPChallenge.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    challenge.expires_at = timezone.now()
    challenge.save(update_fields=["expires_at"])

    code = extract_code()

    with pytest.raises(InvalidPhoneOTP):
        verify_phone_otp(PHONE, EMAIL, code)

    assert CustomerPhoneSession.objects.count() == 0


def test_valid_otp_creates_session_and_can_only_be_used_once(
    matching_order,
):
    request_phone_otp(PHONE, EMAIL)
    code = extract_code()

    raw_token, normalized_phone = verify_phone_otp(PHONE, EMAIL, code)

    assert normalized_phone == NORMALIZED_PHONE
    assert isinstance(raw_token, str)
    assert len(raw_token) >= 40

    session = CustomerPhoneSession.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert session.token_hash != raw_token
    assert session.email == EMAIL
    assert session.revoked_at is None

    with pytest.raises(InvalidPhoneOTP):
        verify_phone_otp(PHONE, EMAIL, code)

    assert CustomerPhoneSession.objects.count() == 1


def test_logout_revokes_phone_session(api, matching_order):
    request_phone_otp(PHONE, EMAIL)
    code = extract_code()
    raw_token, _ = verify_phone_otp(PHONE, EMAIL, code)

    response = api.post(
        LOGOUT_URL,
        HTTP_X_CUSTOMER_PHONE_SESSION=raw_token,
    )

    assert response.status_code == 204

    session = CustomerPhoneSession.objects.get(
        phone_number=NORMALIZED_PHONE
    )
    assert session.revoked_at is not None
