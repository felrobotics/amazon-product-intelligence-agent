"""CT-05: convert_currency with the exchange-rate API mocked by respx."""

import httpx
import pytest
import respx

from product_intel.config import Settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.tools.currency_converter import (
    ConvertInput,
    ExchangeRateApiProvider,
    convert_currency,
)

OPEN = "https://open.er-api.com/v6/latest/USD"
TABLE = {
    "result": "success",
    "base_code": "USD",
    "time_last_update_unix": 1765238401,
    "rates": {"USD": 1, "COP": 3912.5, "EUR": 0.9123},
}


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.delenv("EXCHANGE_RATE_API_KEY", raising=False)
    return ExchangeRateApiProvider(Settings(_env_file=None, http_timeout_s=1))


def convert(provider, amount, to, frm="USD"):
    return convert_currency(
        ConvertInput(amount=amount, from_currency=frm, to_currency=to), rates=provider
    )


@respx.mock
def test_success_rounds_cop_to_whole_pesos_and_eur_to_cents(provider):
    respx.get(OPEN).respond(json=TABLE)
    r = convert(provider, 248.0, "cop")
    assert r.converted.amount == 970300.0 and r.converted.currency == "COP"
    assert r.rate.rate == 3912.5 and r.rate.provider == "open.er-api.com"
    assert r.rate.as_of.year == 2025
    assert convert(provider, 10, "EUR").converted.amount == 9.12


@respx.mock
def test_cache_hit_makes_one_http_call(provider):
    route = respx.get(OPEN).respond(json=TABLE)
    convert(provider, 1, "COP")
    convert(provider, 2, "EUR")
    assert route.call_count == 1


@respx.mock
def test_cache_expires_after_ttl(monkeypatch):
    monkeypatch.delenv("EXCHANGE_RATE_API_KEY", raising=False)
    p = ExchangeRateApiProvider(Settings(_env_file=None, exchange_rate_ttl_s=0))
    route = respx.get(OPEN).respond(json=TABLE)
    convert(p, 1, "COP")
    convert(p, 1, "COP")
    assert route.call_count == 2


@respx.mock
def test_unknown_target_currency(provider):
    respx.get(OPEN).respond(json=TABLE)
    with pytest.raises(ToolError) as exc:
        convert(provider, 1, "XYZ")
    assert exc.value.code == ErrorCode.INVALID_INPUT and "XYZ" in exc.value.message


@respx.mock
def test_unknown_base_currency(provider):
    respx.get("https://open.er-api.com/v6/latest/XYZ").respond(
        json={"result": "error", "error-type": "unsupported-code"}
    )
    with pytest.raises(ToolError) as exc:
        convert(provider, 1, "USD", frm="XYZ")
    assert exc.value.code == ErrorCode.INVALID_INPUT


@respx.mock
def test_timeout_is_retried_once_then_external_api_error(provider):
    route = respx.get(OPEN).mock(side_effect=httpx.ConnectTimeout("slow"))
    with pytest.raises(ToolError) as exc:
        convert(provider, 1, "COP")
    assert exc.value.code == ErrorCode.EXTERNAL_API_ERROR
    assert route.call_count == 2


@respx.mock
def test_server_error_then_success(provider):
    respx.get(OPEN).mock(side_effect=[httpx.Response(503), httpx.Response(200, json=TABLE)])
    assert convert(provider, 1, "COP").converted.amount == 3913.0  # 3912.5 rounds half up


@respx.mock
def test_same_currency_needs_no_http_call(provider):
    route = respx.get(OPEN).respond(json=TABLE)
    r = convert(provider, 12.345, "USD")
    assert r.converted.amount == 12.35 and r.rate.rate == 1.0
    assert route.call_count == 0


@respx.mock
def test_keyed_endpoint_when_api_key_is_set():
    p = ExchangeRateApiProvider(Settings(_env_file=None, exchange_rate_api_key="k123"))
    route = respx.get("https://v6.exchangerate-api.com/v6/k123/latest/USD").respond(
        json={
            **{k: v for k, v in TABLE.items() if k != "rates"},
            "conversion_rates": TABLE["rates"],
        }
    )
    assert convert(p, 1, "EUR").rate.provider == "exchangerate-api.com"
    assert route.called
