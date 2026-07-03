"""
client.py - the API layer.

A small, dependency-light client for Binance TESTNETS. Talks to the REST API
directly (requests + HMAC-SHA256 signing) instead of wrapping a heavy SDK, so
the auth flow and error handling are explicit.

Two testnets are supported through the same code path:
  - futures (default): USDT-M futures testnet, https://testnet.binancefuture.com
  - spot:              spot testnet,           https://testnet.binance.vision
    (the spot testnet signs in with GitHub and needs no Binance account or KYC,
    which matters for candidates in regions where account creation is KYC-gated)

The signing, validation, and error handling are identical for both; only the
base URL, the endpoint prefix, and the stop-limit type name differ.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from decimal import Decimal, ROUND_DOWN
from urllib.parse import urlencode

import requests

log = logging.getLogger("bot.client")

FUTURES_TESTNET_BASE = "https://testnet.binancefuture.com"
SPOT_TESTNET_BASE = "https://testnet.binance.vision"

# per-mode endpoint prefix and stop-limit order type name
_MODES = {
    "futures": {"base": FUTURES_TESTNET_BASE, "prefix": "/fapi/v1", "stop_type": "STOP"},
    "spot": {"base": SPOT_TESTNET_BASE, "prefix": "/api/v3", "stop_type": "STOP_LOSS_LIMIT"},
}


class BinanceAPIError(Exception):
    """Raised when the API answers with an error payload (code + msg)."""

    def __init__(self, status: int, code: int | None, msg: str):
        self.status, self.code, self.msg = status, code, msg
        super().__init__(f"HTTP {status} | code={code} | {msg}")


class BinanceFuturesClient:
    def __init__(self, api_key: str, api_secret: str, mode: str = "futures",
                 recv_window: int = 5000, timeout: int = 10):
        if not api_key or not api_secret:
            raise ValueError("API key and secret are required (set them in .env).")
        if mode not in _MODES:
            raise ValueError(f"mode must be one of {list(_MODES)}, got '{mode}'")
        self.mode = mode
        self.base_url = _MODES[mode]["base"]
        self.prefix = _MODES[mode]["prefix"]
        self.stop_type = _MODES[mode]["stop_type"]
        self.api_key = api_key
        self.api_secret = api_secret.encode("utf-8")
        self.recv_window = recv_window
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"X-MBX-APIKEY": api_key})
        self._exchange_info_cache: dict | None = None

    # ------------------------------------------------------------------ #
    # plumbing
    # ------------------------------------------------------------------ #

    def _sign(self, params: dict) -> str:
        query = urlencode(params)
        signature = hmac.new(self.api_secret, query.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{query}&signature={signature}"

    def _request(self, method: str, path: str, params: dict | None = None, signed: bool = False):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        url = f"{self.base_url}{path}"

        if signed:
            params["timestamp"] = int(time.time() * 1000)
            params["recvWindow"] = self.recv_window
            payload = self._sign(params)
            log.info("%s %s | params=%s", method, path, {k: v for k, v in params.items()})
            resp = self.session.request(method, f"{url}?{payload}", timeout=self.timeout)
        else:
            log.info("%s %s | params=%s", method, path, params)
            resp = self.session.request(method, url, params=params, timeout=self.timeout)

        try:
            data = resp.json()
        except ValueError:
            log.error("Non-JSON response | HTTP %s | %s", resp.status_code, resp.text[:300])
            raise BinanceAPIError(resp.status_code, None, resp.text[:300])

        if resp.status_code >= 400 or (isinstance(data, dict) and data.get("code", 0) < 0):
            code = data.get("code") if isinstance(data, dict) else None
            msg = data.get("msg", str(data)) if isinstance(data, dict) else str(data)
            log.error("API error | HTTP %s | code=%s | %s", resp.status_code, code, msg)
            raise BinanceAPIError(resp.status_code, code, msg)

        # Cap logged bodies: exchangeInfo alone is ~3 MB per call and would make
        # the log unreadable. Order responses are small and always fit intact.
        body = str(data)
        if len(body) > 2000:
            body = f"{body[:2000]}... [truncated, {len(body)} chars total]"
        log.info("Response %s %s | %s", method, path, body)
        return data

    # ------------------------------------------------------------------ #
    # public endpoints
    # ------------------------------------------------------------------ #

    def ping(self) -> bool:
        """Connectivity check against the testnet."""
        self._request("GET", f"{self.prefix}/ping")
        return True

    def exchange_info(self) -> dict:
        if self._exchange_info_cache is None:
            self._exchange_info_cache = self._request("GET", f"{self.prefix}/exchangeInfo")
        return self._exchange_info_cache

    def symbol_info(self, symbol: str) -> dict:
        """Return exchange metadata for a symbol, or raise if it doesn't exist."""
        for s in self.exchange_info()["symbols"]:
            if s["symbol"] == symbol.upper():
                return s
        raise ValueError(f"Symbol '{symbol}' not found on the Binance {self.mode} testnet.")

    def symbol_filters(self, symbol: str) -> dict:
        """{filterType: filter} for a symbol (LOT_SIZE, PRICE_FILTER, ...)."""
        return {f["filterType"]: f for f in self.symbol_info(symbol)["filters"]}

    # ------------------------------------------------------------------ #
    # trading
    # ------------------------------------------------------------------ #

    @staticmethod
    def _to_fixed(d: Decimal) -> str:
        """Decimal -> plain fixed-point string. Never scientific notation:
        str(Decimal('68000.00').normalize()) is '6.8E+4', which the API rejects."""
        s = format(d, "f")
        return s.rstrip("0").rstrip(".") if "." in s else s

    def quantize(self, symbol: str, quantity: Decimal | None = None,
                 price: Decimal | None = None) -> tuple[str | None, str | None]:
        """Round quantity/price DOWN to the symbol's stepSize/tickSize so the
        exchange never rejects on precision. Returns plain decimal strings."""
        filters = self.symbol_filters(symbol)
        q = p = None
        if quantity is not None:
            step = Decimal(filters["LOT_SIZE"]["stepSize"])
            q = self._to_fixed(quantity.quantize(step, rounding=ROUND_DOWN))
        if price is not None:
            tick = Decimal(filters["PRICE_FILTER"]["tickSize"])
            p = self._to_fixed(price.quantize(tick, rounding=ROUND_DOWN))
        return q, p

    def place_order(self, symbol: str, side: str, order_type: str, quantity: Decimal,
                    price: Decimal | None = None, stop_price: Decimal | None = None,
                    time_in_force: str = "GTC") -> dict:
        """Place an order. Supports MARKET, LIMIT and STOP (stop-limit, bonus).

        The CLI always says STOP; the client maps it to the venue's name for a
        stop-limit order (futures: STOP, spot: STOP_LOSS_LIMIT)."""
        symbol = symbol.upper()
        order_type = order_type.upper()
        qty_s, price_s = self.quantize(symbol, quantity, price)
        _, stop_s = self.quantize(symbol, None, stop_price) if stop_price is not None else (None, None)

        venue_type = self.stop_type if order_type == "STOP" else order_type
        params: dict = {
            "symbol": symbol,
            "side": side.upper(),
            "type": venue_type,
            "quantity": qty_s,
        }
        if order_type in ("LIMIT", "STOP"):
            params["price"] = price_s
            params["timeInForce"] = time_in_force
        if order_type == "STOP":
            params["stopPrice"] = stop_s

        order = self._request("POST", f"{self.prefix}/order", params, signed=True)

        # Spot fills come back as a list; derive avgPrice so the CLI output is
        # uniform across both venues (futures returns avgPrice directly).
        if isinstance(order, dict) and order.get("fills") and "avgPrice" not in order:
            fills = order["fills"]
            total_qty = sum(Decimal(f["qty"]) for f in fills)
            if total_qty > 0:
                notional = sum(Decimal(f["qty"]) * Decimal(f["price"]) for f in fills)
                order["avgPrice"] = str((notional / total_qty).quantize(Decimal("0.01")))
        return order

    def get_order(self, symbol: str, order_id: int) -> dict:
        return self._request("GET", f"{self.prefix}/order",
                             {"symbol": symbol.upper(), "orderId": order_id}, signed=True)
