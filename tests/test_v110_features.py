"""Tests for Financial Telemetry Widget v1.1.0: Edge-Dock, BTC History, and UI Responsiveness."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, List

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from alert_engine import RapidMoveAlertEngine, load_config_safe
from btc_history import (
    BtcHistoryFetcher,
    BtcHistoryPanel,
    BtcHistorySnapshot,
    BtcHistoryWorker,
    BtcPoint,
    compute_range_stats,
    format_tooltip_text,
    parse_binance_klines,
)
from main import apply_fusion_dark_theme
from ui_widget import TelemetryWidget


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_klines(start_ts_sec: float, step_sec: float, prices: List[float]) -> List[List[Any]]:
    rows = []
    for i, p in enumerate(prices):
        ts_ms = int((start_ts_sec + i * step_sec) * 1000)
        rows.append([ts_ms, str(p), str(p + 10), str(p - 10), str(p), "100.0", ts_ms + 1000])
    return rows


def test_edge_dock_left_right_collapse_expand_and_persistence(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    cfg["edge_dock"]["slide_duration_ms"] = 0
    cfg["edge_dock"]["auto_hide_delay_ms"] = 150
    engine = RapidMoveAlertEngine(cfg)
    widget = TelemetryWidget(cfg, cfg_path, engine)
    widget.show()
    app.processEvents()

    avail = (widget.screen() or app.primaryScreen()).availableGeometry()

    # Enable right-edge dock & verify expanded + handle geometry
    widget.edge_dock.set_enabled(True, side="right")
    app.processEvents()
    assert widget.edge_dock.is_enabled() is True
    assert widget.edge_dock.side() == "right"
    exp_r = widget.edge_dock.expanded_geometry()
    assert exp_r.right() == avail.right()
    hdl_r = widget.edge_dock.handle_geometry()
    assert hdl_r.right() == avail.right()

    # Collapse to right edge -> main widget hidden, thin handle visible at right edge
    widget.edge_dock.collapse(animated=False)
    app.processEvents()
    assert widget.edge_dock.is_collapsed() is True
    assert widget.isVisible() is False
    assert widget.edge_dock.handle.isVisible() is True
    assert widget.edge_dock.handle.geometry().right() == avail.right()

    # Expand back -> handle hidden, widget visible at right edge
    widget.edge_dock.expand(animated=False)
    app.processEvents()
    assert widget.edge_dock.is_collapsed() is False
    assert widget.isVisible() is True
    assert widget.edge_dock.handle.isVisible() is False

    # Switch to left edge & verify geometry + persistence
    widget.edge_dock.set_side("left")
    app.processEvents()
    assert widget.edge_dock.side() == "left"
    assert widget.edge_dock.expanded_geometry().left() == avail.left()
    assert widget.edge_dock.handle_geometry().left() == avail.left()

    reloaded, recovered = load_config_safe(cfg_path)
    assert recovered is False
    assert reloaded["edge_dock"]["enabled"] is True
    assert reloaded["edge_dock"]["side"] == "left"

    # Auto-hide fires after leave delay and can be cancelled on enter
    widget.edge_dock.on_widget_leave()
    widget.edge_dock.on_widget_enter()
    assert widget.edge_dock.is_collapsed() is False

    widget.edge_dock.cleanup()
    widget.close()


def test_btc_history_math_range_switching_and_tooltip() -> None:
    app = _ensure_qapp()
    base_ts = 1735689600.0  # 2025-01-01 00:00:00 UTC
    k1h = _make_klines(base_ts, 60.0, [95000.0, 95250.0, 95950.0])  # +1.00%
    k24h = _make_klines(base_ts, 900.0, [100000.0, 99000.0, 98000.0])  # -2.00%
    k7d = _make_klines(base_ts, 7200.0, [90000.0, 94500.0, 99000.0])  # +10.00%

    s1h = compute_range_stats("1H", parse_binance_klines(k1h))
    s24h = compute_range_stats("24H", parse_binance_klines(k24h))
    s7d = compute_range_stats("7D", parse_binance_klines(k7d))
    assert s1h is not None and s24h is not None and s7d is not None
    assert s1h.change_pct == 1.0
    assert s1h.change_abs == 950.0
    assert s24h.change_pct == -2.0
    assert s7d.change_pct == 10.0

    snap = BtcHistorySnapshot(
        ranges={"1H": s1h, "24H": s24h, "7D": s7d},
        source="Binance",
        fetched_at=time.time(),
        status="LIVE",
    )
    panel = BtcHistoryPanel()
    panel.resize(460, 120)
    panel.update_snapshot(snap)
    app.processEvents()

    assert panel.selected_range() == "24H"
    assert "-2.00%" in panel._range_buttons["24H"].text()
    assert "+1.00%" in panel._range_buttons["1H"].text()
    assert "+10.00%" in panel._range_buttons["7D"].text()

    # Switch to 1H and hover middle point -> verify exact tooltip text
    panel.select_range("1H")
    assert panel.selected_range() == "1H"
    panel.chart_widget.set_hover_index(2)
    expected_tip = format_tooltip_text(BtcPoint(ts_sec=base_ts + 61.0, price=95250.0), '1H')
    assert panel.chart_widget.hover_tooltip_text() == expected_tip
    assert "$95,250.00" in panel.detail_lbl.text()

    # Switch to 7D and verify stats update
    panel.select_range("7D")
    assert panel.current_stats() == s7d
    panel.close()


def test_btc_history_fetcher_failover_and_cache_without_raising(tmp_path: Path) -> None:
    cache_path = tmp_path / "btc_cache.json"
    now_ms = int(time.time() * 1000)

    def mock_cg_only(url: str, _timeout: float) -> Any:
        if "binance" in url:
            raise ConnectionError("Binance blocked")
        if "days=1" in url:
            return {
                "prices": [
                    [now_ms - 86400_000, 94000.0],
                    [now_ms - 3500_000, 95000.0],
                    [now_ms - 1800_000, 95500.0],
                    [now_ms, 96000.0],
                ]
            }
        return {
            "prices": [
                [now_ms - 7 * 86400_000, 88000.0],
                [now_ms - 3 * 86400_000, 92000.0],
                [now_ms, 96000.0],
            ]
        }

    fetcher = BtcHistoryFetcher(cache_path=cache_path, timeout_sec=2.0, http_get_json=mock_cg_only)
    snap = fetcher.fetch_all()
    assert snap.status == "LIVE"
    assert snap.source == "CoinGecko"
    assert set(snap.ranges.keys()) == {"1H", "24H", "7D"}
    assert cache_path.exists()

    # All providers fail -> graceful disk cache fallback
    def mock_all_fail(_url: str, _timeout: float) -> Any:
        raise TimeoutError("Network down")

    offline_cached = BtcHistoryFetcher(cache_path=cache_path, timeout_sec=1.0, http_get_json=mock_all_fail)
    snap_cached = offline_cached.fetch_all()
    assert snap_cached.status == "CACHED"
    assert set(snap_cached.ranges.keys()) == {"1H", "24H", "7D"}

    # No cache + all fail -> clean OFFLINE snapshot, no crash
    no_cache = BtcHistoryFetcher(cache_path=tmp_path / "missing.json", timeout_sec=1.0, http_get_json=mock_all_fail)
    snap_off = no_cache.fetch_all()
    assert snap_off.status == "OFFLINE"
    assert snap_off.ranges == {}


def test_ui_event_loop_remains_responsive_during_slow_network(tmp_path: Path) -> None:
    app = _ensure_qapp()
    received: List[BtcHistorySnapshot] = []

    def slow_network(url: str, _timeout: float) -> Any:
        time.sleep(0.2)  # Simulate slow network off UI thread
        return _make_klines(1735689600.0, 60.0, [95000.0, 95500.0, 96000.0])

    fetcher = BtcHistoryFetcher(cache_path=tmp_path / 'c.json', timeout_sec=3.0, http_get_json=slow_network)
    worker = BtcHistoryWorker(fetcher=fetcher, on_snapshot=received.append, refresh_interval_sec=180.0)

    # Heartbeat timer every 25ms while worker runs slow network calls (~0.6s total)
    ticks: List[float] = []
    timer = QTimer()
    timer.setInterval(25)
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start()
    worker.start()

    t_end = time.perf_counter() + 1.6
    while time.perf_counter() < t_end:
        app.processEvents()
        time.sleep(0.005)

    timer.stop()
    worker.stop()

    assert len(received) >= 1
    assert len(ticks) >= 15
    max_gap_ms = max((ticks[i] - ticks[i - 1]) * 1000.0 for i in range(1, len(ticks)))
    assert max_gap_ms < 200.0, f"UI heartbeat stalled for {max_gap_ms:.1f}ms"


def test_fusion_dark_theme_and_ascii_buttons(tmp_path: Path) -> None:
    app = _ensure_qapp()
    apply_fusion_dark_theme(app)
    assert app.style().objectName().lower() == "fusion"
    assert app.palette().window().color().lightness() < 40

    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    widget = TelemetryWidget(cfg, cfg_path, engine)
    for btn in widget.findChildren(QPushButton):
        txt = btn.text()
        assert txt.isascii(), f"Non-ASCII button glyph found: {txt!r}"
    widget.edge_dock.cleanup()
    widget.close()


def test_btc_kline_start_uses_boundary_open_and_full_window() -> None:
    # Build 98 x 15m candles (24.5h) where the boundary candle has distinct OPEN vs CLOSE
    now_sec = 1735776000.0  # exact reference 'now'
    step = 900.0  # 15m
    # Candle 0 starts at now - 24.5h; Candle 2 starts at now - 24.0h (exact boundary)
    start_0 = now_sec - 98 * step
    klines = []
    for i in range(98):
        open_ts = start_0 + i * step
        close_ts = open_ts + step - 0.001
        if i == 2:
            # Exact 24h boundary candle: OPEN=94000, CLOSE=94500
            open_p, close_p = 94000.0, 94500.0
        elif i == 97:
            open_p, close_p = 95500.0, 95880.0
        else:
            open_p, close_p = 94500.0, 94600.0
        klines.append([
            int(open_ts * 1000),
            f"{open_p:.2f}",
            f"{max(open_p, close_p) + 10:.2f}",
            f"{min(open_p, close_p) - 10:.2f}",
            f"{close_p:.2f}",
            "100.0",
            int(close_ts * 1000),
        ])

    pts = parse_binance_klines(klines, window_sec=86400.0, now_sec=now_sec)
    stats = compute_range_stats("24H", pts)
    assert stats is not None
    # Start point must be candle 2 OPEN (94000.0), not candle 2 CLOSE (94500.0)
    assert pts[0].ts_sec == start_0 + 2 * step
    assert stats.start_price == 94000.0
    assert stats.end_price == 95880.0
    assert stats.change_pct == 2.0
    assert (pts[-1].ts_sec - pts[0].ts_sec) >= 86399.0


def test_live_btc_24h_matches_binance_ticker(tmp_path: Path) -> None:
    import pytest
    import requests

    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/24hr?symbol=BTCUSDT", timeout=6)
        r.raise_for_status()
        ticker_pct = float(r.json()["priceChangePercent"])
    except Exception as exc:
        pytest.skip(f"Binance 24hr ticker unavailable: {exc}")

    fetcher = BtcHistoryFetcher(cache_path=tmp_path / "live_btc.json", timeout_sec=6.0)
    snap = fetcher.fetch_all()
    fetcher.close()
    if snap.status != "LIVE" or "24H" not in snap.ranges or snap.source != "Binance":
        pytest.skip(f"Binance klines unavailable (got {snap.source}/{snap.status})")

    app_pct = snap.ranges["24H"].change_pct
    diff_pp = abs(app_pct - ticker_pct)
    print(f"LIVE 24H CHECK: app={app_pct:+.2f}% vs binance_24hr={ticker_pct:+.2f}% (diff={diff_pp:.4f} pp)")
    assert diff_pp <= 0.15, f"24H drift too large: app={app_pct}% vs ticker={ticker_pct}% (diff={diff_pp:.3f}pp)"


def test_default_five_coins_visible_without_scrolling(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    widget = TelemetryWidget(cfg, cfg_path, engine)
    widget.resize(1060, 680)
    widget.show()
    app.processEvents()

    assert len(widget._crypto_rows) == 5
    sb = widget.crypto_scroll.verticalScrollBar()
    assert sb.maximum() == 0, f"Default 5 coins require scrolling (scrollbar max={sb.maximum()})"
    widget.edge_dock.cleanup()
    widget.close()


def test_btc_chart_tooltip_never_overlaps_hl_label_and_offline_state() -> None:
    app = _ensure_qapp()
    panel = BtcHistoryPanel()
    panel.resize(480, 96)
    panel.show()
    app.processEvents()

    # 1. Offline state with no cache -> chart shows clear offline message, not Loading...
    off_snap = BtcHistorySnapshot(ranges={}, source="Offline", fetched_at=time.time(), status="OFFLINE")
    panel.update_snapshot(off_snap)
    app.processEvents()
    assert "offline" in panel.chart_widget.empty_state_text().lower()
    assert "loading" not in panel.chart_widget.empty_state_text().lower()
    assert "offline" in panel.detail_lbl.text().lower()

    # 2. Switch back to live data -> chart shows data and right-edge tooltip stays below H/L label
    now = time.time()
    pts = [BtcPoint(now - (49 - i) * 300, 95000.0 + i * 35.0) for i in range(50)]
    st = compute_range_stats("24H", pts)
    assert st is not None
    live_snap = BtcHistorySnapshot(ranges={"24H": st}, source="Binance", fetched_at=now, status="LIVE")
    panel.update_snapshot(live_snap)
    panel.chart_widget.set_hover_index(len(pts) - 3)  # Near right edge
    app.processEvents()
    panel.chart_widget.grab()  # Trigger paintEvent

    rect = panel.chart_widget.last_tooltip_rect()
    assert rect is not None
    assert rect.top() >= panel.chart_widget.HL_HEADER_HEIGHT
    assert rect.right() <= panel.chart_widget.width() - 4
    panel.close()


def test_btc_exact_1m_boundary_candle_for_all_three_ranges_and_fallback(tmp_path: Path) -> None:
    now_sec = 1735776000.0
    # Distinct boundary 1m OPEN prices vs chart-candle OPEN prices
    boundary_prices = {"1H": 95000.0, "24H": 92000.0, "7D": 85000.0}
    end_price = 96000.0
    windows = {"1H": 3600.0, "24H": 86400.0, "7D": 7.0 * 86400.0}

    def mock_binance(url: str, _timeout: float) -> Any:
        if "startTime=" in url:
            st_ms = int(url.split("startTime=")[1].split("&")[0])
            st_sec = st_ms / 1000.0
            for rk, wsec in windows.items():
                if abs((now_sec - wsec) - st_sec) < 5.0:
                    # 1m candle opening 15s after exact boundary (within 60s)
                    open_ms = int((st_sec + 15.0) * 1000)
                    p = boundary_prices[rk]
                    return [[open_ms, f"{p:.2f}", f"{p+5:.2f}", f"{p-5:.2f}", f"{p+2:.2f}", "10", open_ms + 59999]]
            return []
        # Chart candles have intentionally different start price (90000) to prove 1m boundary is used
        return [
            [int((now_sec - 7 * 86400 - 3600) * 1000), "90000.00", "90100.00", "89900.00", "90050.00", "10", int((now_sec - 7 * 86400) * 1000)],
            [int((now_sec - 60) * 1000), "95900.00", "96050.00", "95850.00", f"{end_price:.2f}", "10", int(now_sec * 1000)],
        ]

    fetcher = BtcHistoryFetcher(cache_path=tmp_path / "exact.json", http_get_json=mock_binance, clock=lambda: now_sec)
    snap = fetcher.fetch_all()
    assert snap.status == "LIVE"
    for rk, wsec in windows.items():
        st = snap.ranges[rk]
        assert st.start_price == boundary_prices[rk]
        assert st.end_price == end_price
        span = st.points[-1].ts_sec - st.points[0].ts_sec
        assert abs(span - wsec) <= 60.0, f"{rk} span {span}s drifted > 60s from {wsec}s"

    # Fallback: if boundary 1m request fails, gracefully fall back to chart candles without raising
    def mock_boundary_fails(url: str, _timeout: float) -> Any:
        if "startTime=" in url:
            raise ConnectionError("boundary timeout")
        return mock_binance(url, _timeout)

    fb_fetcher = BtcHistoryFetcher(cache_path=tmp_path / "fb.json", http_get_json=mock_boundary_fails, clock=lambda: now_sec)
    fb_snap = fb_fetcher.fetch_all()
    assert fb_snap.status == "LIVE"
    assert set(fb_snap.ranges.keys()) == {"1H", "24H", "7D"}
    assert fb_snap.ranges["7D"].start_price == 90000.0


def test_live_btc_1h_24h_7d_match_exact_1m_boundary_reference(tmp_path: Path) -> None:
    import pytest
    import requests

    now_sec = time.time()
    fetcher = BtcHistoryFetcher(cache_path=tmp_path / "live_exact.json", timeout_sec=6.0, clock=lambda: now_sec)
    snap = fetcher.fetch_all()
    fetcher.close()
    if snap.status != "LIVE" or snap.source != "Binance":
        pytest.skip(f"Binance live feed unavailable (got {snap.source}/{snap.status})")

    windows = {"1H": 3600.0, "24H": 86400.0, "7D": 7.0 * 86400.0}
    try:
        cur_resp = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=6)
        cur_resp.raise_for_status()
        cur_price = float(cur_resp.json()["price"])
    except Exception as exc:
        pytest.skip(f"Binance reference price unavailable: {exc}")

    for rk, wsec in windows.items():
        start_ms = int((now_sec - wsec) * 1000)
        try:
            r = requests.get(
                f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1m&startTime={start_ms}&limit=1",
                timeout=6,
            )
            r.raise_for_status()
            ref_open = float(r.json()[0][1])
        except Exception as exc:
            pytest.skip(f"Binance reference 1m kline unavailable: {exc}")
        ref_pct = ((cur_price - ref_open) / ref_open) * 100.0
        app_pct = snap.ranges[rk].change_pct
        diff_pp = abs(app_pct - ref_pct)
        print(f"LIVE {rk} EXACT CHECK: app={app_pct:+.2f}% vs ref={ref_pct:+.2f}% (diff={diff_pp:.4f} pp)")
        assert diff_pp <= 0.05, f"{rk} drift too large: app={app_pct:+.2f}% vs ref={ref_pct:+.2f}% (diff={diff_pp:.4f} pp)"


def test_btc_chart_area_fill_follows_curve_not_diagonal() -> None:
    """Area fill must follow the smoothed curve under peaks and stay empty above valleys (no diagonal wedge)."""
    from btc_history import BtcHistoryChartWidget, BtcPoint, BtcRangeStats
    _ensure_qapp()

    # Build a clear high peak at 25% width and deep valley at 75% width, with start & end at midpoint
    n = 41
    pts = []
    for i in range(n):
        t = i / (n - 1)
        if t < 0.5:
            # High peak centered at t=0.25 -> price=100k
            price = 95000.0 + 5000.0 * max(0.0, 1.0 - abs(t - 0.25) * 4.0)
        else:
            # Deep valley centered at t=0.75 -> price=90k
            price = 95000.0 - 5000.0 * max(0.0, 1.0 - abs(t - 0.75) * 4.0)
        pts.append(BtcPoint(1700000000.0 + i * 600.0, price))
    pts[-1] = BtcPoint(pts[-1].ts_sec, 95100.0)  # positive change -> green fill

    stats = BtcRangeStats(
        range_key="24H",
        points=pts,
        start_price=pts[0].price,
        end_price=pts[-1].price,
        low=min(p.price for p in pts),
        high=max(p.price for p in pts),
        change_abs=pts[-1].price - pts[0].price,
        change_pct=0.11,
    )

    for w_px, h_px in [(280, 68), (1000, 300)]:
        chart = BtcHistoryChartWidget()
        chart.resize(w_px, h_px)
        chart.set_stats(stats)
        img = chart.grab().toImage()

        plot = chart._plot_rect()
        # Under the peak (x = 25%, y = 30% down from plot.top -> ABOVE the start-to-end midpoint line!)
        peak_x = int(plot.left() + plot.width() * 0.25)
        peak_fill_y = int(plot.top() + plot.height() * 0.30)
        peak_col = img.pixelColor(peak_x, peak_fill_y)

        # Above the valley (x = 75%, y = 70% down from plot.top -> BELOW the start-to-end midpoint line, ABOVE valley curve!)
        valley_x = int(plot.left() + plot.width() * 0.75)
        valley_above_y = int(plot.top() + plot.height() * 0.70)
        valley_col = img.pixelColor(valley_x, valley_above_y)

        # Peak interior MUST have green tint significantly higher than red/blue
        assert (peak_col.green() - peak_col.red()) >= 8, (
            f"Expected green area fill under peak at ({w_px}x{h_px}), got RGB=({peak_col.red()},{peak_col.green()},{peak_col.blue()})"
        )
        # Space above valley MUST be dark background (no green wedge)
        assert (valley_col.green() - valley_col.red()) <= 5, (
            f"Expected dark background above valley at ({w_px}x{h_px}), got RGB=({valley_col.red()},{valley_col.green()},{valley_col.blue()})"
        )
        chart.close()
