import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.orders.models import Order
from apps.orders.mpesa import normalize_phone_number

from .models import CustomerPhoneSession, PhoneOTPChallenge


logger = logging.getLogger(__name__)

OTP_LIFETIME = timedelta(minutes=5)
SESSION_LIFETIME = timedelta(days=30)
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN = timedelta(seconds=60)
OTP_WINDOW = timedelta(minutes=15)
OTP_MAX_REQUESTS_PER_PHONE = 3


class PhoneOTPError(Exception):
    """Base exception for customer phone OTP authentication."""


class InvalidPhoneOTP(PhoneOTPError):
    """The supplied phone number or OTP is invalid."""


class PhoneOTPRateLimited(PhoneOTPError):
    """The phone number has exceeded its OTP request limit."""


def _normalize_email(raw_email):
    if not isinstance(raw_email, str):
        raise ValueError("Enter a valid email address.")
    email = raw_email.strip().lower()
    if not email or len(email) > 254 or "@" not in email:
        raise ValueError("Enter a valid email address.")
    return email


def _hash_code(phone_number, email, code):
    return salted_hmac(
        "customer-phone-order-access",
        f"{phone_number}:{email}:{code}",
    ).hexdigest()


def _hash_session_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def request_phone_otp(raw_phone_number, raw_email, ip_address=None):
    """Create a challenge and email its code only for a matching order pair."""
    phone_number = normalize_phone_number(raw_phone_number)
    email = _normalize_email(raw_email)
    now = timezone.now()

    with transaction.atomic():
        recent_challenges = PhoneOTPChallenge.objects.filter(
            phone_number=phone_number,
            created_at__gte=now - OTP_WINDOW,
        ).order_by("-created_at")

        if recent_challenges.count() >= OTP_MAX_REQUESTS_PER_PHONE:
            return

        latest = recent_challenges.first()
        if latest and latest.created_at > now - OTP_RESEND_COOLDOWN:
            return

        code = f"{secrets.randbelow(1_000_000):06d}"

        challenge = PhoneOTPChallenge.objects.create(
            phone_number=phone_number,
            email=email,
            code_hash=_hash_code(phone_number, email, code),
            expires_at=now + OTP_LIFETIME,
        )

        # Keep only the newest unconsumed challenge for this phone number.
        PhoneOTPChallenge.objects.filter(
            phone_number=phone_number,
            consumed_at__isnull=True,
        ).exclude(pk=challenge.pk).update(consumed_at=now)

    matching_order_exists = Order.objects.filter(
        customer_phone_normalized=phone_number,
        customer_email__iexact=email,
    ).exists()

    if not matching_order_exists:
        PhoneOTPChallenge.objects.filter(pk=challenge.pk).update(
            consumed_at=timezone.now()
        )
        return

    if (
        settings.EMAIL_BACKEND.endswith("smtp.EmailBackend")
        and not getattr(settings, "EMAIL_HOST", "").strip()
    ):
        logger.error(
            "Customer OTP email is unavailable because SMTP host is not configured."
        )
        PhoneOTPChallenge.objects.filter(pk=challenge.pk).update(
            consumed_at=timezone.now()
        )
        return

    try:
        sent = send_mail(
            subject="Your Agrovet order access code",
            message=(
                f"Your one-time code is {code}.\\n\\n"
                "This code expires in five minutes and can only be used once. "
                "If you did not request it, you can ignore this email."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )

        if sent != 1:
            logger.warning(
                "Customer OTP email was not accepted for challenge %s.",
                challenge.pk,
            )
            PhoneOTPChallenge.objects.filter(pk=challenge.pk).update(
                consumed_at=timezone.now()
            )
    except Exception:
        logger.exception(
            "Unable to send customer OTP email for challenge %s.",
            challenge.pk,
        )
        PhoneOTPChallenge.objects.filter(pk=challenge.pk).update(
            consumed_at=timezone.now()
        )


def verify_phone_otp(raw_phone_number, raw_email, code):
    phone_number = normalize_phone_number(raw_phone_number)
    email = _normalize_email(raw_email)
    now = timezone.now()
    invalid_code = False
    raw_token = None

    with transaction.atomic():
        challenge = (
            PhoneOTPChallenge.objects.select_for_update()
            .filter(
                phone_number=phone_number,
                email=email,
                consumed_at__isnull=True,
            )
            .order_by("-created_at", "-id")
            .first()
        )

        if (
            challenge is None
            or challenge.expires_at <= now
            or challenge.attempts >= OTP_MAX_ATTEMPTS
        ):
            invalid_code = True
        else:
            expected_hash = _hash_code(phone_number, email, code)

            if not hmac.compare_digest(challenge.code_hash, expected_hash):
                challenge.attempts += 1
                update_fields = ["attempts"]

                if challenge.attempts >= OTP_MAX_ATTEMPTS:
                    challenge.consumed_at = now
                    update_fields.append("consumed_at")

                challenge.save(update_fields=update_fields)
                invalid_code = True
            else:
                challenge.consumed_at = now
                challenge.save(update_fields=["consumed_at"])

                raw_token = secrets.token_urlsafe(32)
                CustomerPhoneSession.objects.create(
                    phone_number=phone_number,
                    email=email,
                    token_hash=_hash_session_token(raw_token),
                    expires_at=now + SESSION_LIFETIME,
                )

    if invalid_code:
        raise InvalidPhoneOTP

    return raw_token, phone_number


def get_active_phone_session(raw_token):
    """Return a valid phone session for a raw session token."""
    if not raw_token or not isinstance(raw_token, str):
        return None

    token_hash = _hash_session_token(raw_token)
    now = timezone.now()

    session = CustomerPhoneSession.objects.filter(
        token_hash=token_hash,
        revoked_at__isnull=True,
        expires_at__gt=now,
    ).first()

    if session is not None:
        CustomerPhoneSession.objects.filter(pk=session.pk).update(
            last_used_at=now,
        )
        session.last_used_at = now

    return session

def revoke_phone_session(raw_token):
    if not raw_token:
        return

    token_hash = _hash_session_token(raw_token)
    CustomerPhoneSession.objects.filter(
        token_hash=token_hash,
        revoked_at__isnull=True,
    ).update(revoked_at=timezone.now())
