"""Bitcoin historical price fetcher (1H / 24H / 7D), cache, and interactive chart widget."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger("telemetry.btc_history")

RANGE_ORDER: Tuple[str, ...] = ("1H", "24H", "7D")

RANGE_WINDOW_SEC: Dict[str, float] = {
    "1H": 3600.0,
    "24H": 86400.0,
    "7D": 7.0 * 86400.0,
}

# Fetch extra candles so the candle whose open_time <= (now - window_sec) is always included
BINANCE_KLINE_PARAMS: Dict[str, Tuple[str, int]] = {
    "1H": ("1m", 62),
    "24H": ("5m", 290),
    "7D": ("1h", 170),
}

COINGECKO_RANGE_PARAMS: Dict[str, Tuple[int, Optional[float]]] = {
    "1H": (1, 3600.0),
    "24H": (1, 86400.0),
    "7D": (7, 7.0 * 86400.0),
}


@dataclass(frozen=True)
class BtcPoint:
    ts_sec: float
    price: float


@dataclass(frozen=True)
class BtcRangeStats:
    range_key: str
    start_price: float
    end_price: float
    change_abs: float
    change_pct: float
    high: float
    low: float
    points: List[BtcPoint]


@dataclass
class BtcHistorySnapshot:
    ranges: Dict[str, BtcRangeStats]
    source: str
    fetched_at: float
    status: str  # "LIVE" | "CACHED" | "OFFLINE"


def parse_binance_klines(
    raw_klines: Any,
    window_sec: Optional[float] = None,
    now_sec: Optional[float] = None,
) -> List[BtcPoint]:
    """Parse Binance /api/v3/klines JSON into BtcPoints spanning the full window.

    Start point uses the OPEN price of the candle covering (ref_now - window_sec)
    so 1H / 24H / 7D windows span the full period rather than falling short by one candle.
    """
    if not isinstance(raw_klines, list):
        return []
    candles: List[Tuple[float, float, float, float]] = []
    for row in raw_klines:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        try:
            open_ms = float(row[0])
            open_price = float(row[1])
            close_price = float(row[4])
            close_ms = float(row[6]) if len(row) >= 7 else open_ms
        except (TypeError, ValueError):
            continue
        if open_ms <= 0 or open_price <= 0 or close_price <= 0:
            continue
        open_ts = open_ms / 1000.0
        close_ts = close_ms / 1000.0 if close_ms >= open_ms else open_ts
        candles.append((open_ts, open_price, close_ts, close_price))
    if not candles:
        return []
    candles.sort(key=lambda c: c[0])

    # Determine reference 'now' timestamp (handle live in-progress candles whose close_ts is in future)
    if now_sec is not None:
        ref_now = float(now_sec)
    else:
        wall_now = time.time()
        last_close = candles[-1][2]
        # Live candles have close_ts near or slightly ahead of wall_now
        ref_now = min(wall_now, last_close) if abs(last_close - wall_now) < 86400.0 else last_close

    start_idx = 0
    if window_sec is not None and window_sec > 0:
        boundary = ref_now - float(window_sec)
        # Pick the latest candle whose open_ts <= boundary (covers the exact boundary instant)
        for idx, c in enumerate(candles):
            if c[0] <= boundary:
                start_idx = idx
            else:
                break

    selected = candles[start_idx:]
    if not selected:
        return []

    # First point is the OPEN price at the start candle's open_ts
    pts: List[BtcPoint] = [BtcPoint(ts_sec=selected[0][0], price=selected[0][1])]
    for idx, (open_ts, _open_p, close_ts, close_p) in enumerate(selected):
        pt_ts = min(ref_now, close_ts) if idx == len(selected) - 1 else close_ts
        if pt_ts < open_ts:
            pt_ts = open_ts
        # Skip redundant point if identical timestamp and price as initial OPEN point
        if idx == 0 and abs(pt_ts - pts[0].ts_sec) < 1e-6 and abs(close_p - pts[0].price) < 1e-9:
            continue
        pts.append(BtcPoint(ts_sec=pt_ts, price=close_p))
    return pts


def parse_binance_boundary_open(
    raw_klines: Any,
    boundary_sec: float,
    max_skew_sec: float = 60.0,
) -> Optional[BtcPoint]:
    """Extract the 1m boundary candle OPEN point if its open time is within max_skew_sec of boundary_sec."""
    if not isinstance(raw_klines, list) or not raw_klines:
        return None
    row = raw_klines[0]
    if not isinstance(row, (list, tuple)) or len(row) < 5:
        return None
    try:
        open_ts = float(row[0]) / 1000.0
        open_price = float(row[1])
    except (TypeError, ValueError):
        return None
    if open_ts <= 0 or open_price <= 0:
        return None
    if abs(open_ts - boundary_sec) > max_skew_sec:
        return None
    return BtcPoint(ts_sec=open_ts, price=open_price)

def parse_coingecko_market_chart(
    raw_data: Any,
    max_age_sec: Optional[float] = None,
) -> List[BtcPoint]:
    """Parse CoinGecko /market_chart JSON payload into sorted BtcPoint list."""
    if not isinstance(raw_data, dict):
        return []
    prices = raw_data.get("prices")
    if not isinstance(prices, list):
        return []
    pts: List[BtcPoint] = []
    for pair in prices:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        try:
            ts_ms = float(pair[0])
            price = float(pair[1])
        except (TypeError, ValueError):
            continue
        if ts_ms <= 0 or price <= 0:
            continue
        pts.append(BtcPoint(ts_sec=ts_ms / 1000.0, price=price))
    pts.sort(key=lambda p: p.ts_sec)
    if max_age_sec is not None and pts:
        cutoff = pts[-1].ts_sec - max_age_sec
        start_idx = min(range(len(pts)), key=lambda i: abs(pts[i].ts_sec - cutoff))
        filtered = pts[start_idx:]
        if len(filtered) >= 2:
            pts = filtered
    return pts


def compute_range_stats(range_key: str, points: List[BtcPoint]) -> Optional[BtcRangeStats]:
    """Compute start/end price, abs & % change, high, low for a series of BtcPoints."""
    if len(points) < 2:
        return None
    start_p = points[0].price
    end_p = points[-1].price
    if start_p <= 0:
        return None
    chg_abs = end_p - start_p
    chg_pct = (chg_abs / start_p) * 100.0
    prices = [p.price for p in points]
    return BtcRangeStats(
        range_key=range_key,
        start_price=start_p,
        end_price=end_p,
        change_abs=round(chg_abs, 2),
        change_pct=round(chg_pct, 2),
        high=max(prices),
        low=min(prices),
        points=list(points),
    )


def format_price_usd(price: float) -> str:
    if price >= 1000:
        return f"${price:,.2f}"
    return f"${price:,.4f}"


def format_price_compact(price: float) -> str:
    if price >= 1000:
        return f"${price / 1000.0:.2f}k"
    return f"${price:.2f}"


def format_tooltip_text(point: BtcPoint, range_key: str = "24H") -> str:
    """Format local timestamp and price for the interactive chart tooltip."""
    dt = datetime.fromtimestamp(point.ts_sec)
    if range_key == "7D":
        ts_str = dt.strftime("%b %d %H:%M")
    else:
        ts_str = dt.strftime("%H:%M")
    return f"{ts_str}  {format_price_usd(point.price)}"


class BtcHistoryFetcher:
    """Fetches BTC 1H/24H/7D history from Binance with Binance.US, CoinGecko & cache fallbacks."""

    def __init__(
        self,
        cache_path: Optional[Path] = None,
        timeout_sec: float = 6.0,
        http_get_json: Optional[Callable[[str, float], Any]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache_path = cache_path
        self.timeout_sec = max(1.0, float(timeout_sec))
        self._clock = clock
        self._session: Optional[requests.Session] = None
        if http_get_json is None:
            self._session = requests.Session()
            self._session.headers.update({"User-Agent": "FinancialTelemetryWidget/1.1"})
            self._get_json = self._default_get_json
        else:
            self._get_json = http_get_json

    def _default_get_json(self, url: str, timeout: float) -> Any:
        assert self._session is not None
        resp = self._session.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass

    def _fetch_boundary_point(self, host: str, boundary_sec: float) -> Optional[BtcPoint]:
        """Fetch 1m kline at exact boundary timestamp; return None on failure or >60s skew."""
        start_ms = int(boundary_sec * 1000)
        url = f"{host}/api/v3/klines?symbol=BTCUSDT&interval=1m&startTime={start_ms}&limit=1"
        try:
            raw = self._get_json(url, self.timeout_sec)
            return parse_binance_boundary_open(raw, boundary_sec=boundary_sec, max_skew_sec=60.0)
        except Exception as exc:
            logger.debug("Boundary 1m kline fetch failed (%s): %s", host, exc)
            return None

    def _fetch_from_binance_host(self, host: str) -> Dict[str, BtcRangeStats]:
        out: Dict[str, BtcRangeStats] = {}
        now_sec = float(self._clock())
        for rk in RANGE_ORDER:
            interval, limit = BINANCE_KLINE_PARAMS[rk]
            window_sec = RANGE_WINDOW_SEC[rk]
            url = f"{host}/api/v3/klines?symbol=BTCUSDT&interval={interval}&limit={limit}"
            raw = self._get_json(url, self.timeout_sec)
            pts = parse_binance_klines(raw, window_sec=window_sec, now_sec=now_sec)
            boundary_sec = now_sec - window_sec
            bp = self._fetch_boundary_point(host, boundary_sec)
            if bp is not None and pts:
                tail = [p for p in pts if p.ts_sec > bp.ts_sec]
                if tail:
                    pts = [bp] + tail
            stats = compute_range_stats(rk, pts)
            if stats is None:
                raise ValueError(f"Insufficient klines for {rk} from {host}")
            out[rk] = stats
        return out

    def _fetch_from_coingecko(self) -> Dict[str, BtcRangeStats]:
        out: Dict[str, BtcRangeStats] = {}
        day1_raw = self._get_json(
            "https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=1",
            self.timeout_sec,
        )
        for rk in ("1H", "24H"):
            _, max_age = COINGECKO_RANGE_PARAMS[rk]
            pts = parse_coingecko_market_chart(day1_raw, max_age_sec=max_age)
            stats = compute_range_stats(rk, pts)
            if stats is None:
                raise ValueError(f"Insufficient CoinGecko points for {rk}")
            out[rk] = stats

        day7_raw = self._get_json(
            "https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=7",
            self.timeout_sec,
        )
        pts7 = parse_coingecko_market_chart(day7_raw, max_age_sec=7.0 * 86400.0)
        stats7 = compute_range_stats("7D", pts7)
        if stats7 is None:
            raise ValueError("Insufficient CoinGecko points for 7D")
        out["7D"] = stats7
        return out

    def _save_cache(self, snapshot: BtcHistorySnapshot) -> None:
        if not self.cache_path:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "source": snapshot.source,
                "fetched_at": snapshot.fetched_at,
                "ranges": {
                    rk: [asdict(p) for p in st.points]
                    for rk, st in snapshot.ranges.items()
                },
            }
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except Exception as exc:
            logger.debug("BTC history cache save skipped: %s", exc)

    def _load_cache(self) -> Optional[BtcHistorySnapshot]:
        if not self.cache_path or not self.cache_path.exists():
            return None
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            raw_ranges = data.get("ranges", {})
            ranges: Dict[str, BtcRangeStats] = {}
            for rk in RANGE_ORDER:
                items = raw_ranges.get(rk, [])
                pts = [BtcPoint(ts_sec=float(x["ts_sec"]), price=float(x["price"])) for x in items]
                st = compute_range_stats(rk, pts)
                if st is not None:
                    ranges[rk] = st
            if ranges:
                return BtcHistorySnapshot(
                    ranges=ranges,
                    source=str(data.get("source", "Cache")),
                    fetched_at=float(data.get("fetched_at", 0.0)),
                    status="CACHED",
                )
        except Exception as exc:
            logger.debug("BTC history cache load skipped: %s", exc)
        return None

    def fetch_all(self) -> BtcHistorySnapshot:
        """Fetch all ranges with automatic failover. Never raises."""
        providers: List[Tuple[str, Callable[[], Dict[str, BtcRangeStats]]]] = [
            ("Binance", lambda: self._fetch_from_binance_host("https://api.binance.com")),
            ("Binance.US", lambda: self._fetch_from_binance_host("https://api.binance.us")),
            ("CoinGecko", self._fetch_from_coingecko),
        ]
        for name, fn in providers:
            try:
                ranges = fn()
                snap = BtcHistorySnapshot(
                    ranges=ranges,
                    source=name,
                    fetched_at=time.time(),
                    status="LIVE",
                )
                self._save_cache(snap)
                return snap
            except Exception as exc:
                logger.debug("BTC history provider %s failed: %s", name, exc)

        cached = self._load_cache()
        if cached is not None:
            return cached
        return BtcHistorySnapshot(ranges={}, source="Offline", fetched_at=time.time(), status="OFFLINE")


class BtcHistoryWorker:
    """Background daemon thread polling BTC history every 1-5 minutes off the UI thread."""

    def __init__(
        self,
        fetcher: BtcHistoryFetcher,
        on_snapshot: Callable[[BtcHistorySnapshot], None],
        refresh_interval_sec: float = 180.0,
    ) -> None:
        self.fetcher = fetcher
        self.on_snapshot = on_snapshot
        self.refresh_interval_sec = max(60.0, min(300.0, float(refresh_interval_sec)))
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="BtcHistoryPoller", daemon=True)
        self._thread.start()

    def trigger_now(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.fetcher.close()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        last_fetch = 0.0
        while not self._stop.is_set():
            now = time.time()
            forced = self._wake.is_set()
            if forced:
                self._wake.clear()
            if forced or (now - last_fetch) >= self.refresh_interval_sec:
                last_fetch = now
                try:
                    snap = self.fetcher.fetch_all()
                    if not self._stop.is_set():
                        self.on_snapshot(snap)
                except Exception as exc:
                    logger.warning("BTC history worker error: %s", exc)
            self._wake.wait(timeout=2.0)


class BtcHistoryChartWidget(QWidget):
    """Compact interactive BTC price chart with hover/scrub time + price tooltip."""

    hover_changed = Signal(str)
    HL_HEADER_HEIGHT = 14.0

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._stats: Optional[BtcRangeStats] = None
        self._status: str = "LOADING"
        self._hover_idx: Optional[int] = None
        self._last_tooltip_rect: Optional[QRectF] = None
        self.setMinimumHeight(54)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_status(self, status: str) -> None:
        self._status = str(status or "LOADING").upper()
        self.update()

    def empty_state_text(self) -> str:
        if self._status == "OFFLINE":
            return "BTC history unavailable (offline)"
        return "Loading BTC history..."

    def set_stats(self, stats: Optional[BtcRangeStats]) -> None:
        self._stats = stats
        if stats is not None and self._status == 'LOADING':
            self._status = "LIVE"
        if self._hover_idx is not None and (not stats or self._hover_idx >= len(stats.points)):
            self._hover_idx = None
        self.update()

    def set_hover_index(self, index: Optional[int]) -> None:
        if self._stats is None or not self._stats.points or index is None:
            self._hover_idx = None
            self._last_tooltip_rect = None
            self.hover_changed.emit("")
        else:
            clamped = max(0, min(len(self._stats.points) - 1, int(index)))
            self._hover_idx = clamped
            self.hover_changed.emit(self.hover_tooltip_text())
        self.update()

    def hover_point(self) -> Optional[BtcPoint]:
        if self._stats is None or self._hover_idx is None:
            return None
        if 0 <= self._hover_idx < len(self._stats.points):
            return self._stats.points[self._hover_idx]
        return None

    def hover_tooltip_text(self) -> str:
        pt = self.hover_point()
        if pt is None or self._stats is None:
            return ""
        return format_tooltip_text(pt, self._stats.range_key)

    def last_tooltip_rect(self) -> Optional[QRectF]:
        return self._last_tooltip_rect

    def _plot_rect(self) -> QRectF:
        top = self.HL_HEADER_HEIGHT + 2.0
        return QRectF(8.0, top, max(10.0, self.width() - 16.0), max(10.0, self.height() - top - 6.0))

    def index_for_x(self, x: float) -> Optional[int]:
        if self._stats is None or len(self._stats.points) < 2:
            return None
        plot = self._plot_rect()
        frac = max(0.0, min(1.0, (x - plot.left()) / max(1.0, plot.width())))
        return int(round(frac * (len(self._stats.points) - 1)))

    def mouseMoveEvent(self, event: Any) -> None:
        idx = self.index_for_x(float(event.position().x()))
        self.set_hover_index(idx)
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self.set_hover_index(None)
        super().leaveEvent(event)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        if w <= 4 or h <= 4:
            return

        painter.setBrush(QColor(10, 14, 20, 235))
        painter.setPen(QPen(QColor("#242E3D"), 1.0))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 6, 6)

        if self._stats is None or len(self._stats.points) < 2:
            self._last_tooltip_rect = None
            msg_color = QColor("#D29922") if self._status == "OFFLINE" else QColor("#8B949E")
            painter.setPen(msg_color)
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, self.empty_state_text())
            return

        pts = self._stats.points
        plot = self._plot_rect()
        lo = self._stats.low
        hi = self._stats.high
        span = (hi - lo) if (hi - lo) > 1e-9 else 1.0
        n = len(pts)

        grid_pen = QPen(QColor(48, 54, 61, 110), 0.8, Qt.PenStyle.DashLine)
        painter.setPen(grid_pen)
        mid_y = plot.top() + plot.height() * 0.5
        painter.drawLine(QPointF(plot.left(), mid_y), QPointF(plot.right(), mid_y))

        coords: List[QPointF] = []
        for i, p in enumerate(pts):
            x = plot.left() + (i / (n - 1)) * plot.width()
            y = plot.bottom() - ((p.price - lo) / span) * plot.height()
            coords.append(QPointF(x, y))

        is_up = self._stats.change_pct >= 0
        line_color = QColor("#3FB950") if is_up else QColor("#F85149")

        line_path = QPainterPath(coords[0])
        if len(coords) >= 3:
            for i in range(1, len(coords) - 1):
                mid = QPointF(
                    (coords[i].x() + coords[i + 1].x()) * 0.5,
                    (coords[i].y() + coords[i + 1].y()) * 0.5,
                )
                line_path.quadTo(coords[i], mid)
            line_path.lineTo(coords[-1])
        else:
            for c in coords[1:]:
                line_path.lineTo(c)

        fill_path = QPainterPath(line_path)
        fill_path.lineTo(coords[-1].x(), plot.bottom())
        fill_path.lineTo(coords[0].x(), plot.bottom())
        fill_path.closeSubpath()

        grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
        top_c = QColor(line_color)
        top_c.setAlpha(75)
        bot_c = QColor(line_color)
        bot_c.setAlpha(6)
        grad.setColorAt(0.0, top_c)
        grad.setColorAt(1.0, bot_c)
        painter.fillPath(fill_path, grad)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.strokePath(line_path, QPen(line_color, 1.8))

        # Dedicated top header strip for H / L labels (y=1..HL_HEADER_HEIGHT)
        painter.setFont(QFont("Segoe UI", 7))
        painter.setPen(QColor("#7D8590"))
        painter.drawText(
            QRectF(plot.left(), 1.0, plot.width(), self.HL_HEADER_HEIGHT - 1.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"H {format_price_compact(hi)}  L {format_price_compact(lo)}",
        )

        if self._hover_idx is not None and 0 <= self._hover_idx < len(coords):
            hc = coords[self._hover_idx]
            painter.setPen(QPen(QColor("#58A6FF"), 1.0, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(hc.x(), plot.top()), QPointF(hc.x(), plot.bottom()))

            painter.setBrush(QColor("#F0F6FC"))
            painter.setPen(QPen(line_color, 1.8))
            painter.drawEllipse(hc, 3.5, 3.5)

            tip = self.hover_tooltip_text()
            if tip:
                font = QFont("Segoe UI", 8)
                font.setBold(True)
                painter.setFont(font)
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(tip) + 12
                th = fm.height() + 5
                # Flip tooltip to left of crosshair when near right side
                if hc.x() + 8 + tw > w - 4 or hc.x() > w * 0.55:
                    tx = hc.x() - tw - 8
                else:
                    tx = hc.x() + 8
                tx = max(4.0, min(float(w - tw - 4), tx))
                # Strictly keep tooltip below the H/L header strip so they never overlap
                min_ty = self.HL_HEADER_HEIGHT + 1.0
                max_ty = max(min_ty, float(h - th - 3))
                ty = max(min_ty, min(max_ty, hc.y() - th * 0.5))
                tip_rect = QRectF(tx, ty, tw, th)
                self._last_tooltip_rect = tip_rect
                painter.setBrush(QColor(15, 22, 33, 245))
                painter.setPen(QPen(QColor("#58A6FF"), 1.0))
                painter.drawRoundedRect(tip_rect, 4, 4)
                painter.setPen(QColor("#F0F6FC"))
                painter.drawText(tip_rect, Qt.AlignmentFlag.AlignCenter, tip)
        else:
            self._last_tooltip_rect = None


class BtcHistoryPanel(QFrame):
    """Compact BTC 1H / 24H / 7D history panel embedded in Zone 4."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._snapshot: Optional[BtcHistorySnapshot] = None
        self._selected_range: str = "24H"
        self._range_buttons: Dict[str, QPushButton] = {}

        self.setObjectName("BtcHistoryPanel")
        self.setStyleSheet(
            "QFrame#BtcHistoryPanel { background: rgba(12, 16, 24, 220); "
            "border: 1px solid #263040; border-radius: 8px; }"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 4, 7, 4)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(4)
        title = QLabel("BTC HISTORY")
        title.setStyleSheet("font-size: 10px; font-weight: 800; color: #D4AF37;")
        top.addWidget(title)

        for rk in RANGE_ORDER:
            btn = QPushButton(f"{rk} --")
            btn.setCheckable(True)
            btn.setChecked(rk == self._selected_range)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=rk: self.select_range(k))
            self._range_buttons[rk] = btn
            top.addWidget(btn)

        top.addStretch()

        self.detail_lbl = QLabel("Hover chart for time & price")
        self.detail_lbl.setStyleSheet("font-size: 10px; color: #8B949E;")
        top.addWidget(self.detail_lbl)
        lay.addLayout(top)

        self.chart_widget = BtcHistoryChartWidget(self)
        self.chart_widget.hover_changed.connect(self._on_chart_hover)
        lay.addWidget(self.chart_widget, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._style_range_buttons()

    def selected_range(self) -> str:
        return self._selected_range

    def current_stats(self) -> Optional[BtcRangeStats]:
        if not self._snapshot:
            return None
        return self._snapshot.ranges.get(self._selected_range)

    def select_range(self, range_key: str) -> None:
        rk = range_key.upper()
        if rk not in RANGE_ORDER:
            return
        self._selected_range = rk
        for k, btn in self._range_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(k == rk)
            btn.blockSignals(False)
        self._style_range_buttons()
        stats = self.current_stats()
        self.chart_widget.set_stats(stats)
        self._update_detail_label()

    def update_snapshot(self, snapshot: BtcHistorySnapshot) -> None:
        self._snapshot = snapshot
        for rk in RANGE_ORDER:
            btn = self._range_buttons[rk]
            st = snapshot.ranges.get(rk)
            if st is None:
                btn.setText(f"{rk} --")
                btn.setToolTip(f"BTC {rk}: unavailable")
            else:
                sign = "+" if st.change_pct >= 0 else ""
                btn.setText(f"{rk} {sign}{st.change_pct:.2f}%")
                btn.setToolTip(
                    f"BTC {rk}: {format_price_usd(st.start_price)} -> {format_price_usd(st.end_price)} "
                    f"({sign}{st.change_pct:.2f}%)"
                )
        self._style_range_buttons()
        self.chart_widget.set_status(snapshot.status)
        self.chart_widget.set_stats(self.current_stats())
        self._update_detail_label()

    def _style_range_buttons(self) -> None:
        for rk, btn in self._range_buttons.items():
            st = self._snapshot.ranges.get(rk) if self._snapshot else None
            if st is None:
                fg = "#8B949E"
            else:
                fg = "#3FB950" if st.change_pct >= 0 else "#F85149"
            active = rk == self._selected_range
            bg = "#1D283A" if active else "#131922"
            border = "#58A6FF" if active else "#2D3646"
            btn.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {border}; "
                "border-radius: 5px; padding: 1px 5px; font-size: 10px; font-weight: 700; }"
                "QPushButton:hover { border-color: #79C0FF; }"
            )

    def _on_chart_hover(self, text: str) -> None:
        if text:
            self.detail_lbl.setText(text)
            self.detail_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #F0F6FC;")
        else:
            self._update_detail_label()

    def _update_detail_label(self) -> None:
        st = self.current_stats()
        if st is None:
            status = self._snapshot.status if self._snapshot else "LOADING"
            self.detail_lbl.setText("Offline (no cache)" if status == "OFFLINE" else "Loading...")
            self.detail_lbl.setStyleSheet("font-size: 10px; color: #D29922;" if status == "OFFLINE" else "font-size: 10px; color: #8B949E;")
            return
        color = "#3FB950" if st.change_pct >= 0 else "#F85149"
        self.detail_lbl.setText(
            f"{format_price_compact(st.start_price)} -> {format_price_compact(st.end_price)}"
        )
        self.detail_lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {color};")
