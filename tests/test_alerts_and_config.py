"""Unit & stress tests for config recovery, rapid-move alerts, and WAV synthesis."""

from __future__ import annotations

import copy
import io
import json
import struct
import wave
from datetime import datetime
from pathlib import Path

import pytest

from alert_engine import (
    AudioPlayer,
    DEFAULT_CONFIG,
    RapidMoveAlertEngine,
    generate_chime_wav,
    load_config_safe,
)


def test_missing_config_creates_valid_default(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg, recovered = load_config_safe(cfg_path)
    assert not recovered
    assert cfg_path.exists()
    assert cfg["alerts"]["default_threshold_pct"] == 1.5
    assert "BTC" in cfg["crypto"]["selected_coins"]


def test_corrupt_config_recovers_and_backs_up(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{broken json!!!", encoding="utf-8")
    cfg, recovered = load_config_safe(cfg_path)
    assert recovered is True
    assert (tmp_path / "config.corrupt.bak").exists()
    assert cfg["window"]["opacity"] == DEFAULT_CONFIG["window"]["opacity"]
    # New file is valid JSON
    assert isinstance(json.loads(cfg_path.read_text(encoding="utf-8")), dict)


def test_invalid_types_and_bounds_clamped(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "window": {"opacity": 99.0, "width": 50, "height": 99999},
                "alerts": {"default_threshold_pct": -5, "cooldown_sec": 0},
                "crypto": {"selected_coins": []},
            }
        ),
        encoding="utf-8",
    )
    cfg, recovered = load_config_safe(cfg_path)
    assert recovered is False
    assert 0.35 <= cfg["window"]["opacity"] <= 1.0
    assert 240 <= cfg["window"]["width"] <= 420  # v2 edge-dock width bounds
    assert cfg["window"]["height"] <= 2160
    assert cfg["alerts"]["default_threshold_pct"] >= 0.1
    assert cfg["alerts"]["cooldown_sec"] >= 1
    assert len(cfg["crypto"]["selected_coins"]) >= 1


def test_wav_chime_generation_distinct_and_valid() -> None:
    pump_wav = generate_chime_wav("pump")
    dump_wav = generate_chime_wav("dump")
    assert pump_wav != dump_wav
    for raw in (pump_wav, dump_wav):
        assert raw[:4] == b"RIFF"
        with wave.open(io.BytesIO(raw), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getnframes() > 4000


def test_pump_and_dump_detection_and_cooldown_anti_spam() -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["alerts"]["default_threshold_pct"] = 1.5
    cfg["alerts"]["per_coin_thresholds"] = {"SOL": 2.0}
    cfg["alerts"]["rolling_window_sec"] = 60
    cfg["alerts"]["cooldown_sec"] = 30

    audio = AudioPlayer(enabled=True)
    engine = RapidMoveAlertEngine(cfg, audio_player=audio)

    # Normal move below threshold -> no alert
    assert engine.process_tick("DOGE", 0.100, now_ts=1000.0) is None
    assert engine.process_tick("DOGE", 0.101, now_ts=1005.0) is None

    # Rapid Pump >= +1.5%
    ev = engine.process_tick("DOGE", 0.102, now_ts=1010.0)
    assert ev is not None
    assert ev.direction == "pump"
    assert ev.pct_change >= 1.5
    assert len(audio.play_history) == 1

    # Rapid-tick spam burst inside 30s cooldown -> must NOT refire
    for i in range(1, 200):
        spam_ev = engine.process_tick("DOGE", 0.102 * (1.0 + 0.01 * i), now_ts=1010.0 + i * 0.1)
        assert spam_ev is None
    assert len(audio.play_history) == 1

    # After rolling window + cooldown, Rapid Dump triggers cleanly
    assert engine.process_tick("BNB", 500.0, now_ts=1050.0) is None
    ev2 = engine.process_tick("BNB", 485.0, now_ts=1055.0)
    assert ev2 is not None
    assert ev2.direction == "dump"
    assert ev2.pct_change <= -1.5

    # Per-coin threshold override (SOL requires 2.0%)
    assert engine.process_tick("SOL", 100.0, now_ts=2000.0) is None
    assert engine.process_tick("SOL", 101.6, now_ts=2005.0) is None  # < 2.0%
    ev3 = engine.process_tick("SOL", 102.2, now_ts=2008.0)
    assert ev3 is not None and ev3.coin == "SOL"


def test_volume_noise_filter_and_quiet_hours_and_mute() -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["alerts"]["volume_filter_enabled"] = True
    cfg["alerts"]["volume_spike_multiplier"] = 1.5
    cfg["alerts"]["quiet_hours_enabled"] = True
    cfg["alerts"]["quiet_start"] = "01:00"
    cfg["alerts"]["quiet_end"] = "07:00"
    cfg["alerts"]["per_coin_thresholds"] = {}

    audio = AudioPlayer(enabled=True)
    engine = RapidMoveAlertEngine(cfg, audio_player=audio)

    # Low volume wick should be filtered out
    engine.process_tick("ETH", 3000.0, volume=1000.0, now_ts=100.0)
    assert engine.process_tick("ETH", 3060.0, volume=900.0, now_ts=105.0) is None

    # High volume spike during quiet hours: event logged, audio suppressed
    ev = engine.process_tick(
        "ETH", 3070.0, volume=2500.0, now_ts=110.0, now_dt=datetime(2026, 12, 25, 3, 30)
    )
    assert ev is not None
    assert len(audio.play_history) == 0

    # Panic mute suppresses sound even outside quiet hours
    engine.set_muted(True)
    engine.process_tick("XRP", 1.0, volume=100.0, now_ts=200.0)
    ev2 = engine.process_tick(
        "XRP", 1.05, volume=500.0, now_ts=205.0, now_dt=datetime(2026, 12, 25, 14, 0)
    )
    assert ev2 is not None
    assert len(audio.play_history) == 0


def test_volume_filter_handles_binance_cumulative_24h_volume_and_wav_files() -> None:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["alerts"]["volume_filter_enabled"] = True
    cfg["alerts"]["volume_spike_multiplier"] = 1.5
    cfg["alerts"]["default_threshold_pct"] = 1.5
    cfg["alerts"]["per_coin_thresholds"] = {}

    audio = AudioPlayer(enabled=True)
    # Temp WAV files prepared for Windows SND_FILENAME | SND_ASYNC
    assert "pump" in audio._wav_files and audio._wav_files["pump"].exists()
    assert "dump" in audio._wav_files and audio._wav_files["dump"].exists()

    engine = RapidMoveAlertEngine(cfg, audio_player=audio)
    # Simulate Binance @ticker cumulative 24h quote volume (~$1.43B)
    engine.process_tick("BTC", 50000.0, volume=1_430_000_000.0, now_ts=100.0)
    engine.process_tick("BTC", 50050.0, volume=1_430_001_000.0, now_ts=102.0)  # delta = 1000
    engine.process_tick("BTC", 50100.0, volume=1_430_002_000.0, now_ts=104.0)  # delta = 1000
    # Low-delta wick (+2% move, only +800 delta < 1.5x avg) -> filtered
    assert engine.process_tick("BTC", 51000.0, volume=1_430_002_800.0, now_ts=106.0) is None
    # Real volume spike (+2.5% move, +5000 delta = 5x avg) -> fires!
    ev = engine.process_tick("BTC", 51300.0, volume=1_430_007_800.0, now_ts=108.0)
    assert ev is not None and ev.direction == "pump" and (ev.volume_ratio or 0) >= 1.5


# ======================= v2.0 tests =======================
from alert_engine import build_wav_bytes, export_config, import_config, normalize_config


def _peak(raw: bytes) -> int:
    with wave.open(io.BytesIO(raw), "rb") as wf:
        n = wf.getnframes()
        data = struct.unpack(f"<{n}h", wf.readframes(n))
    return max(abs(x) for x in data)


def test_v2_config_defaults_present(tmp_path: Path) -> None:
    cfg, _ = load_config_safe(tmp_path / "config.json")
    assert cfg["version"] == 2
    assert cfg["dock"] == {
        "mode": "edge", "dockSide": "right", "handleWidth": 8, "handleHeight": 140,
        "autoHide": True, "autoHideDelayMs": 600, "slideDurationMs": 180, "pinnedOpen": False,
    }
    assert cfg["window"]["width"] == 360 and cfg["window"]["height"] == 760
    assert cfg["typography"] == {"fontFamily": "Segoe UI", "fontSize": 11, "fontWeight": 500, "rowPadding": 5}
    assert cfg["alerts"]["volume"] == 80
    assert cfg["alerts"]["price_targets"] == {}
    assert cfg["crypto"]["watchlistOrder"] == ["BTC", "ETH", "SOL", "XRP", "BNB"]


def test_v2_config_clamps_and_is_backward_compatible_with_v1(tmp_path: Path) -> None:
    p = tmp_path / "config.json"
    # v1.0 config: no dock/typography, wide window, selected_coins order custom
    p.write_text(json.dumps({
        "version": 1,
        "window": {"width": 1060, "height": 680, "backgroundOpacity": 80},
        "crypto": {"selected_coins": ["SOL", "BTC", "ETH"]},
        "alerts": {"global_threshold_pct": 2.5, "window_sec": 90},
    }), encoding="utf-8")
    cfg, recovered = load_config_safe(p)
    assert recovered is False
    assert cfg["window"]["width"] == 420  # edge mode clamps to 240..420
    assert cfg["window"]["height"] == 680
    assert cfg["window"]["opacity"] == 0.8
    assert cfg["crypto"]["watchlistOrder"] == ["SOL", "BTC", "ETH"]
    assert cfg["crypto"]["selected_coins"] == ["SOL", "BTC", "ETH"]
    assert cfg["alerts"]["default_threshold_pct"] == 2.5
    assert cfg["alerts"]["rolling_window_sec"] == 90

    p.write_text(json.dumps({
        "dock": {"mode": "weird", "dockSide": "up", "handleWidth": 99, "handleHeight": 5,
                 "autoHideDelayMs": 1, "slideDurationMs": 9999},
        "typography": {"fontSize": 40, "fontWeight": 650, "rowPadding": 0},
        "alerts": {"volume": 250, "price_targets": {"btc": {"above": "100000", "below": -5}, "eth": "bad"}},
        "crypto": {"selected_coins": ["BTC", "ETH", "SOL"], "watchlistOrder": ["SOL", "BTC", "SOL"]},
    }), encoding="utf-8")
    cfg, _ = load_config_safe(p)
    assert cfg["dock"]["mode"] == "edge" and cfg["dock"]["dockSide"] == "right"
    assert cfg["dock"]["handleWidth"] == 16 and cfg["dock"]["handleHeight"] == 60
    assert cfg["dock"]["autoHideDelayMs"] == 150 and cfg["dock"]["slideDurationMs"] == 600
    assert cfg["typography"]["fontSize"] == 18 and cfg["typography"]["fontWeight"] == 600
    assert cfg["typography"]["rowPadding"] == 2
    assert cfg["alerts"]["volume"] == 100
    assert cfg["alerts"]["price_targets"] == {"BTC": {"above": 100000.0}}
    assert cfg["crypto"]["watchlistOrder"] == ["SOL", "BTC", "ETH"]

    p.write_text(json.dumps({"dock": {"mode": "floating"}, "window": {"width": 5000}}), encoding="utf-8")
    cfg, _ = load_config_safe(p)
    assert cfg["window"]["width"] == 1100


def test_export_and_import_config_roundtrip_and_validation(tmp_path: Path) -> None:
    cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
    cfg["crypto"]["watchlistOrder"] = ["ETH", "BTC", "SOL"]
    cfg["crypto"]["selected_coins"] = ["ETH", "BTC", "SOL"]
    cfg["alerts"]["volume"] = 42
    cfg["dock"]["dockSide"] = "left"
    dest = tmp_path / "backup" / "settings.json"
    export_config(cfg, dest)
    saved = json.loads(dest.read_text(encoding="utf-8"))
    assert saved["alerts"]["volume"] == 42 and saved["dock"]["dockSide"] == "left"

    target = tmp_path / "config.json"
    imported = import_config(dest, target)
    assert imported["crypto"]["watchlistOrder"] == ["ETH", "BTC", "SOL"]
    assert imported["alerts"]["volume"] == 42
    assert json.loads(target.read_text(encoding="utf-8"))["crypto"]["selected_coins"] == ["ETH", "BTC", "SOL"]

    bad = tmp_path / "bad.json"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(ValueError):
        import_config(bad, target)
    # existing config untouched after failed import
    assert json.loads(target.read_text(encoding="utf-8"))["alerts"]["volume"] == 42


def test_audio_volume_scales_wav_amplitude_and_silence() -> None:
    p0 = _peak(build_wav_bytes("pump", 0))
    p50 = _peak(build_wav_bytes("pump", 50))
    p100 = _peak(build_wav_bytes("pump", 100))
    assert p0 == 0
    assert 0 < p50 < p100
    assert abs(p50 / p100 - 0.5) < 0.02
    assert _peak(build_wav_bytes("dump", 50)) < _peak(build_wav_bytes("dump", 100))

    ap = AudioPlayer(enabled=True, volume=100)
    assert ap.play("pump") is True
    ap.set_volume(50)
    assert ap.play("dump") is True
    assert ap.volume == 50 and ap._wav_files["pump"].name == "chime_pump_v50.wav"
    assert abs(_peak(ap._wav_files["dump"].read_bytes()) / _peak(build_wav_bytes("dump", 100)) - 0.5) < 0.02
    ap.set_volume(0)
    assert ap.play("pump") is False
    ap.set_volume(80)
    ap.set_muted(True)
    assert ap.play("dump") is False
    assert len(ap.play_history) == 2  # only the two audible plays


def test_price_target_alerts_with_cooldown() -> None:
    cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
    cfg["alerts"]["price_targets"] = {"BTC": {"above": 100000.0, "below": 90000.0}}
    cfg["alerts"]["cooldown_sec"] = 30
    cfg["alerts"]["default_threshold_pct"] = 50.0  # keep rapid-move detector quiet
    cfg["alerts"]["per_coin_thresholds"] = {}
    audio = AudioPlayer(enabled=True)
    engine = RapidMoveAlertEngine(cfg, audio_player=audio)

    assert engine.process_tick("BTC", 99000.0, now_ts=100.0) is None
    assert engine.process_tick("BTC", 99900.0, now_ts=101.0) is None
    ev = engine.process_tick("BTC", 100050.0, now_ts=102.0)
    assert ev is not None and ev.direction == "pump" and ev.from_price == 100000.0
    assert audio.play_history[-1][0] == "pump"

    # stays above -> no refire; drop below 'below' inside cooldown -> suppressed
    assert engine.process_tick("BTC", 100500.0, now_ts=103.0) is None
    assert engine.process_tick("BTC", 95000.0, now_ts=110.0) is None
    assert engine.process_tick("BTC", 89900.0, now_ts=111.0) is None
    assert len(audio.play_history) == 1

    # after cooldown, crossing below fires dump
    assert engine.process_tick("BTC", 91000.0, now_ts=140.0) is None
    ev2 = engine.process_tick("BTC", 89000.0, now_ts=141.0)
    assert ev2 is not None and ev2.direction == "dump"
    assert audio.play_history[-1][0] == "dump"

    # coins without targets unaffected
    assert engine.process_tick("ETH", 3000.0, now_ts=200.0) is None
