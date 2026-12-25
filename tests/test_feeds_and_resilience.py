"""End-to-end feed tests and failure/stress-test scenarios (429, 5xx, corrupt JSON, offline)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
import requests

from data_feeds import (
    DataFeedManager,
    ResilientHttpClient,
    compute_fed_probabilities,
    parse_binance_ws_message,
)


class _FakeResponse:
    def __init__(self, status_code: int, text: str, headers: Dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


class _MockSession:
    def __init__(self, handler: Any) -> None:
        self.headers: Dict[str, str] = {}
        self._handler = handler
        self.calls: List[str] = []

    def get(self, url: str, timeout: float = 8.0) -> _FakeResponse:
        self.calls.append(url)
        return self._handler(url)


def test_http_429_and_5xx_failover_to_secondary_and_cache(tmp_path: Path) -> None:
    cache_path = tmp_path / "cache.json"

    # 1. Yahoo returns 429 & 503 -> must fail over cleanly to Frankfurter ECB (DELAYED)
    def handler_secondary(url: str) -> _FakeResponse:
        if "finance.yahoo.com" in url:
            return _FakeResponse(429, "Too Many Requests", {"Retry-After": "0.01"})
        if "frankfurter.app" in url:
            return _FakeResponse(
                200,
                json.dumps({"rates": {"EUR": 0.92, "GBP": 0.78, "JPY": 155.0, "CHF": 0.88}}),
            )
        return _FakeResponse(503, "Service Unavailable")

    http = ResilientHttpClient(max_retries=1, backoff_base=0.01, session=_MockSession(handler_secondary))  # type: ignore
    feeds = DataFeedManager(cache_path=cache_path, http_client=http)
    fx_payload = feeds.fetch_currencies()
    assert fx_payload.status == "DELAYED"
    assert fx_payload.source == "Frankfurter ECB"
    assert len(fx_payload.data) == 4

    # 2. Complete offline mode -> must serve stale cache with CACHED badge (never blank)
    def handler_offline(_url: str) -> _FakeResponse:
        raise requests.ConnectionError("Network unreachable")

    feeds.http = ResilientHttpClient(max_retries=0, session=_MockSession(handler_offline))  # type: ignore
    cached_payload = feeds.fetch_currencies()
    assert cached_payload.status == "CACHED"
    assert len(cached_payload.data) == 4

    # 3. Offline with no cache -> RECONNECTING badge, no crash
    fresh_feeds = DataFeedManager(cache_path=tmp_path / "empty_cache.json", http_client=feeds.http)
    empty_payload = fresh_feeds.fetch_currencies()
    assert empty_payload.status == "RECONNECTING"
    assert empty_payload.data == []


def test_invalid_json_and_schema_drift_handled_cleanly(tmp_path: Path) -> None:
    def handler_corrupt(_url: str) -> _FakeResponse:
        return _FakeResponse(200, "{not valid json!!!")

    http = ResilientHttpClient(max_retries=0, session=_MockSession(handler_corrupt))  # type: ignore
    feeds = DataFeedManager(cache_path=tmp_path / "c.json", http_client=http)
    assert feeds.fetch_currencies().status == "RECONNECTING"
    assert feeds.fetch_fed_monitor().status == "RECONNECTING"
    assert feeds.fetch_us_bonds().status == "RECONNECTING"

    # Schema drift (valid JSON, wrong shape)
    def handler_drift(_url: str) -> _FakeResponse:
        return _FakeResponse(200, json.dumps({"unexpected": [1, 2, 3]}))

    feeds.http = ResilientHttpClient(max_retries=0, session=_MockSession(handler_drift))  # type: ignore
    assert feeds.fetch_currencies().status == "RECONNECTING"
    ticks, status = feeds.fetch_binance_rest_tickers(["BTC"])
    assert ticks == []
    assert status == "RECONNECTING"


def test_bonds_fred_failover_and_yield_curve_inversion(tmp_path: Path) -> None:
    # Treasury returns 500 -> fails over to FRED; simulate inverted curve (2Y=4.80, 10Y=4.30 -> -50 bps)
    fred_data = {
        "DGS2": "observation_date,DGS2\n2026-12-23,4.75\n2026-12-24,4.80\n",
        "DGS5": "observation_date,DGS5\n2026-12-23,4.45\n2026-12-24,4.50\n",
        "DGS10": "observation_date,DGS10\n2026-12-23,4.35\n2026-12-24,4.30\n",
        "DGS30": "observation_date,DGS30\n2026-12-23,4.60\n2026-12-24,4.62\n",
    }

    def handler(url: str) -> _FakeResponse:
        if "treasury.gov" in url:
            return _FakeResponse(500, "Internal Server Error")
        for key, body in fred_data.items():
            if f"id={key}" in url:
                return _FakeResponse(200, body)
        return _FakeResponse(404, "Not Found")

    http = ResilientHttpClient(max_retries=0, session=_MockSession(handler))  # type: ignore
    feeds = DataFeedManager(cache_path=tmp_path / "b.json", http_client=http)
    payload = feeds.fetch_us_bonds()
    assert payload.status == "DELAYED"
    assert payload.data.inverted is True
    assert payload.data.spread_2s10s_bps == -50.0


def test_fed_probability_math_and_ws_parser() -> None:
    cut, hold, hike = compute_fed_probabilities(4.25, 4.50, 4.25)
    assert cut == 50.0 and hold == 50.0 and hike == 0.0

    # Valid WS payload
    raw = json.dumps({"stream": "btcusdt@ticker", "data": {"s": "BTCUSDT", "c": "95000.5", "P": "2.35", "q": "123456"}})
    tick = parse_binance_ws_message(raw)
    assert tick is not None and tick.coin == "BTC" and tick.price == 95000.5

    # Corrupt WS payloads
    assert parse_binance_ws_message("{bad") is None
    assert parse_binance_ws_message(json.dumps({"data": {"s": "BTCUSDT", "c": "NaN"}})) is None
    assert parse_binance_ws_message(json.dumps({"data": {"s": "BTCUSDT", "c": "-10"}})) is None


def test_live_end_to_end_public_feeds_and_binance_ws(tmp_path: Path) -> None:
    """Real E2E check against live public endpoints + Binance WebSocket."""
    feeds = DataFeedManager(cache_path=tmp_path / "live_cache.json")

    fx = feeds.fetch_currencies()
    assert fx.status in ("LIVE", "DELAYED")
    assert len(fx.data) >= 3

    fed = feeds.fetch_fed_monitor()
    assert fed.status in ("LIVE", "DELAYED")
    assert fed.data is not None and fed.data.upper_bound >= fed.data.lower_bound

    bonds = feeds.fetch_us_bonds()
    assert bonds.status in ("LIVE", "DELAYED")
    assert bonds.data is not None and len(bonds.data.quotes) == 4

    rest_ticks, rest_status = feeds.fetch_binance_rest_tickers(["BTC", "ETH"])
    assert rest_status == "DELAYED"
    assert len(rest_ticks) == 2

    funding = feeds.fetch_binance_funding_rates(["BTC", "ETH"])
    assert "BTC" in funding

    # Live Binance WebSocket tick check
    async def _get_one_ws_tick() -> Any:
        import websockets

        url = "wss://data-stream.binance.vision/stream?streams=btcusdt@ticker"
        async with websockets.connect(url, open_timeout=8) as ws:
            raw = await asyncio.wait_for(ws.recv(), timeout=8)
            return parse_binance_ws_message(raw)

    ws_tick = asyncio.run(_get_one_ws_tick())
    assert ws_tick is not None and ws_tick.coin == "BTC" and ws_tick.price > 0
