import base64
import logging
import re
from decimal import Decimal
from urllib.parse import urljoin

import requests
from django.conf import settings
from django.utils import timezone
from requests.auth import HTTPBasicAuth


logger = logging.getLogger(__name__)


class MpesaError(Exception):
    """Base exception for Daraja integration errors."""


class MpesaConfigurationError(MpesaError):
    """Raised when Daraja settings are incomplete or invalid."""


class MpesaAPIError(MpesaError):
    """Raised when Daraja rejects an API request."""


class MpesaRequestError(MpesaError):
    """Raised when the outcome of an HTTP request is uncertain."""


def get_base_url():
    environment = settings.MPESA_ENVIRONMENT.strip().lower()

    if environment == "sandbox":
        return "https://sandbox.safaricom.co.ke"

    if environment in {"live", "production"}:
        return "https://api.safaricom.co.ke"

    raise MpesaConfigurationError(
        "MPESA_ENVIRONMENT must be sandbox or live."
    )


def validate_configuration():
    required = {
        "MPESA_CONSUMER_KEY": settings.MPESA_CONSUMER_KEY,
        "MPESA_CONSUMER_SECRET": settings.MPESA_CONSUMER_SECRET,
        "MPESA_PASSKEY": settings.MPESA_PASSKEY,
        "MPESA_SHORTCODE": settings.MPESA_SHORTCODE,
        "MPESA_CALLBACK_URL": settings.MPESA_CALLBACK_URL,
    }

    missing = [name for name, value in required.items() if not value]

    if missing:
        raise MpesaConfigurationError(
            "Daraja configuration is incomplete: "
            + ", ".join(missing)
        )

    callback_url = settings.MPESA_CALLBACK_URL.strip()

    if not callback_url.startswith("https://"):
        raise MpesaConfigurationError(
            "The Daraja callback URL must use HTTPS."
        )

    if settings.MPESA_TRANSACTION_TYPE not in {
        "CustomerPayBillOnline",
        "CustomerBuyGoodsOnline",
    }:
        raise MpesaConfigurationError(
            "The configured M-Pesa transaction type is invalid."
        )

    if settings.MPESA_REQUEST_TIMEOUT <= 0:
        raise MpesaConfigurationError(
            "The Daraja request timeout must be positive."
        )


def normalize_phone_number(value):
    """
    Normalize Kenyan mobile numbers to Safaricom's 254XXXXXXXXX format.
    """
    digits = re.sub(r"[\s()+-]", "", str(value or ""))

    if digits.startswith("0"):
        digits = "254" + digits[1:]
    elif digits.startswith("7") or digits.startswith("1"):
        digits = "254" + digits
    elif digits.startswith("+" ):
        digits = digits[1:]

    if not re.fullmatch(r"254(?:7\d{8}|1[01]\d{7})", digits):
        raise ValueError(
            "Enter a valid Kenyan mobile number, for example 0712345678."
        )

    return digits


