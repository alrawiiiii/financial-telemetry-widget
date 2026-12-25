"""Headless Qt UI, multi-monitor clamping, rapid-tick batching, and screenshot tests."""

from __future__ import annotations

import copy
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
    preview_path = Path("/workspace/designer/telemetry-widget/widget_preview.png")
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
