"""`convert_currency` (spec 05 §3): USD catalog prices into other currencies (ExchangeRate-API)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from product_intel.config import Settings, get_settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.models import CurrencyCode, Money
from product_intel.tools.base import build_tool

log = logging.getLogger("product_intel.tools.currency_converter")

OPEN_URL = "https://open.er-api.com/v6/latest/{base}"
KEYED_URL = "https://v6.exchangerate-api.com/v6/{key}/latest/{base}"
ZERO_DECIMAL_CURRENCIES = frozenset({"COP", "JPY", "CLP", "KRW"})


class ConversionRate(BaseModel):
    base: str
    target: str
    rate: float
    as_of: datetime
    provider: str


class ConvertInput(BaseModel):
    amount: float = Field(ge=0, description="Amount of money to convert.")
    from_currency: CurrencyCode = Field(
        "USD", description="ISO 4217 source currency. Catalog prices are in USD."
    )
    to_currency: CurrencyCode = Field(description="ISO 4217 target currency, e.g. COP or EUR.")


class ConversionResult(BaseModel):
    original: Money
    converted: Money
    rate: ConversionRate


class RateProvider(Protocol):
    def get_rate(self, base: str, target: str) -> ConversionRate: ...


def round_for(currency: str, amount: float) -> float:
    """Half-up rounding to the currency's usual decimals (round() would round 0.5 to even)."""
    step = Decimal("1") if currency in ZERO_DECIMAL_CURRENCIES else Decimal("0.01")
    return float(Decimal(str(amount)).quantize(step, rounding=ROUND_HALF_UP))


class ExchangeRateApiProvider:
    """open.er-api.com, or the v6 API with EXCHANGE_RATE_API_KEY. Rate tables cached by base."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def provider_name(self) -> str:
        return "exchangerate-api.com" if self.settings.exchange_rate_api_key else "open.er-api.com"

    def _url(self, base: str) -> str:
        key = self.settings.exchange_rate_api_key
        if key:
            return KEYED_URL.format(key=key.get_secret_value(), base=base)
        return OPEN_URL.format(base=base)

    def _fetch(self, base: str) -> dict[str, Any]:
        last_error: Exception | None = None
        for _attempt in range(2):  # one retry on timeout or 5xx
            try:
                response = httpx.get(self._url(base), timeout=self.settings.http_timeout_s)
            except httpx.TimeoutException as exc:
                last_error = exc
                continue
            except httpx.HTTPError as exc:
                raise self._api_error(f"{type(exc).__name__}") from exc
            if response.status_code >= 500:
                last_error = httpx.HTTPStatusError(
                    str(response.status_code), request=response.request, response=response
                )
                continue
            try:
                payload = response.json()
            except ValueError as exc:
                raise self._api_error(f"HTTP {response.status_code}, not JSON") from exc
            if payload.get("result") != "success":
                kind = payload.get("error-type", f"HTTP {response.status_code}")
                if kind == "unsupported-code":
                    raise ToolError(ErrorCode.INVALID_INPUT, f"Unsupported currency {base}.")
                raise self._api_error(kind)
            return payload
        raise self._api_error(f"{type(last_error).__name__} after a retry")

    def _api_error(self, detail: str) -> ToolError:
        return ToolError(
            ErrorCode.EXTERNAL_API_ERROR,
            f"The exchange-rate service is not available ({detail}).",
            hint="Try again later, or show prices in USD.",
        )

    def _table(self, base: str) -> dict[str, Any]:
        cached = self._cache.get(base)
        if cached and time.monotonic() - cached[0] < self.settings.exchange_rate_ttl_s:
            return cached[1]
        payload = self._fetch(base)
        self._cache[base] = (time.monotonic(), payload)
        return payload

    def get_rate(self, base: str, target: str) -> ConversionRate:
        if base == target:
            return ConversionRate(
                base=base, target=target, rate=1.0, as_of=datetime.now(UTC), provider="identity"
            )
        table = self._table(base)
        rates = table.get("rates") or table.get("conversion_rates") or {}
        if target not in rates:
            raise ToolError(
                ErrorCode.INVALID_INPUT,
                f"Unsupported currency {target}.",
                hint="Use an ISO 4217 code such as EUR, COP, MXN or GBP.",
            )
        as_of = datetime.fromtimestamp(int(table.get("time_last_update_unix", 0)), UTC)
        return ConversionRate(
            base=base,
            target=target,
            rate=float(rates[target]),
            as_of=as_of,
            provider=self.provider_name,
        )


_default_provider: ExchangeRateApiProvider | None = None


def get_rate_provider() -> RateProvider:
    """One provider per process, so its cache is shared by every tool call."""
    global _default_provider
    if _default_provider is None:
        _default_provider = ExchangeRateApiProvider()
    return _default_provider


def convert_currency(
    params: ConvertInput, *, rates: RateProvider | None = None
) -> ConversionResult:
    rate = (rates or get_rate_provider()).get_rate(params.from_currency, params.to_currency)
    converted = round_for(params.to_currency, params.amount * rate.rate)
    return ConversionResult(
        original=Money(amount=params.amount, currency=params.from_currency),
        converted=Money(amount=converted, currency=params.to_currency),
        rate=rate,
    )


convert_currency_tool = build_tool(
    "convert_currency",
    "Converts an amount of money between currencies with today's exchange rate. Catalog prices "
    "are in USD. Use it when the user asks for prices in another currency (e.g. COP, EUR).",
    ConvertInput,
    convert_currency,
)
