"""Headless Qt UI, multi-monitor clamping, rapid-tick batching, and screenshot tests."""

from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from alert_engine import AudioPlayer, DEFAULT_CONFIG, RapidMoveAlertEngine
from data_feeds import (
    BondQuote,
    BondsSnapshot,
    CryptoTick,
    CurrencyQuote,
    FedRateSnapshot,
    PanelPayload,
)
from ui_widget import TelemetryWidget


def _get_app() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


def test_widget_renders_all_4_zones_and_handles_stress(tmp_path: Path) -> None:
    app = _get_app()
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    # Simulate disconnected second monitor off-screen coords
    cfg["window"]["x"] = 99999
    cfg["window"]["y"] = 99999
    cfg_path = tmp_path / "config.json"

    engine = RapidMoveAlertEngine(cfg, audio_player=AudioPlayer(enabled=True))
    widget = TelemetryWidget(cfg, cfg_path, engine)
    engine.on_alert = lambda ev: widget.alert_fired.emit(ev)
    widget.show()
    app.processEvents()

    # Clamped back onto valid screen
    assert widget.x() < 50000 and widget.y() < 50000

    # Feed all 4 zones
    now = time.time()
    widget._on_currencies_payload(
        PanelPayload(
            "currencies",
            "LIVE",
            "Yahoo Finance",
            now,
            [
                CurrencyQuote("DX-Y.NYB", "DXY", 104.25, 0.34, [103.8, 104.0, 104.1, 104.25], 2),
                CurrencyQuote("EURUSD=X", "EUR/USD", 1.0715, -0.21, [1.074, 1.073, 1.072, 1.0715], 4),
                CurrencyQuote("GBPUSD=X", "GBP/USD", 1.2780, 0.12, [1.275, 1.276, 1.277, 1.278], 4),
                CurrencyQuote("USDJPY=X", "USD/JPY", 154.60, 0.45, [153.9, 154.2, 154.4, 154.6], 2),
                CurrencyQuote("GC=F", "XAU/USD", 2685.40, 0.88, [2660.0, 2672.0, 2680.0, 2685.4], 2),
            ],
        )
    )
    widget._on_fed_payload(
        PanelPayload(
            "fed",
            "LIVE",
            "FRED + ZQ=F Futures",
            now,
            FedRateSnapshot(4.25, 4.50, 4.30, 30.0, 70.0, 0.0, "2027-01-27T19:00:00+00:00", "FRED + ZQ=F Futures"),
        )
    )
    widget._on_bonds_payload(
        PanelPayload(
            "bonds",
            "LIVE",
            "US Treasury",
            now,
            BondsSnapshot(
                [
                    BondQuote("2Y", 4.310, 2.5),
                    BondQuote("5Y", 4.380, 1.8),
                    BondQuote("10Y", 4.520, -1.2),
                    BondQuote("30Y", 4.710, -0.8),
                ],
                spread_2s10s_bps=21.0,
                inverted=False,
                as_of="2026-12-24",
            ),
        )
    )
    widget._on_crypto_status("LIVE", "Binance WS")
    widget._on_funding_rates({"BTC": 0.012, "ETH": 0.055, "SOL": -0.018})

    # Rapid-tick flood (500 ticks) + trigger pump alert
    for i in range(500):
        price = 95000.0 + i * 3.5
        t = CryptoTick("BTC", "BTCUSDT", price, 2.4, 500000.0, now + i * 0.01)
        engine.process_tick(t.coin, t.price, t.quote_volume, now_ts=t.ts)
        widget._queue_crypto_tick(t)
    widget._queue_crypto_tick(CryptoTick("ETH", "ETHUSDT", 3420.50, 1.85, 250000.0, now))
    widget._queue_crypto_tick(CryptoTick("SOL", "SOLUSDT", 198.40, -1.12, 180000.0, now))
    widget._flush_crypto_ticks()
    app.processEvents()

    assert widget.alert_drawer.count() >= 1
    assert "4.25%" in widget.fed_range_lbl.text()
    assert widget.spread_state_lbl.text() == "NORMAL"

    # Save visual preview screenshot for inspection
    preview_path = tmp_path / "widget_preview.png"
    widget.grab().save(str(preview_path))
    assert preview_path.exists() and preview_path.stat().st_size > 10_000

    # Test profiles & compact strip & panic mute
    widget._apply_profile("Macro Focus")
    assert widget.zone4.isHidden()
    widget._apply_profile("Crypto Scalping")
    assert widget.zone1.isHidden() and not widget.zone4.isHidden()
    widget._apply_profile("Full 4-Zone")
    assert not widget.zone1.isHidden() and not widget.zone4.isHidden()

    widget._toggle_compact_strip(True)
    assert widget.height() <= 90
    widget._toggle_compact_strip(False)
    assert widget.height() >= 440

    widget._toggle_mute(True)
    assert engine.muted is True
    widget.close()


