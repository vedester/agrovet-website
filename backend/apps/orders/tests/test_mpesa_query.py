from unittest.mock import Mock

import pytest
from django.test import override_settings

from apps.orders.mpesa import (
    MpesaAPIError,
    MpesaRequestError,
    query_stk_push,
)


pytestmark = pytest.mark.django_db


@pytest.fixture
def mock_query_dependencies(monkeypatch):
    monkeypatch.setattr(
        "apps.orders.mpesa.validate_configuration",
        lambda: None,
    )
    monkeypatch.setattr(
        "apps.orders.mpesa.get_access_token",
        lambda: "test-access-token",
    )
    monkeypatch.setattr(
        "apps.orders.mpesa.timezone.localtime",
        lambda: Mock(strftime=lambda fmt: "20261203120000"),
    )


@override_settings(
    MPESA_SHORTCODE="174379",
    MPESA_PASSKEY="test-passkey",
    MPESA_REQUEST_TIMEOUT=30,
    MPESA_ENVIRONMENT="sandbox",
)
def test_query_stk_push_sends_correct_request(
    monkeypatch,
    mock_query_dependencies,
):
    response = Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {
        "ResponseCode": "0",
        "ResponseDescription": "The service request has been accepted.",
        "MerchantRequestID": "merchant-123",
        "CheckoutRequestID": "checkout-123",
        "ResultCode": "0",
        "ResultDesc": "The service request is processed successfully.",
    }

    post = Mock(return_value=response)
    monkeypatch.setattr("apps.orders.mpesa.requests.post", post)

    result = query_stk_push("checkout-123")

    assert result == {
        "merchant_request_id": "merchant-123",
        "checkout_request_id": "checkout-123",
        "result_code": "0",
        "result_description": "The service request is processed successfully.",
    }

    args, kwargs = post.call_args

    assert args[0] == (
        "https://sandbox.safaricom.co.ke/mpesa/stkpushquery/v1/query"
    )
    assert kwargs["headers"] == {
        "Authorization": "Bearer test-access-token"
    }
    assert kwargs["timeout"] == 30

    payload = kwargs["json"]
    assert payload["BusinessShortCode"] == "174379"
    assert payload["Timestamp"] == "20261203120000"
    assert payload["CheckoutRequestID"] == "checkout-123"
    assert payload["Password"]


@override_settings(
    MPESA_SHORTCODE="174379",
    MPESA_PASSKEY="test-passkey",
    MPESA_REQUEST_TIMEOUT=30,
    MPESA_ENVIRONMENT="sandbox",
)
def test_query_stk_push_returns_failed_transaction_result(
    monkeypatch,
    mock_query_dependencies,
):
    response = Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {
        "ResponseCode": "0",
        "CheckoutRequestID": "checkout-123",
        "ResultCode": "1032",
        "ResultDesc": "Request cancelled by user.",
    }

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.post",
        Mock(return_value=response),
    )

    result = query_stk_push("checkout-123")

    assert result["result_code"] == "1032"
    assert result["result_description"] == "Request cancelled by user."


@pytest.mark.parametrize("checkout_request_id", ["", " ", None, 123])
def test_query_stk_push_rejects_invalid_checkout_request_id(
    checkout_request_id,
    mock_query_dependencies,
):
    with pytest.raises(ValueError):
        query_stk_push(checkout_request_id)


@override_settings(
    MPESA_SHORTCODE="174379",
    MPESA_PASSKEY="test-passkey",
    MPESA_REQUEST_TIMEOUT=30,
    MPESA_ENVIRONMENT="sandbox",
)
def test_query_stk_push_handles_connection_error(
    monkeypatch,
    mock_query_dependencies,
):
    import requests

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.post",
        Mock(side_effect=requests.Timeout()),
    )

    with pytest.raises(MpesaRequestError):
        query_stk_push("checkout-123")


@override_settings(
    MPESA_SHORTCODE="174379",
    MPESA_PASSKEY="test-passkey",
    MPESA_REQUEST_TIMEOUT=30,
    MPESA_ENVIRONMENT="sandbox",
)
def test_query_stk_push_handles_safaricom_rejection(
    monkeypatch,
    mock_query_dependencies,
):
    response = Mock()
    response.status_code = 400
    response.ok = False
    response.text = "Safaricom rejected the request."

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.post",
        Mock(return_value=response),
    )

    with pytest.raises(MpesaAPIError):
        query_stk_push("checkout-123")


@override_settings(
    MPESA_SHORTCODE="174379",
    MPESA_PASSKEY="test-passkey",
    MPESA_REQUEST_TIMEOUT=30,
    MPESA_ENVIRONMENT="sandbox",
)
def test_query_stk_push_rejects_missing_result_code(
    monkeypatch,
    mock_query_dependencies,
):
    response = Mock()
    response.status_code = 200
    response.ok = True
    response.json.return_value = {
        "ResponseCode": "0",
        "CheckoutRequestID": "checkout-123",
    }

    monkeypatch.setattr(
        "apps.orders.mpesa.requests.post",
        Mock(return_value=response),
    )

    with pytest.raises(MpesaRequestError):
        query_stk_push("checkout-123")