def get_access_token():
    validate_configuration()

    url = urljoin(
        get_base_url(),
        "/oauth/v1/generate?grant_type=client_credentials",
    )

    try:
        response = requests.get(
            url,
            auth=HTTPBasicAuth(
                settings.MPESA_CONSUMER_KEY,
                settings.MPESA_CONSUMER_SECRET,
            ),
            timeout=settings.MPESA_REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise MpesaRequestError(
            "Could not connect to Safaricom to obtain an access token."
        ) from exc

    if response.status_code >= 500:
        raise MpesaRequestError(
            "Safaricom's authentication service is temporarily unavailable."
        )

    if not response.ok:
        raise MpesaAPIError(
            "Safaricom rejected the authentication request."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise MpesaAPIError(
            "Safaricom returned an invalid authentication response."
        ) from exc

    access_token = payload.get("access_token")

    if not isinstance(access_token, str) or not access_token:
        raise MpesaAPIError(
            "Safaricom did not return an access token."
        )

    return access_token


def build_stk_password(timestamp):
    raw_password = (
        f"{settings.MPESA_SHORTCODE}"
        f"{settings.MPESA_PASSKEY}"
        f"{timestamp}"
    )

    return base64.b64encode(
        raw_password.encode("utf-8")
    ).decode("utf-8")


def initiate_stk_push(*, phone_number, amount, account_reference, description):
    """
    Submit an STK Push request.

    A successful response means Safaricom accepted the request, not that
    the customer completed payment.
    """
    validate_configuration()

    amount = Decimal(str(amount))

    if amount <= 0 or amount != amount.to_integral_value():
        raise ValueError(
            "M-Pesa payments must be a positive whole-KES amount."
        )

    amount = int(amount)
    phone_number = normalize_phone_number(phone_number)

    if not account_reference or len(account_reference) > 12:
        raise ValueError("The M-Pesa account reference is invalid.")

    access_token = get_access_token()
    timestamp = timezone.localtime().strftime("%Y%m%d%H%M%S")

    payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": build_stk_password(timestamp),
        "Timestamp": timestamp,
        "TransactionType": settings.MPESA_TRANSACTION_TYPE,
        "Amount": amount,
        "PartyA": phone_number,
        "PartyB": settings.MPESA_SHORTCODE,
        "PhoneNumber": phone_number,
        "CallBackURL": settings.MPESA_CALLBACK_URL,
        "AccountReference": account_reference,
        "TransactionDesc": str(description)[:13],
    }

    url = urljoin(
        get_base_url(),
        "/mpesa/stkpush/v1/processrequest",
    )

    try:
        response = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=settings.MPESA_REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        # The request may have reached Safaricom before the connection failed.
        # Callers must keep this attempt pending and must not blindly retry.
        raise MpesaRequestError(
            "The STK Push outcome is unknown. Check the payment status "
            "before starting another attempt."
        ) from exc

    if response.status_code >= 500:
        logger.error(
            "Daraja STK Push returned HTTP %s; response body: %r",
            response.status_code,
            response.text[:500],
        )
        raise MpesaRequestError(
            "Safaricom's STK Push service returned a temporary server error. "
            "The payment outcome is unknown."
        )

    if not response.ok:
        logger.error(
            "Daraja STK Push was rejected with HTTP %s; response body: %r",
            response.status_code,
            response.text[:500],
        )
        raise MpesaAPIError(
            "Safaricom rejected the STK Push request."
        )

    try:
        result = response.json()
    except ValueError as exc:
        raise MpesaRequestError(
            "Safaricom returned an unreadable STK Push response."
        ) from exc

    if str(result.get("ResponseCode")) != "0":
        raise MpesaAPIError(
            result.get("ResponseDescription")
            or result.get("errorMessage")
            or "Safaricom did not accept the STK Push request."
        )

    merchant_request_id = result.get("MerchantRequestID")
    checkout_request_id = result.get("CheckoutRequestID")

    if not merchant_request_id or not checkout_request_id:
        raise MpesaRequestError(
            "Safaricom accepted the request but did not return its "
            "payment identifiers. The outcome must be reconciled."
        )

    return {
        "merchant_request_id": str(merchant_request_id),
        "checkout_request_id": str(checkout_request_id),
        "customer_message": result.get(
            "CustomerMessage",
            "Check your phone and enter your M-Pesa PIN.",
        ),
    }


def query_stk_push(checkout_request_id):
    """
    Query the final status of an existing STK Push request.

    ResponseCode indicates whether Safaricom accepted the query.
    ResultCode indicates the transaction outcome.
    """
    validate_configuration()

    if (
        not isinstance(checkout_request_id, str)
        or not checkout_request_id.strip()
        or len(checkout_request_id) > 100
    ):
        raise ValueError("A valid CheckoutRequestID is required.")

    access_token = get_access_token()
    timestamp = timezone.localtime().strftime("%Y%m%d%H%M%S")

    payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": build_stk_password(timestamp),
        "Timestamp": timestamp,
        "CheckoutRequestID": checkout_request_id.strip(),
    }

    url = urljoin(
        get_base_url(),
        "/mpesa/stkpushquery/v1/query",
    )

    try:
        response = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=settings.MPESA_REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise MpesaRequestError(
            "Could not obtain the STK Push transaction status."
        ) from exc

    if response.status_code >= 500:
        logger.error(
            "Daraja STK Query returned HTTP %s; response body: %r",
            response.status_code,
            response.text[:500],
        )
        raise MpesaRequestError(
            "Safaricom's STK Push Query service is temporarily unavailable."
        )

    if not response.ok:
        logger.error(
            "Daraja STK Query was rejected with HTTP %s; response body: %r",
            response.status_code,
            response.text[:500],
        )
        raise MpesaAPIError(
            "Safaricom rejected the STK Push Query request."
        )

    try:
        result = response.json()
    except ValueError as exc:
        raise MpesaRequestError(
            "Safaricom returned an unreadable STK Push Query response."
        ) from exc

    if str(result.get("ResponseCode")) != "0":
        raise MpesaAPIError(
            result.get("ResponseDescription")
            or result.get("errorMessage")
            or "Safaricom could not process the STK Push Query."
        )

    if "ResultCode" not in result:
        raise MpesaRequestError(
            "Safaricom accepted the query but did not return a transaction result."
        )

    return {
        "merchant_request_id": str(result.get("MerchantRequestID", "")),
        "checkout_request_id": str(
            result.get("CheckoutRequestID", checkout_request_id)
        ),
        "result_code": str(result["ResultCode"]),
        "result_description": str(result.get("ResultDesc", "")),
    }