# ======================= v2.0 UI tests =======================
import time as _time

from PySide6.QtCore import QPoint, QRect

from alert_engine import AlertEvent, normalize_config
from ui_widget import SettingsDialog


def _make_widget(tmp_path: Path, **dock):
    app = _get_app()
    cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
    cfg["dock"].update(dock)
    engine = RapidMoveAlertEngine(cfg, audio_player=AudioPlayer(enabled=True))
    widget = TelemetryWidget(cfg, tmp_path / "config.json", engine)
    engine.on_alert = lambda ev: widget.alert_fired.emit(ev)
    widget.show()
    app.processEvents()
    return app, cfg, engine, widget


def _settle(app, seconds: float = 0.35) -> None:
    end = _time.time() + seconds
    while _time.time() < end:
        app.processEvents()
        _time.sleep(0.01)


def test_watchlist_order_buttons_and_drag_persist_regardless_of_tick_order(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    dlg = SettingsDialog(widget)
    assert dlg.current_list_order() == ["BTC", "ETH", "SOL", "XRP", "BNB"]
    assert widget.move_coin("SOL", -1) is True
    assert widget.rendered_coin_order() == ["BTC", "SOL", "ETH", "XRP", "BNB"]
    assert widget.move_coin("BTC", -1) is False  # already at top
    dlg.refresh_order_list()
    dlg.simulate_drag(0, 4)  # drag BTC to the bottom
    app.processEvents()
    assert cfg["crypto"]["watchlistOrder"] == ["SOL", "ETH", "XRP", "BNB", "BTC"]
    assert cfg["crypto"]["selected_coins"] == cfg["crypto"]["watchlistOrder"]

    now = _time.time()
    for coin, price in [("BNB", 600.0), ("BTC", 95000.0), ("XRP", 2.2), ("ETH", 3400.0), ("SOL", 190.0)]:
        widget._queue_crypto_tick(CryptoTick(coin, coin + "USDT", price, 1.0, 100.0, now))
    widget._flush_crypto_ticks()
    app.processEvents()
    assert widget.rendered_coin_order() == ["SOL", "ETH", "XRP", "BNB", "BTC"]
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved["crypto"]["watchlistOrder"] == ["SOL", "ETH", "XRP", "BNB", "BTC"]
    assert dlg.order_list.dragDropMode() == dlg.order_list.dragDropMode().InternalMove
    widget.close()


def test_edge_dock_left_right_collapse_expand_and_alt_t(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    avail = widget._screen_rect()
    assert widget._is_edge_mode() and not widget.is_collapsed()
    assert widget.geometry().right() == avail.right()
    assert widget.side_right_btn.isChecked() and not widget.side_left_btn.isChecked()

    widget.set_dock_side("left")
    _settle(app)
    assert cfg["dock"]["dockSide"] == "left"
    assert widget.x() == avail.left()
    assert widget.side_left_btn.isChecked()

    widget.collapse_drawer(animated=False)
    app.processEvents()
    assert widget.is_collapsed()
    assert widget.width() == cfg["dock"]["handleWidth"]
    assert widget.height() == cfg["dock"]["handleHeight"]
    assert widget.x() == avail.left()
    assert widget.edge_handle.isVisible() and not widget.root_frame.isVisible()

    widget.toggle_drawer()  # Alt+T
    _settle(app)
    assert not widget.is_collapsed()
    assert widget.width() == cfg["window"]["width"]
    assert widget.root_frame.isVisible() and not widget.edge_handle.isVisible()

    widget.set_dock_side("right")
    _settle(app)
    assert widget.geometry().right() == avail.right()
    widget.dock_shortcut.activated.emit()
    app.processEvents()
    assert widget.is_collapsed()
    assert widget.geometry().right() == avail.right()
    widget.toggle_drawer()
    _settle(app)
    assert not widget.is_collapsed()

    # Floating mode: Left/Right placement still moves the box to that screen side
    widget._toggle_dock_mode()
    app.processEvents()
    assert cfg["dock"]["mode"] == "floating" and widget._layout_mode == "floating"
    widget.set_dock_side("left")
    assert widget.x() <= avail.left() + 20
    widget.set_dock_side("right")
    assert widget.geometry().right() >= avail.right() - 20
    widget._toggle_dock_mode()
    _settle(app)
    assert cfg["dock"]["mode"] == "edge" and widget._layout_mode == "edge"
    widget.close()


def test_collapsed_handle_alert_flash_and_heartbeat_colors(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    widget._on_crypto_status("LIVE", "Binance WS")
    assert widget.heartbeat_state() == "live" and widget.heartbeat_color() == "#3FB950"
    widget._on_crypto_status("RECONNECTING", "ws")
    assert widget.heartbeat_color() == "#D29922"
    widget._on_crypto_status("DELAYED", "rest")
    assert widget.heartbeat_state() == "delayed"
    widget._on_crypto_status("OFFLINE", "none")
    assert widget.heartbeat_color() == "#F85149"
    widget._on_crypto_status("LIVE", "Binance WS")

    widget.collapse_drawer(animated=False)
    app.processEvents()
    pump = AlertEvent(timestamp=_time.time(), coin="BTC", direction="pump", pct_change=2.0,
                      from_price=100.0, to_price=102.0, window_sec=60)
    widget._on_alert_event(pump)
    assert widget.edge_handle.flash == "pump"
    assert widget.edge_handle.current_color() == "#3FB950"
    assert widget._flash_timer.isActive() and widget._flash_timer.interval() == 2000
    widget._clear_handle_flash()
    assert widget.edge_handle.flash is None
    assert widget.edge_handle.current_color() == "#3FB950"  # back to live heartbeat

    dump = AlertEvent(timestamp=_time.time(), coin="ETH", direction="dump", pct_change=-2.0,
                      from_price=100.0, to_price=98.0, window_sec=60)
    widget._on_alert_event(dump)
    assert widget.edge_handle.flash == "dump"
    assert widget.edge_handle.current_color() == "#F85149"

    # Expanded drawer does not flash the (hidden) handle
    widget._clear_handle_flash()
    widget.expand_drawer(animated=False)
    widget._on_alert_event(pump)
    assert widget.edge_handle.flash is None
    widget.close()


def test_pin_open_pauses_autohide_and_is_distinct_from_always_on_top(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    assert widget.pin_open_btn.isCheckable()
    widget._schedule_autohide()
    assert widget._autohide_timer.isActive()
    widget.pin_open_btn.setChecked(True)
    assert cfg["dock"]["pinnedOpen"] is True
    assert not widget._autohide_timer.isActive()
    widget._schedule_autohide()
    assert not widget._autohide_timer.isActive()
    widget._on_autohide_timeout()
    assert not widget.is_collapsed()
    assert cfg["window"]["always_on_top"] is True  # unchanged by Pin Open

    widget.pin_open_btn.setChecked(False)
    assert cfg["dock"]["pinnedOpen"] is False
    widget._schedule_autohide()
    assert widget._autohide_timer.isActive()
    widget._on_autohide_timeout()
    app.processEvents()
    assert widget.is_collapsed()
    widget.close()


def test_typography_dimensions_padding_volume_and_targets_controls(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    dlg = SettingsDialog(widget)
    widget.set_dimensions(width=300, height=500)
    assert cfg["window"]["width"] == 300 and widget.width() == 300
    assert widget.geometry().right() == widget._screen_rect().right()
    widget.set_dimensions(width=100)
    assert cfg["window"]["width"] == 240
    dlg.refresh_size_ranges()
    assert dlg.width_slider.maximum() == 420

    widget.apply_typography(fontFamily="Consolas", fontSize=15, fontWeight=700, rowPadding=12)
    assert cfg["typography"]["fontFamily"] == "Consolas"
    assert cfg["typography"]["fontSize"] == 15 and cfg["typography"]["fontWeight"] == 700
    m = widget._crypto_rows["BTC"]["frame"].layout().contentsMargins()
    assert m.top() == 12 and m.bottom() == 12
    assert "Consolas" in widget._crypto_rows["BTC"]["price"].styleSheet()
    widget.apply_typography(fontSize=99)
    assert cfg["typography"]["fontSize"] == 18

    dlg.volume_slider.setValue(25)
    assert cfg["alerts"]["volume"] == 25 and engine.audio.volume == 25
    dlg.mute_check.setChecked(True)
    assert cfg["alerts"]["muted"] is True and engine.muted is True
    dlg.target_coin_combo.setCurrentText("ETH")
    dlg.target_above.setValue(5000.0)
    dlg.target_below.setValue(2500.0)
    dlg._save_target()
    assert cfg["alerts"]["price_targets"]["ETH"] == {"above": 5000.0, "below": 2500.0}
    assert engine.price_targets["ETH"]["above"] == 5000.0
    dlg._clear_target()
    assert "ETH" not in cfg["alerts"]["price_targets"]

    # interactive resize hit zones
    widget.set_dimensions(width=360)
    assert "l" in widget._resize_edges_at(QPoint(2, 200))  # right dock -> inner edge is left
    assert "b" in widget._resize_edges_at(QPoint(200, widget.height() - 2))
    widget.close()


import json


def test_per_panel_sizes_apply_and_persist(tmp_path: Path) -> None:
    app, cfg, engine, widget = _make_widget(tmp_path)
    dlg = SettingsDialog(widget)
    assert set(cfg["panel_sizes"]) == {"currencies", "fed", "bonds", "crypto"}

    # Edge sidebar: custom height is exact; custom width is capped to the drawer width
    dlg.panel_spins["crypto"][1].setValue(260)
    dlg.panel_spins["fed"][0].setValue(300)
    app.processEvents()
    assert cfg["panel_sizes"]["crypto"]["height"] == 260
    assert widget.zone4.minimumHeight() == 260 and widget.zone4.maximumHeight() == 260
    assert cfg["panel_sizes"]["fed"]["width"] == 300
    assert widget.zone2.maximumWidth() <= max(300, widget.zones_scroll.viewport().width())

    # Floating mode: custom width applies exactly
    widget._toggle_dock_mode()
    app.processEvents()
    assert not widget._is_edge_mode()
    assert widget.zone2.minimumWidth() == 300 and widget.zone2.maximumWidth() == 300
    dlg.panel_spins["bonds"][0].setValue(50)  # below minimum snaps to 180
    assert cfg["panel_sizes"]["bonds"]["width"] == 180
    assert widget.zone3.maximumWidth() == 180

    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved["panel_sizes"]["crypto"]["height"] == 260
    assert saved["panel_sizes"]["fed"]["width"] == 300
    assert saved["panel_sizes"]["bonds"]["width"] == 180

    dlg.reset_panels_btn.click()
    app.processEvents()
    assert all(v == {"width": 0, "height": 0} for v in cfg["panel_sizes"].values())
    assert widget.zone4.maximumHeight() == 16777215
    assert widget.zone2.maximumWidth() == 16777215
    assert dlg.panel_spins["fed"][0].value() == 0
    saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert saved["panel_sizes"]["crypto"] == {"width": 0, "height": 0}
    widget.close()
