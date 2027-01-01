"""Unit & stress tests for config recovery, rapid-move alerts, and WAV synthesis."""

from __future__ import annotations

import copy
import io
import json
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
    assert cfg["window"]["width"] >= 620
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
