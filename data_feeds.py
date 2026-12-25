"""Resilient financial data feeds with multi-provider failover, caching, and Binance WS."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import math
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger("telemetry.feeds")

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# Official FOMC decision timestamps (UTC, 19:00 UTC in winter / 18:00 UTC in DST)
FOMC_DATES_UTC: List[str] = [
    "2026-01-28T19:00:00+00:00",
    "2026-03-18T18:00:00+00:00",
    "2026-04-29T18:00:00+00:00",
    "2026-06-17T18:00:00+00:00",
    "2026-07-29T18:00:00+00:00",
    "2026-09-16T18:00:00+00:00",
    "2026-10-28T18:00:00+00:00",
    "2026-12-09T19:00:00+00:00",
    "2027-01-27T19:00:00+00:00",
    "2027-03-17T18:00:00+00:00",
    "2027-04-28T18:00:00+00:00",
    "2027-06-09T18:00:00+00:00",
    "2027-07-28T18:00:00+00:00",
    "2027-09-15T18:00:00+00:00",
    "2027-10-27T18:00:00+00:00",
    "2027-12-08T19:00:00+00:00",
]

# Key US macro release calendar (UTC) for optional Macro Event Banner
MACRO_EVENTS_UTC: List[Tuple[str, str]] = [
    ("US NFP (Jobs)", "2027-01-08T13:30:00+00:00"),
    ("US CPI Inflation", "2027-01-13T13:30:00+00:00"),
    ("FOMC Rate Decision", "2027-01-27T19:00:00+00:00"),
    ("US NFP (Jobs)", "2027-02-05T13:30:00+00:00"),
    ("US CPI Inflation", "2027-02-10T13:30:00+00:00"),
    ("US NFP (Jobs)", "2027-03-05T13:30:00+00:00"),
    ("US CPI Inflation", "2027-03-10T12:30:00+00:00"),
    ("FOMC Rate Decision", "2027-03-17T18:00:00+00:00"),
]


def _safe_float(val: Any) -> Optional[float]:
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


@dataclass
class CurrencyQuote:
    symbol: str
    label: str
    price: float
    change_pct_24h: float
    sparkline: List[float] = field(default_factory=list)
    decimals: int = 4


@dataclass
class PanelPayload:
    panel: str
    status: str  # LIVE | DELAYED | CACHED | RECONNECTING
    source: str
    updated_at: float
    data: Any
    error: Optional[str] = None


@dataclass
class FedRateSnapshot:
    lower_bound: float
    upper_bound: float
    implied_rate: Optional[float]
    cut_prob: float
    hold_prob: float
    hike_prob: float
    next_fomc_iso: str
    source_note: str


@dataclass
class BondQuote:
    tenor: str  # 2Y, 5Y, 10Y, 30Y
    yield_pct: float
    change_bps: float


@dataclass
class BondsSnapshot:
    quotes: List[BondQuote]
    spread_2s10s_bps: float
    inverted: bool
    as_of: str


@dataclass
class CryptoTick:
    coin: str
    symbol: str
    price: float
    change_pct_24h: float
    quote_volume: float
    ts: float
    funding_rate_pct: Optional[float] = None


def get_next_fomc_datetime(now_utc: Optional[datetime] = None) -> datetime:
    now = now_utc or datetime.now(timezone.utc)
    for iso in FOMC_DATES_UTC:
        dt = datetime.fromisoformat(iso)
        if dt > now:
            return dt
    return datetime.fromisoformat(FOMC_DATES_UTC[-1])


def get_next_macro_event(now_utc: Optional[datetime] = None) -> Tuple[str, datetime]:
    now = now_utc or datetime.now(timezone.utc)
    for name, iso in MACRO_EVENTS_UTC:
        dt = datetime.fromisoformat(iso)
        if dt > now:
            return name, dt
    return "FOMC Rate Decision", get_next_fomc_datetime(now)


def format_countdown(target_utc: datetime, now_utc: Optional[datetime] = None) -> str:
    now = now_utc or datetime.now(timezone.utc)
    delta = max(0, int((target_utc - now).total_seconds()))
    days, rem = divmod(delta, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours:02d}h {mins:02d}m {secs:02d}s"
    return f"{hours:02d}h {mins:02d}m {secs:02d}s"


def compute_fed_probabilities(
    lower_bound: float, upper_bound: float, implied_rate: Optional[float]
) -> Tuple[float, float, float]:
    """Derive CME-style Cut / Hold / Hike probabilities from Fed Funds Futures implied rate."""
    if implied_rate is None:
        return 0.0, 100.0, 0.0
    mid = (lower_bound + upper_bound) / 2.0
    diff_bps = (implied_rate - mid) * 100.0
    if diff_bps < 0:
        cut = min(100.0, max(0.0, (-diff_bps / 25.0) * 100.0))
        hold = max(0.0, 100.0 - cut)
        hike = 0.0
    elif diff_bps > 0:
        hike = min(100.0, max(0.0, (diff_bps / 25.0) * 100.0))
        hold = max(0.0, 100.0 - hike)
        cut = 0.0
    else:
        cut, hold, hike = 0.0, 100.0, 0.0
    return round(cut, 1), round(hold, 1), round(hike, 1)


class DiskCache:
    """Thread-safe JSON cache for stale failover when providers are offline."""

    def __init__(self, cache_path: Path) -> None:
        self.path = cache_path
        self._lock = threading.RLock()
        self._store: Dict[str, Dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._store = raw
        except Exception as exc:
            logger.warning("Ignoring corrupt cache file %s: %s", self.path, exc)
            self._store = {}

    def set(self, key: str, value: Any, source: str) -> None:
        with self._lock:
            self._store[key] = {
                "ts": time.time(),
                "source": source,
                "data": value,
            }
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._store, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.path)
            except Exception as exc:
                logger.debug("Cache write failed: %s", exc)

    def get(self, key: str) -> Optional[Tuple[Any, float, str]]:
        with self._lock:
            entry = self._store.get(key)
            if not isinstance(entry, dict) or "data" not in entry:
                return None
            return entry["data"], float(entry.get("ts", 0.0)), str(entry.get("source", "cache"))


class ResilientHttpClient:
    """HTTP GET wrapper handling 429, 5xx, timeouts, invalid JSON, and backoff."""

    def __init__(
        self,
        timeout_sec: float = 8.0,
        max_retries: int = 2,
        backoff_base: float = 0.4,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def get_text(self, url: str) -> str:
        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(url, timeout=self.timeout_sec)
                if resp.status_code == 429:
                    retry_after = _safe_float(resp.headers.get("Retry-After"))
                    delay = min(3.0, retry_after if retry_after is not None else self.backoff_base * (2 ** attempt))
                    last_err = RuntimeError(f"HTTP 429 rate-limited on {url}")
                    if attempt < self.max_retries:
                        time.sleep(delay)
                        continue
                    raise last_err
                if resp.status_code >= 500:
                    last_err = RuntimeError(f"HTTP {resp.status_code} server error on {url}")
                    if attempt < self.max_retries:
                        time.sleep(self.backoff_base * (2 ** attempt))
                        continue
                    raise last_err
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code} on {url}")
                return resp.text
            except requests.RequestException as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(self.backoff_base * (2 ** attempt))
                    continue
                raise
        raise last_err or RuntimeError(f"Failed to fetch {url}")

    def get_json(self, url: str) -> Any:
        text = self.get_text(url)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON from {url}: {exc}") from exc


def _parse_yahoo_chart(payload: Any) -> Tuple[float, float, List[float]]:
    """Extract (price, change_pct, sparkline) from Yahoo Finance chart JSON."""
    if not isinstance(payload, dict):
        raise ValueError("Yahoo payload not a dict")
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise ValueError("Missing chart key")
    results = chart.get("result")
    if not isinstance(results, list) or not results:
        raise ValueError("Empty Yahoo chart result")
    res = results[0]
    meta = res.get("meta", {})
    if not isinstance(meta, dict):
        raise ValueError("Invalid Yahoo meta")

    closes: List[float] = []
    indicators = res.get("indicators", {})
    quote_list = indicators.get("quote", []) if isinstance(indicators, dict) else []
    if isinstance(quote_list, list) and quote_list and isinstance(quote_list[0], dict):
        for v in quote_list[0].get("close", []):
            fv = _safe_float(v)
            if fv is not None and fv > 0:
                closes.append(fv)

    price = _safe_float(meta.get("regularMarketPrice"))
    if price is None and closes:
        price = closes[-1]
    if price is None or price <= 0:
        raise ValueError("No valid price in Yahoo response")

    prev = _safe_float(meta.get("chartPreviousClose")) or _safe_float(meta.get("previousClose"))
    if prev is None and len(closes) >= 2:
        prev = closes[0]
    change_pct = ((price - prev) / prev) * 100.0 if (prev and prev > 0) else 0.0
    spark = closes[-24:] if len(closes) >= 2 else [prev or price, price]
    return price, round(change_pct, 2), spark


def _parse_fred_csv_last_two(csv_text: str) -> Tuple[float, float, str]:
    """Return (latest_val, prev_val, latest_date) from a FRED CSV series."""
    rows: List[Tuple[str, float]] = []
    reader = csv.reader(io.StringIO(csv_text))
    next(reader, None)  # header
    for row in reader:
        if len(row) < 2:
            continue
        val = _safe_float(row[1])
        if val is not None:
            rows.append((row[0].strip(), val))
    if not rows:
        raise ValueError("No valid numeric rows in FRED CSV")
    latest_date, latest_val = rows[-1]
    prev_val = rows[-2][1] if len(rows) >= 2 else latest_val
    return latest_val, prev_val, latest_date


class DataFeedManager:
    """Coordinates all 4 panels' REST/cache providers with multi-provider failover."""

    def __init__(
        self,
        cache_path: Path,
        http_client: Optional[ResilientHttpClient] = None,
        show_gold: bool = True,
    ) -> None:
        self.cache = DiskCache(cache_path)
        self.http = http_client or ResilientHttpClient()
        self.show_gold = show_gold

    # ---- Zone 1: Global Currencies Index ----
    def fetch_currencies(self) -> PanelPayload:
        specs = [
            ("DX-Y.NYB", "DXY", 2),
            ("EURUSD=X", "EUR/USD", 4),
            ("GBPUSD=X", "GBP/USD", 4),
            ("USDJPY=X", "USD/JPY", 2),
            ("USDCHF=X", "USD/CHF", 4),
        ]
        if self.show_gold:
            specs.append(("GC=F", "XAU/USD", 2))

        quotes: List[CurrencyQuote] = []
        errors: List[str] = []
        for yahoo_sym, label, dec in specs:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?range=5d&interval=1h"
            try:
                data = self.http.get_json(url)
                price, chg, spark = _parse_yahoo_chart(data)
                quotes.append(CurrencyQuote(yahoo_sym, label, price, chg, spark, dec))
            except Exception as exc:
                errors.append(f"{label}:{exc}")

        if len(quotes) >= 3:
            self.cache.set("currencies", [asdict(q) for q in quotes], "Yahoo Finance")
            return PanelPayload("currencies", "LIVE", "Yahoo Finance", time.time(), quotes)

        # Secondary failover: Frankfurter FX rates
        try:
            fx = self.http.get_json("https://api.frankfurter.app/latest?from=USD&to=EUR,GBP,JPY,CHF")
            rates = fx.get("rates", {}) if isinstance(fx, dict) else {}
            if not isinstance(rates, dict) or not rates:
                raise ValueError("Frankfurter missing rates")
            fb_quotes: List[CurrencyQuote] = []
            eur = _safe_float(rates.get("EUR"))
            gbp = _safe_float(rates.get("GBP"))
            jpy = _safe_float(rates.get("JPY"))
            chf = _safe_float(rates.get("CHF"))
            if eur and eur > 0:
                fb_quotes.append(CurrencyQuote("EURUSD", "EUR/USD", round(1.0 / eur, 4), 0.0, [1.0 / eur, 1.0 / eur], 4))
            if gbp and gbp > 0:
                fb_quotes.append(CurrencyQuote("GBPUSD", "GBP/USD", round(1.0 / gbp, 4), 0.0, [1.0 / gbp, 1.0 / gbp], 4))
            if jpy and jpy > 0:
                fb_quotes.append(CurrencyQuote("USDJPY", "USD/JPY", round(jpy, 2), 0.0, [jpy, jpy], 2))
            if chf and chf > 0:
                fb_quotes.append(CurrencyQuote("USDCHF", "USD/CHF", round(chf, 4), 0.0, [chf, chf], 4))
            if fb_quotes:
                self.cache.set("currencies", [asdict(q) for q in fb_quotes], "Frankfurter ECB")
                return PanelPayload("currencies", "DELAYED", "Frankfurter ECB", time.time(), fb_quotes)
        except Exception as exc:
            errors.append(f"Frankfurter:{exc}")

        # Tertiary failover: DiskCache
        cached = self.cache.get("currencies")
        if cached:
            raw_list, ts, src = cached
            restored = [CurrencyQuote(**item) for item in raw_list if isinstance(item, dict)]
            return PanelPayload("currencies", "CACHED", src, ts, restored, error="; ".join(errors[:2]))

        return PanelPayload("currencies", "RECONNECTING", "Offline", time.time(), [], error="; ".join(errors[:2]))

    # ---- Zone 2: Fed Rate Monitor ----
    def fetch_fed_monitor(self) -> PanelPayload:
        errors: List[str] = []
        lower: Optional[float] = None
        upper: Optional[float] = None
        implied: Optional[float] = None

        try:
            u_text = self.http.get_text("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARU")
            upper, _, _ = _parse_fred_csv_last_two(u_text)
        except Exception as exc:
            errors.append(f"FRED_U:{exc}")

        try:
            l_text = self.http.get_text("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFEDTARL")
            lower, _, _ = _parse_fred_csv_last_two(l_text)
        except Exception as exc:
            errors.append(f"FRED_L:{exc}")

        if upper is not None and lower is None:
            lower = max(0.0, upper - 0.25)
        elif lower is not None and upper is None:
            upper = lower + 0.25

        try:
            zq_json = self.http.get_json("https://query1.finance.yahoo.com/v8/finance/chart/ZQ=F?range=5d&interval=1d")
            zq_price, _, _ = _parse_yahoo_chart(zq_json)
            if 80.0 <= zq_price <= 100.5:
                implied = round(100.0 - zq_price, 3)
        except Exception as exc:
            errors.append(f"ZQ=F:{exc}")

        if lower is not None and upper is not None:
            cut, hold, hike = compute_fed_probabilities(lower, upper, implied)
            next_fomc = get_next_fomc_datetime().isoformat()
            status = "LIVE" if implied is not None else "DELAYED"
            note = "FRED + ZQ=F Futures" if implied is not None else "FRED Target (Futures N/A)"
            snap = FedRateSnapshot(lower, upper, implied, cut, hold, hike, next_fomc, note)
            self.cache.set("fed", asdict(snap), note)
            return PanelPayload("fed", status, note, time.time(), snap)

        cached = self.cache.get("fed")
        if cached:
            raw, ts, src = cached
            snap = FedRateSnapshot(**raw)
            snap.next_fomc_iso = get_next_fomc_datetime().isoformat()
            return PanelPayload("fed", "CACHED", src, ts, snap, error="; ".join(errors[:2]))

        return PanelPayload("fed", "RECONNECTING", "Offline", time.time(), None, error="; ".join(errors[:2]))

    # ---- Zone 3: USA Government Bonds ----
    def fetch_us_bonds(self) -> PanelPayload:
        errors: List[str] = []

        # Primary: Official US Treasury Daily Yield Curve CSV
        year = datetime.now(timezone.utc).year
        treasury_url = (
            f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
            f"&field_tdr_date_value={year}&page&_format=csv"
        )
        try:
            csv_text = self.http.get_text(treasury_url)
            reader = csv.DictReader(io.StringIO(csv_text))
            rows = [r for r in reader if r.get("10 Yr") and _safe_float(r.get("10 Yr")) is not None]
            if rows:
                # Treasury CSV is newest-first
                latest = rows[0]
                prev = rows[1] if len(rows) >= 2 else latest
                tenors = [("2Y", "2 Yr"), ("5Y", "5 Yr"), ("10Y", "10 Yr"), ("30Y", "30 Yr")]
                quotes: List[BondQuote] = []
                vals: Dict[str, float] = {}
                for short, col in tenors:
                    cur_v = _safe_float(latest.get(col))
                    prv_v = _safe_float(prev.get(col))
                    if cur_v is not None:
                        bps = round((cur_v - (prv_v if prv_v is not None else cur_v)) * 100.0, 1)
                        quotes.append(BondQuote(short, round(cur_v, 3), bps))
                        vals[short] = cur_v
                if "2Y" in vals and "10Y" in vals:
                    spread = round((vals["10Y"] - vals["2Y"]) * 100.0, 1)
                    snap = BondsSnapshot(quotes, spread, spread < 0, str(latest.get("Date", "")))
                    self.cache.set("bonds", asdict(snap), "US Treasury")
                    return PanelPayload("bonds", "LIVE", "US Treasury", time.time(), snap)
        except Exception as exc:
            errors.append(f"Treasury:{exc}")

        # Secondary failover: FRED DGS2, DGS5, DGS10, DGS30
        try:
            fred_map = [("2Y", "DGS2"), ("5Y", "DGS5"), ("10Y", "DGS10"), ("30Y", "DGS30")]
            quotes = []
            vals = {}
            as_of = ""
            for short, series in fred_map:
                txt = self.http.get_text(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}")
                cur_v, prv_v, dt_s = _parse_fred_csv_last_two(txt)
                bps = round((cur_v - prv_v) * 100.0, 1)
                quotes.append(BondQuote(short, round(cur_v, 3), bps))
                vals[short] = cur_v
                as_of = dt_s
            if "2Y" in vals and "10Y" in vals:
                spread = round((vals["10Y"] - vals["2Y"]) * 100.0, 1)
                snap = BondsSnapshot(quotes, spread, spread < 0, as_of)
                self.cache.set("bonds", asdict(snap), "FRED Treasury")
                return PanelPayload("bonds", "DELAYED", "FRED Treasury", time.time(), snap)
        except Exception as exc:
            errors.append(f"FRED:{exc}")

        cached = self.cache.get("bonds")
        if cached:
            raw, ts, src = cached
            q_objs = [BondQuote(**q) for q in raw.get("quotes", []) if isinstance(q, dict)]
            snap = BondsSnapshot(
                quotes=q_objs,
                spread_2s10s_bps=float(raw.get("spread_2s10s_bps", 0.0)),
                inverted=bool(raw.get("inverted", False)),
                as_of=str(raw.get("as_of", "")),
            )
            return PanelPayload("bonds", "CACHED", src, ts, snap, error="; ".join(errors[:2]))

        return PanelPayload("bonds", "RECONNECTING", "Offline", time.time(), None, error="; ".join(errors[:2]))

    # ---- Zone 4: Binance REST Fallback & Futures Funding ----
    def fetch_binance_rest_tickers(self, coins: List[str]) -> Tuple[List[CryptoTick], str]:
        """REST fallback for selected coins via Binance public API."""
        ticks: List[CryptoTick] = []
        symbols = [f"{c.upper()}USDT" for c in coins]
        if not symbols:
            return ticks, "LIVE"
        try:
            sym_param = json.dumps(symbols, separators=(",", ":"))
            data = None
            for host in ("https://data-api.binance.vision", "https://api.binance.com"):
                try:
                    url = f"{host}/api/v3/ticker/24hr?symbols={requests.utils.quote(sym_param)}"
                    data = self.http.get_json(url)
                    if isinstance(data, list):
                        break
                except Exception:
                    continue
            if not isinstance(data, list):
                raise ValueError("Binance REST payload not a list")
            now = time.time()
            for item in data:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol", "")).upper()
                price = _safe_float(item.get("lastPrice"))
                chg = _safe_float(item.get("priceChangePercent"))
                qvol = _safe_float(item.get("quoteVolume")) or 0.0
                if sym.endswith("USDT") and price and price > 0:
                    coin = sym[:-4]
                    ticks.append(CryptoTick(coin, sym, price, round(chg or 0.0, 2), qvol, now))
            if ticks:
                self.cache.set("crypto", [asdict(t) for t in ticks], "Binance REST")
                return ticks, "DELAYED"
        except Exception as exc:
            logger.debug("Binance REST failed: %s", exc)

        cached = self.cache.get("crypto")
        if cached:
            raw_list, _, _ = cached
            wanted = {c.upper() for c in coins}
            restored = [
                CryptoTick(**item)
                for item in raw_list
                if isinstance(item, dict) and str(item.get("coin", "")).upper() in wanted
            ]
            if restored:
                return restored, "CACHED"
        return [], "RECONNECTING"

    def fetch_binance_funding_rates(self, coins: List[str]) -> Dict[str, float]:
        """Fetch live Binance USD-M Futures funding rates (%) for selected coins."""
        rates: Dict[str, float] = {}
        try:
            data = self.http.get_json("https://fapi.binance.com/fapi/v1/premiumIndex")
            if not isinstance(data, list):
                return rates
            wanted = {f"{c.upper()}USDT": c.upper() for c in coins}
            for item in data:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol", "")).upper()
                if sym in wanted:
                    fr = _safe_float(item.get("lastFundingRate"))
                    if fr is not None:
                        rates[wanted[sym]] = round(fr * 100.0, 4)
        except Exception as exc:
            logger.debug("Funding rate fetch skipped: %s", exc)
        return rates


