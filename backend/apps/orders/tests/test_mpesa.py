import base64
from decimal import Decimal
from unittest.mock import Mock

import pytest
import requests
from django.test import override_settings

from apps.orders.mpesa import (
    MpesaAPIError,
    MpesaConfigurationError,
    MpesaRequestError,
    build_stk_password,
    get_access_token,
    get_base_url,
    initiate_stk_push,
    normalize_phone_number,
)


DARAAJA_SETTINGS = {
    "MPESA_ENVIRONMENT": "sandbox",
    "MPESA_CONSUMER_KEY": "test-consumer-key",
    "MPESA_CONSUMER_SECRET": "test-consumer-secret",
    "MPESA_PASSKEY": "test-passkey",
    "MPESA_SHORTCODE": "174379",
    "MPESA_TRANSACTION_TYPE": "CustomerPayBillOnline",
    "MPESA_CALLBACK_URL": "https://example.com/api/v1/orders/mpesa/callback/",
    "MPESA_REQUEST_TIMEOUT": 10,
}


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("0712345678", "254712345678"),
        ("0112345678", "254112345678"),
        ("254712345678", "254712345678"),
        ("+254712345678", "254712345678"),
        (" 0712 345 678 ", "254712345678"),
    ],
)
def test_normalize_kenyan_phone_number(phone, expected):
    assert normalize_phone_number(phone) == expected


@pytest.mark.parametrize(
    "phone",
    [
        "",
        "071234",
        "0612345678",
        "254612345678",
        "123456789",
        "25471234567899",
    ],
)
def test_reject_invalid_kenyan_phone_number(phone):
    with pytest.raises(ValueError):
        normalize_phone_number(phone)


@override_settings(**DARAAJA_SETTINGS)
def test_get_base_url_uses_sandbox():
    assert get_base_url() == "https://sandbox.safaricom.co.ke"


@override_settings(**{**DARAAJA_SETTINGS, "MPESA_ENVIRONMENT": "live"})
def test_get_base_url_uses_live_environment():
    assert get_base_url() == "https://api.safaricom.co.ke"


@override_settings(**{**DARAAJA_SETTINGS, "MPESA_ENVIRONMENT": "invalid"})
def test_reject_unsupported_environment():
    with pytest.raises(MpesaConfigurationError):
        get_base_url()


@override_settings(**DARAAJA_SETTINGS)
def test_build_stk_password():
    timestamp = "20261203083000"
    expected_raw = "174379test-passkey20261203083000"
    expected = base64.b64encode(
        expected_raw.encode("utf-8")
    ).decode("utf-8")

    assert build_stk_password(timestamp) == expected


@override_settings(**DARAAJA_SETTINGS)
def test_get_access_token(monkeypatch):
    response = Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {"access_token": "test-access-token"}

    get_mock = Mock(return_value=response)
    monkeypatch.setattr("apps.orders.mpesa.requests.get", get_mock)

    token = get_access_token()

    assert token == "test-access-token"
    assert get_mock.call_args.args[0] == (
        "https://sandbox.safaricom.co.ke/"
        "oauth/v1/generate?grant_type=client_credentials"
    )
    assert get_mock.call_args.kwargs["timeout"] == 10


@override_settings(**DARAAJA_SETTINGS)
def test_get_access_token_handles_network_error(monkeypatch):
    monkeypatch.setattr(
        "apps.orders.mpesa.requests.get",
        Mock(side_effect=requests.Timeout),
    )

    with pytest.raises(MpesaRequestError):
        get_access_token()


@override_settings(**DARAAJA_SETTINGS)
def test_get_access_token_handles_rejected_credentials(monkeypatch):
    response = Mock()
    response.status_code = 401
    response.ok = False

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.get",
        Mock(return_value=response),
    )

    with pytest.raises(MpesaAPIError):
        get_access_token()


@override_settings(**DARAAJA_SETTINGS)
def test_stk_push_sends_expected_payload(monkeypatch):
    oauth_response = Mock()
    oauth_response.status_code = 200
    oauth_response.ok = True
    oauth_response.json.return_value = {
        "access_token": "test-access-token",
    }

    stk_response = Mock()
    stk_response.status_code = 200
    stk_response.ok = True
    stk_response.json.return_value = {
        "ResponseCode": "0",
        "MerchantRequestID": "merchant-123",
        "CheckoutRequestID": "checkout-123",
        "CustomerMessage": "STK sent",
    }

    get_mock = Mock(return_value=oauth_response)
    post_mock = Mock(return_value=stk_response)

    monkeypatch.setattr("apps.orders.mpesa.requests.get", get_mock)
    monkeypatch.setattr("apps.orders.mpesa.requests.post", post_mock)

    result = initiate_stk_push(
        phone_number="0712345678",
        amount=Decimal("500.00"),
        account_reference="AGV-ABC123",
        description="Agrovet order",
    )

    assert result == {
        "merchant_request_id": "merchant-123",
        "checkout_request_id": "checkout-123",
        "customer_message": "STK sent",
    }

    args, kwargs = post_mock.call_args
    assert args[0] == (
        "https://sandbox.safaricom.co.ke/"
        "mpesa/stkpush/v1/processrequest"
    )
    assert kwargs["json"]["Amount"] == 500
    assert kwargs["json"]["PartyA"] == "254712345678"
    assert kwargs["json"]["PhoneNumber"] == "254712345678"
    assert kwargs["json"]["BusinessShortCode"] == "174379"
    assert kwargs["json"]["AccountReference"] == "AGV-ABC123"
    assert kwargs["headers"]["Authorization"] == "Bearer test-access-token"


@pytest.mark.parametrize(
    "amount",
    [
        Decimal("0.00"),
        Decimal("-1.00"),
        Decimal("100.50"),
    ],
)
@override_settings(**DARAAJA_SETTINGS)
def test_stk_push_rejects_invalid_amount(monkeypatch, amount):
    get_mock = Mock()
    monkeypatch.setattr("apps.orders.mpesa.requests.get", get_mock)

    with pytest.raises(ValueError):
        initiate_stk_push(
            phone_number="0712345678",
            amount=amount,
            account_reference="AGV-ABC123",
            description="Agrovet order",
        )

    get_mock.assert_not_called()


@override_settings(**DARAAJA_SETTINGS)
def test_stk_push_rejects_non_https_callback(monkeypatch):
    from django.test import override_settings

    with override_settings(
        MPESA_CALLBACK_URL="http://example.com/callback/"
    ):
        with pytest.raises(MpesaConfigurationError):
            initiate_stk_push(
                phone_number="0712345678",
                amount=Decimal("500.00"),
                account_reference="AGV-ABC123",
                description="Agrovet order",
            )


@override_settings(**DARAAJA_SETTINGS)
def test_stk_push_keeps_network_failure_ambiguous(monkeypatch):
    oauth_response = Mock()
    oauth_response.status_code = 200
    oauth_response.ok = True
    oauth_response.json.return_value = {
        "access_token": "test-access-token",
    }

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.get",
        Mock(return_value=oauth_response),
    )
    monkeypatch.setattr(
        "apps.orders.mpesa.requests.post",
        Mock(side_effect=requests.Timeout),
    )

    with pytest.raises(MpesaRequestError, match="outcome is unknown"):
        initiate_stk_push(
            phone_number="0712345678",
            amount=Decimal("500.00"),
            account_reference="AGV-ABC123",
            description="Agrovet order",
        )
