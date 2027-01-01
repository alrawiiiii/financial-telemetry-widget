"""Tests for v1.1.0 alert bell volume scaling, speaker icon, Sound ON/OFF toggle, and single-zone focus modes."""

from __future__ import annotations

import io
import os
import struct
import time
import wave
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from alert_engine import AudioPlayer, RapidMoveAlertEngine, generate_chime_wav, load_config_safe
from ui_widget import TelemetryWidget
from volume_control import scale_wav_pcm


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    return app if isinstance(app, QApplication) else QApplication([])


def _wav_peak(wav_bytes: bytes) -> int:
    with wave.open(io.BytesIO(wav_bytes), 'rb') as wf:
        raw = wf.readframes(wf.getnframes())
    samples = struct.unpack(f'<{len(raw) // 2}h', raw)
    return max(abs(s) for s in samples) if samples else 0


def test_alert_bell_pump_dump_dispatch_and_default_config(tmp_path: Path) -> None:
    cfg, _ = load_config_safe(tmp_path / "config.json")
    assert cfg["alerts"]["muted"] is False
    assert cfg["alerts"]["volume"] == 80
    assert cfg["alerts"]["quiet_hours_enabled"] is False
    assert cfg["alerts"]["volume_filter_enabled"] is False

    player = AudioPlayer(enabled=True, volume=80)
    engine = RapidMoveAlertEngine(cfg, audio_player=player)
    t0 = 1700000000.0
    # Rapid pump on BTC (+1.5% > 1.0% threshold)
    engine.process_tick("BTC", 100000.0, 1000.0, now_ts=t0)
    ev_pump = engine.process_tick("BTC", 101500.0, 1200.0, now_ts=t0 + 10.0)
    assert ev_pump is not None and ev_pump.direction == 'pump'
    assert player.play_history[-1][0] == "pump"

    # Rapid dump on ETH (-2.0% > 1.2% threshold)
    engine.process_tick("ETH", 3500.0, 500.0, now_ts=t0)
    ev_dump = engine.process_tick("ETH", 3430.0, 600.0, now_ts=t0 + 10.0)
    assert ev_dump is not None and ev_dump.direction == 'dump'
    assert player.play_history[-1][0] == "dump"


def test_wav_amplitude_scaling_and_zero_volume() -> None:
    base = generate_chime_wav("pump")
    peak_100 = _wav_peak(scale_wav_pcm(base, 100))
    peak_50 = _wav_peak(scale_wav_pcm(base, 50))
    peak_0 = _wav_peak(scale_wav_pcm(base, 0))
    assert peak_100 > 5000
    assert peak_0 == 0
    ratio = peak_50 / peak_100
    assert 0.48 <= ratio <= 0.52

    ap = AudioPlayer(enabled=True, volume=0)
    assert ap.play("pump") is False
    ap.set_volume(60)
    assert ap.play("pump") is True
    assert _wav_peak(ap.get_wav('pump')) > 0