def parse_binance_ws_message(raw_text: str) -> Optional[CryptoTick]:
    """Parse a Binance combined-stream @ticker JSON message safely."""
    try:
        msg = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(msg, dict):
        return None
    data = msg.get("data", msg)
    if not isinstance(data, dict):
        return None
    sym = str(data.get("s", "")).upper()
    if not sym.endswith("USDT"):
        return None
    price = _safe_float(data.get("c"))
    chg = _safe_float(data.get("P"))
    qvol = _safe_float(data.get("q")) or 0.0
    if price is None or price <= 0:
        return None
    return CryptoTick(
        coin=sym[:-4],
        symbol=sym,
        price=price,
        change_pct_24h=round(chg if chg is not None else 0.0, 2),
        quote_volume=qvol,
        ts=time.time(),
    )


class CryptoStreamWorker:
    """Background asyncio thread streaming Binance WebSocket ticks with REST fallback."""

    def __init__(
        self,
        feed_manager: DataFeedManager,
        coins: List[str],
        on_tick: Callable[[CryptoTick], None],
        on_status: Callable[[str, str], None],
        reconnect_base_sec: float = 1.5,
        reconnect_max_sec: float = 30.0,
        rest_poll_sec: float = 5.0,
    ) -> None:
        self.feeds = feed_manager
        self._coins = [c.upper() for c in coins] or ["BTC"]
        self.on_tick = on_tick
        self.on_status = on_status
        self.reconnect_base_sec = reconnect_base_sec
        self.reconnect_max_sec = reconnect_max_sec
        self.rest_poll_sec = rest_poll_sec
        self._stop_event = threading.Event()
        self._resub_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def set_coins(self, coins: List[str]) -> None:
        cleaned = [c.upper() for c in coins if c.strip()] or ["BTC"]
        if cleaned != self._coins:
            self._coins = cleaned
            self._resub_event.set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="CryptoWS", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._resub_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)

    def _run_loop(self) -> None:
        asyncio.run(self._async_stream())

    async def _async_stream(self) -> None:
        import websockets

        backoff = self.reconnect_base_sec
        host_idx = 0
        while not self._stop_event.is_set():
            self._resub_event.clear()
            coins = list(self._coins)
            streams = "/".join(f"{c.lower()}usdt@ticker" for c in coins)
            ws_hosts = [
                f"wss://data-stream.binance.vision/stream?streams={streams}",
                f"wss://stream.binance.com:9443/stream?streams={streams}",
            ]
            url = ws_hosts[host_idx % len(ws_hosts)]
            host_idx += 1
            try:
                self.on_status("RECONNECTING", "Binance WS")
                async with websockets.connect(url, open_timeout=8, ping_interval=20, ping_timeout=15) as ws:
                    backoff = self.reconnect_base_sec
                    self.on_status("LIVE", "Binance WS")
                    while not self._stop_event.is_set() and not self._resub_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.5)
                        except asyncio.TimeoutError:
                            continue
                        tick = parse_binance_ws_message(raw)
                        if tick:
                            self.on_tick(tick)
            except Exception as exc:
                logger.warning("Binance WS error (%s); falling back to REST.", exc)
                if self._stop_event.is_set():
                    break
                # REST fallback snapshot while WS backs off
                ticks, status = await asyncio.to_thread(self.feeds.fetch_binance_rest_tickers, coins)
                self.on_status(status, "Binance REST" if status == "DELAYED" else "Cache/Offline")
                for t in ticks:
                    self.on_tick(t)
                # Wait backoff with interruptible slices
                waited = 0.0
                sleep_target = min(backoff, self.reconnect_max_sec)
                while waited < sleep_target and not self._stop_event.is_set() and not self._resub_event.is_set():
                    await asyncio.sleep(0.25)
                    waited += 0.25
                backoff = min(backoff * 2.0, self.reconnect_max_sec)