def test_speaker_control_mute_toggle_wheel_persistence_and_footer_sync(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    w = TelemetryWidget(cfg, cfg_path, engine)
    w.show()
    app.processEvents()

    # Initial state: ON, 80%
    assert w.speaker_ctrl.is_muted() is False
    assert w.speaker_ctrl.volume() == 80
    assert "Sound: ON" in w.sound_footer_btn.text()

    # Ctrl+Shift+M toggle twice -> muted, then back ON
    w.toggle_sound()
    assert w.speaker_ctrl.is_muted() is True
    assert engine.muted is True
    assert "Sound: OFF" in w.sound_footer_btn.text()
    w.toggle_sound()
    assert w.speaker_ctrl.is_muted() is False
    assert engine.muted is False
    assert "Sound: ON" in w.sound_footer_btn.text()

    # Click footer button -> mutes and syncs
    w.sound_footer_btn.click()
    assert w.speaker_ctrl.is_muted() is True
    assert cfg["alerts"]["muted"] is True
    w.sound_footer_btn.click()
    assert w.speaker_ctrl.is_muted() is False

    # Mouse wheel over speaker button changes volume in 5% steps and persists
    wheel_up = QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    w.speaker_ctrl.speaker_btn.wheelEvent(wheel_up)
    assert w.speaker_ctrl.volume() == 85
    assert engine.get_volume() == 85
    wheel_dn = QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    w.speaker_ctrl.speaker_btn.wheelEvent(wheel_dn)
    assert w.speaker_ctrl.volume() == 80

    w.speaker_ctrl.set_volume(45)
    reloaded, _ = load_config_safe(cfg_path)
    assert reloaded["alerts"]["volume"] == 45

    # Test +/- plays at current volume
    prev_len = len(engine.audio.play_history)
    w._test_alert_sound("pump")
    assert len(engine.audio.play_history) == prev_len + 1
    assert engine.audio.play_history[-1][0] == "pump"
    assert engine.audio.get_volume() == 45

    w.edge_dock.cleanup()
    w.close()


def test_single_zone_modes_fill_area_resize_dblclick_esc_and_font_scale(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    w = TelemetryWidget(cfg, cfg_path, engine)
    w.show()
    app.processEvents()

    zone_cases = [
        ("Currencies", w.zone1, w.zone1_title),
        ("Fed Rate", w.zone2, w.zone2_title),
        ("US Bonds", w.zone3, w.zone3_title),
        ("Crypto", w.zone4, w.zone4_title),
    ]
    all_zones = (w.zone1, w.zone2, w.zone3, w.zone4)

    for name, zone, _title in zone_cases:
        w._apply_profile(name)
        w.resize(360, 250)
        app.processEvents()
        for z in all_zones:
            assert z.isVisible() is (z is zone)
        # Borderless edge-to-edge styling in single-zone mode
        assert zone.objectName() == "SingleZoneFlat"
        # Zone geometry fills grid_container content area
        grid_rect = w.grid_container.rect()
        assert abs(zone.width() - grid_rect.width()) <= 4
        assert abs(zone.height() - grid_rect.height()) <= 4
        # Small size keeps scale at 1.0
        assert w.current_font_scale() == 1.0

        # Enlarge window -> zone resizes to fill & font scale increases (clamped <= 2.2)
        w.resize(840, 580)
        app.processEvents()
        grid_rect_big = w.grid_container.rect()
        assert abs(zone.width() - grid_rect_big.width()) <= 4
        assert abs(zone.height() - grid_rect_big.height()) <= 4
        assert 1.3 <= w.current_font_scale() <= 2.2

        # Persisted in config
        reloaded, _ = load_config_safe(cfg_path)
        assert reloaded["window"]["profile"] == name

    # Double-click zone title toggles single-zone <-> Full 4-Zone and syncs dropdown
    w._apply_profile("Full 4-Zone")
    app.processEvents()
    assert w.zone2.objectName() == "ZoneCard"
    assert w.current_font_scale() == 1.0
    dbl = QMouseEvent(
        QEvent.Type.MouseButtonDblClick, QPointF(5, 5), QPointF(5, 5),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )
    w.eventFilter(w.zone2_title, dbl)
    assert w.profile_combo.currentText() == "Fed Rate"
    assert w.zone2.isVisible() is True and w.zone1.isVisible() is False

    # Esc returns to Full 4-Zone and restores card styling
    w._exit_single_zone_mode()
    assert w.profile_combo.currentText() == "Full 4-Zone"
    assert w.zone2.objectName() == "ZoneCard"
    assert all(z.isVisible() for z in all_zones)

    # Single-zone works cleanly while edge-docked
    w.edge_dock.set_enabled(True, side="right")
    w._apply_profile("Fed Rate")
    w.resize(360, 260)
    app.processEvents()
    assert w.edge_dock.is_enabled() is True
    assert w.zone2.isVisible() is True

    w.edge_dock.cleanup()
    w.close()


def test_single_zone_crypto_preserves_colors_and_stretches_chart(tmp_path: Path) -> None:
    from data_feeds import CryptoTick

    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    w = TelemetryWidget(cfg, cfg_path, engine)
    w.show()
    now = time.time()
    w._queue_crypto_tick(CryptoTick("BTC", "BTCUSDT", 96746.50, 2.40, 15000000.0, now))
    w._queue_crypto_tick(CryptoTick("SOL", "SOLUSDT", 198.40, -1.12, 5000000.0, now))
    w._flush_crypto_ticks()
    app.processEvents()

    w._apply_profile("Crypto")
    w.resize(760, 520)
    app.processEvents()

    btc_chg_qss = w._crypto_rows["BTC"]["chg"].styleSheet()
    sol_chg_qss = w._crypto_rows["SOL"]["chg"].styleSheet()
    assert "#3FB950" in btc_chg_qss, f"Expected green on BTC pump, got: {btc_chg_qss}"
    assert "#F85149" in sol_chg_qss, f"Expected red on SOL drop, got: {sol_chg_qss}"
    # BTC history panel should stretch vertically to fill remaining space (no empty band)
    assert w.btc_history_panel.height() >= 130
    w.edge_dock.cleanup()
    w.close()


def test_touchpad_wheel_accumulation_and_zero_volume_sync_and_hotkey_debounce(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    w = TelemetryWidget(cfg, cfg_path, engine)
    w.show()
    app.processEvents()

    # 1. Precision touchpad: four small 30-unit wheel events = 120 units -> exactly one +5% step (80 -> 85)
    for _ in range(4):
        ev = QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, 30),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        )
        w.speaker_ctrl.speaker_btn.wheelEvent(ev)
    assert w.speaker_ctrl.volume() == 85

    # 2. Volume 0% shows muted/OFF state on both speaker button and footer
    w.speaker_ctrl.set_volume(0)
    app.processEvents()
    assert w.speaker_ctrl.speaker_btn.isChecked() is True
    assert "Sound: OFF" in w.sound_footer_btn.text()

    # 3. Hotkey 250ms debounce prevents Windows double-toggle
    w.speaker_ctrl.set_volume(80)
    w.speaker_ctrl.set_muted(False)
    w._last_hotkey_toggle_ts = 0.0
    w._toggle_sound_hotkey()  # mutes
    w._toggle_sound_hotkey()  # within 250ms -> ignored
    assert w.speaker_ctrl.is_muted() is True
    w.edge_dock.cleanup()
    w.close()


def test_single_zone_crypto_1060x680_shows_all_5_coins_no_scroll_and_min_size_fits(tmp_path: Path) -> None:
    from data_feeds import CryptoTick

    app = _ensure_qapp()
    cfg_path = tmp_path / "config.json"
    cfg, _ = load_config_safe(cfg_path)
    engine = RapidMoveAlertEngine(cfg)
    w = TelemetryWidget(cfg, cfg_path, engine)
    w.show()
    now = time.time()
    for c, p in [("BTC", 96746.5), ("ETH", 3420.5), ("SOL", 198.4), ("XRP", 2.42), ("BNB", 712.8)]:
        w._queue_crypto_tick(CryptoTick(c, f"{c}USDT", p, 1.5, 1e6, now))
    w._flush_crypto_ticks()

    # Single-zone Crypto at 1060x680 -> all 5 coins visible, zero scrollbar, chart takes leftover space
    w._apply_profile("Crypto")
    w.resize(1060, 680)
    app.processEvents()
    assert w.crypto_scroll.verticalScrollBar().maximum() == 0
    assert w.btc_history_panel.height() >= 110

    # Minimum size (320x230) fits all 4 single zones cleanly
    for name in ("Currencies", "Fed Rate", "US Bonds", "Crypto"):
        w._apply_profile(name)
        w.resize(320, 230)
        app.processEvents()
        assert w.width() == 320 and w.height() == 230
        assert w.profile_combo.width() >= 98
        assert w.dock_btn.isVisible() is False

    w.edge_dock.cleanup()
    w.close()
