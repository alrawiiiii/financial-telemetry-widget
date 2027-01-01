"""Rapid-move crypto alert engine with built-in WAV chime synthesis."""

from __future__ import annotations

import copy
import io
import json
import logging
import math
import os
import shutil
import struct
import sys
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger("telemetry.alerts")

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 1,
    "window": {
        "x": 80,
        "y": 60,
        "width": 1060,
        "height": 680,
        "opacity": 0.94,
        "always_on_top": True,
        "compact_strip": False,
        "ghost_mode": False,
        "snap_corner": "top-right",
        "profile": "Full 4-Zone",
    },
    "ui": {
        "tick_batch_ms": 150,
        "show_gold": True,
        "show_funding_rate": True,
        "show_macro_banner": True,
    },
    "crypto": {
        "selected_coins": ["BTC", "ETH", "SOL", "XRP", "BNB"],
        "available_coins": [
            "BTC", "ETH", "SOL", "XRP", "BNB", "DOGE",
            "ADA", "AVAX", "LINK", "SUI", "TON", "ARB", "OP", "LTC",
        ],
        "ws_reconnect_base_sec": 1.5,
        "ws_reconnect_max_sec": 30.0,
        "rest_poll_sec": 5.0,
    },
    "alerts": {
        "muted": False,
        "volume": 80,
        "default_threshold_pct": 1.5,
        "rolling_window_sec": 60,
        "cooldown_sec": 30,
        "volume_filter_enabled": False,
        "volume_spike_multiplier": 1.5,
        "quiet_hours_enabled": False,
        "quiet_start": "01:00",
        "quiet_end": "07:00",
        "per_coin_thresholds": {"BTC": 1.0, "ETH": 1.2},
    },
    "edge_dock": {
        "enabled": False,
        "side": "right",
        "auto_hide_delay_ms": 650,
        "handle_width": 10,
        "handle_height": 140,
        "slide_duration_ms": 160,
    },
    "polling": {
        "fx_interval_sec": 30,
        "fed_interval_sec": 300,
        "bonds_interval_sec": 120,
        "funding_interval_sec": 60,
        "btc_history_interval_sec": 180,
        "http_timeout_sec": 8,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge override into a copy of base, validating types."""
    result = copy.deepcopy(base)
    if not isinstance(override, dict):
        return result
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        elif key in result:
            expected_type = type(result[key])
            # Allow int for float fields
            if expected_type is float and isinstance(val, (int, float)) and not isinstance(val, bool):
                result[key] = float(val)
            elif expected_type is int and isinstance(val, int) and not isinstance(val, bool):
                result[key] = val
            elif isinstance(val, expected_type):
                result[key] = copy.deepcopy(val)
        else:
            result[key] = copy.deepcopy(val)
    return result


def load_config_safe(config_path: Path) -> Tuple[Dict[str, Any], bool]:
    """Load config.json safely. Returns (config_dict, recovered_from_error)."""
    recovered = False
    if not config_path.exists():
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        save_config_safe(config_path, cfg)
        return cfg, False
    try:
        raw = config_path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Config root is not a JSON object")
        cfg = _deep_merge(DEFAULT_CONFIG, parsed)
        # Clamp critical numeric bounds
        cfg["window"]["opacity"] = max(0.35, min(1.0, float(cfg["window"]["opacity"])))
        is_single_zone = str(cfg["window"].get("profile", "Full 4-Zone")) in {"Currencies", "Fed Rate", "US Bonds", "Crypto", "Crypto Scalping"}
        min_w = 320 if is_single_zone else 620
        min_h = 230 if is_single_zone else 420
        cfg["window"]["width"] = max(min_w, min(3840, int(cfg["window"]["width"])))
        cfg["window"]["height"] = max(min_h, min(2160, int(cfg["window"]["height"])))
        cfg["ui"]["tick_batch_ms"] = max(50, min(1000, int(cfg["ui"]["tick_batch_ms"])))
        cfg["alerts"]["default_threshold_pct"] = max(0.1, min(50.0, float(cfg["alerts"]["default_threshold_pct"])))
        cfg["alerts"]["rolling_window_sec"] = max(5, min(3600, int(cfg["alerts"]["rolling_window_sec"])))
        cfg["alerts"]["cooldown_sec"] = max(1, min(3600, int(cfg["alerts"]["cooldown_sec"])))
        cfg["alerts"]["volume"] = max(0, min(100, int(cfg["alerts"].get("volume", 80))))
        if not cfg["crypto"]["selected_coins"]:
            cfg["crypto"]["selected_coins"] = ["BTC", "ETH"]
        return cfg, False
    except Exception as exc:
        logger.warning("Corrupt config.json (%s); backing up and resetting to safe defaults.", exc)
        recovered = True
        try:
            backup = config_path.with_suffix(".corrupt.bak")
            shutil.copy2(config_path, backup)
        except Exception:
            pass
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        save_config_safe(config_path, cfg)
        return cfg, recovered


def save_config_safe(config_path: Path, config: Dict[str, Any]) -> None:
    """Atomically save config.json."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, config_path)


def generate_chime_wav(direction: str, sample_rate: int = 22050) -> bytes:
    """Generate a clean PCM WAV double-chime in memory with smooth ADSR envelope.

    direction == 'pump': ascending double-chime (660 Hz -> 990 Hz)
    direction == 'dump': descending double-tone (740 Hz -> 440 Hz)
    """
    notes = [(660.0, 0.13), (990.0, 0.19)] if direction == "pump" else [(740.0, 0.14), (440.0, 0.21)]
    gap_sec = 0.045
    samples: List[int] = []
    max_amp = 0.42 * 32767

    for idx, (freq, dur) in enumerate(notes):
        n_frames = int(sample_rate * dur)
        attack = max(1, int(sample_rate * 0.012))
        release = max(1, int(sample_rate * 0.045))
        for i in range(n_frames):
            t = i / sample_rate
            if i < attack:
                env = i / attack
            elif i > n_frames - release:
                env = max(0.0, (n_frames - i) / release)
            else:
                env = 1.0
            # Fundamental + gentle 2nd harmonic for pleasant bell tone
            val = 0.82 * math.sin(2.0 * math.pi * freq * t) + 0.18 * math.sin(4.0 * math.pi * freq * t)
            sample = int(max(-32767, min(32767, val * env * max_amp)))
            samples.append(sample)
        if idx < len(notes) - 1:
            samples.extend([0] * int(sample_rate * gap_sec))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


class AudioPlayer:
    """Cross-platform non-blocking audio player for generated WAV chimes with volume scaling."""

    def __init__(self, enabled: bool = True, volume: int = 80) -> None:
        from volume_control import clamp_volume, scale_wav_pcm

        self.enabled = enabled
        self._scale_wav_pcm = scale_wav_pcm
        self._clamp_volume = clamp_volume
        self._volume = clamp_volume(volume)
        self._base_pump_wav = generate_chime_wav("pump")
        self._base_dump_wav = generate_chime_wav("dump")
        self._pump_wav = scale_wav_pcm(self._base_pump_wav, self._volume)
        self._dump_wav = scale_wav_pcm(self._base_dump_wav, self._volume)
        self.play_history: List[Tuple[str, float]] = []
        self._wav_files: Dict[str, Path] = {}
        self._prepare_wav_files()

    def get_volume(self) -> int:
        return self._volume

    def set_volume(self, volume: int) -> None:
        v = self._clamp_volume(volume)
        if v == self._volume:
            return
        self._volume = v
        self._pump_wav = self._scale_wav_pcm(self._base_pump_wav, self._volume)
        self._dump_wav = self._scale_wav_pcm(self._base_dump_wav, self._volume)
        self._prepare_wav_files()

    def _prepare_wav_files(self) -> None:
        import tempfile
        tmp_dir = Path(tempfile.gettempdir()) / "financial_telemetry_audio"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            for name, data in (("pump", self._pump_wav), ("dump", self._dump_wav)):
                fpath = tmp_dir / f"chime_{name}.wav"
                fpath.write_bytes(data)
                self._wav_files[name] = fpath
        except Exception as exc:
            logger.warning("Could not write temp WAV files: %s", exc)

    def get_wav(self, direction: str) -> bytes:
        return self._pump_wav if direction == "pump" else self._dump_wav

    def play(self, direction: str) -> bool:
        """Play pump or dump chime asynchronously without blocking UI."""
        if not self.enabled or self._volume <= 0:
            return False
        key = "pump" if direction == "pump" else "dump"
        self.play_history.append((key, time.time()))
        if sys.platform.startswith("win"):
            try:
                import winsound  # type: ignore

                fpath = self._wav_files.get(key)
                if fpath and fpath.exists():
                    # SND_FILENAME | SND_ASYNC is valid on Windows (unlike SND_MEMORY | SND_ASYNC)
                    winsound.PlaySound(str(fpath), winsound.SND_FILENAME | winsound.SND_ASYNC)
                    return True
                # Fallback: play from memory on a daemon thread
                wav_bytes = self.get_wav(key)
                threading.Thread(
                    target=winsound.PlaySound,
                    args=(wav_bytes, winsound.SND_MEMORY),
                    daemon=True,
                ).start()
                return True
            except Exception as exc:
                logger.warning("winsound playback failed: %s", exc)
                return False
        # On Linux/macOS (dev/test environments), succeed silently without crashing
        return True


@dataclass
class AlertEvent:
    timestamp: float
    coin: str
    direction: str  # "pump" or "dump"
    pct_change: float
    from_price: float
    to_price: float
    window_sec: int
    volume_ratio: Optional[float] = None

    @property
    def time_str(self) -> str:
        return datetime.fromtimestamp(self.timestamp).strftime("%H:%M:%S")

    @property
    def label(self) -> str:
        return "RAPID PUMP" if self.direction == "pump" else "RAPID DUMP"


@dataclass
class _PricePoint:
    ts: float
    price: float
    volume: float
    vol_delta: float = 0.0


class RapidMoveAlertEngine:
    """Tracks rolling price/volume windows and fires rate-limited surge/drop alerts."""

    def __init__(
        self,
        config: Dict[str, Any],
        audio_player: Optional[AudioPlayer] = None,
        on_alert: Optional[Callable[[AlertEvent], None]] = None,
        max_log_entries: int = 100,
    ) -> None:
        self._lock = threading.RLock()
        init_vol = int(config.get("alerts", {}).get("volume", 80))
        self.audio = audio_player or AudioPlayer(enabled=True, volume=init_vol)
        if audio_player is not None:
            self.audio.set_volume(init_vol)
        self.on_alert = on_alert
        self._windows: Dict[str, Deque[_PricePoint]] = {}
        self._last_alert_ts: Dict[str, float] = {}
        self._alert_log: Deque[AlertEvent] = deque(maxlen=max_log_entries)
        self.update_settings(config.get("alerts", DEFAULT_CONFIG["alerts"]))

    def update_settings(self, alerts_cfg: Dict[str, Any]) -> None:
        with self._lock:
            self.muted: bool = bool(alerts_cfg.get("muted", False))
            self.default_threshold_pct: float = max(0.1, float(alerts_cfg.get("default_threshold_pct", 1.5)))
            self.rolling_window_sec: int = max(5, int(alerts_cfg.get("rolling_window_sec", 60)))
            self.cooldown_sec: int = max(1, int(alerts_cfg.get("cooldown_sec", 30)))
            self.volume_filter_enabled: bool = bool(alerts_cfg.get("volume_filter_enabled", False))
            self.volume_spike_multiplier: float = max(1.0, float(alerts_cfg.get("volume_spike_multiplier", 1.5)))
            self.quiet_hours_enabled: bool = bool(alerts_cfg.get("quiet_hours_enabled", False))
            self.quiet_start: str = str(alerts_cfg.get("quiet_start", "01:00"))
            self.quiet_end: str = str(alerts_cfg.get("quiet_end", "07:00"))
            raw_map = alerts_cfg.get("per_coin_thresholds", {})
            self.per_coin_thresholds: Dict[str, float] = {}
            if isinstance(raw_map, dict):
                for k, v in raw_map.items():
                    try:
                        self.per_coin_thresholds[str(k).upper()] = max(0.1, float(v))
                    except (TypeError, ValueError):
                        continue

    def get_threshold(self, coin: str) -> float:
        return self.per_coin_thresholds.get(coin.upper(), self.default_threshold_pct)

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self.muted = bool(muted)

    def set_volume(self, volume: int) -> None:
        with self._lock:
            self.audio.set_volume(volume)

    def get_volume(self) -> int:
        return self.audio.get_volume()

    def is_quiet_hours(self, now_dt: Optional[datetime] = None) -> bool:
        if not self.quiet_hours_enabled:
            return False
        now = now_dt or datetime.now()
        try:
            sh, sm = [int(x) for x in self.quiet_start.split(":")]
            eh, em = [int(x) for x in self.quiet_end.split(":")]
        except Exception:
            return False
        cur_m = now.hour * 60 + now.minute
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            return start_m <= cur_m < end_m
        # Overnight range, e.g. 23:00 -> 07:00
        return cur_m >= start_m or cur_m < end_m

    def process_tick(
        self,
        coin: str,
        price: float,
        volume: float = 0.0,
        now_ts: Optional[float] = None,
        now_dt: Optional[datetime] = None,
    ) -> Optional[AlertEvent]:
        """Ingest a live price tick; returns AlertEvent if threshold is breached."""
        if price <= 0 or math.isnan(price) or math.isinf(price):
            return None
        ts = float(now_ts if now_ts is not None else time.time())
        sym = coin.upper()

        with self._lock:
            buf = self._windows.setdefault(sym, deque())
            raw_vol = max(0.0, float(volume))
            if buf:
                prev_raw = buf[-1].volume
                # Handle both cumulative 24h volumes (Binance @ticker q) and per-tick volumes
                if raw_vol >= prev_raw and prev_raw > 0 and (raw_vol - prev_raw) < prev_raw * 0.5:
                    delta_vol = raw_vol - prev_raw
                else:
                    delta_vol = raw_vol
            else:
                delta_vol = raw_vol
            buf.append(_PricePoint(ts=ts, price=price, volume=raw_vol, vol_delta=delta_vol))

            # Evict points older than rolling window
            cutoff = ts - self.rolling_window_sec
            while len(buf) > 1 and buf[0].ts < cutoff:
                buf.popleft()

            if len(buf) < 2:
                return None

            # Compare against oldest point in rolling window (and extremes inside window)
            min_pt = min(buf, key=lambda p: p.price)
            max_pt = max(buf, key=lambda p: p.price)
            threshold = self.get_threshold(sym)

            pump_pct = ((price - min_pt.price) / min_pt.price) * 100.0 if min_pt.price > 0 else 0.0
            dump_pct = ((price - max_pt.price) / max_pt.price) * 100.0 if max_pt.price > 0 else 0.0

            direction: Optional[str] = None
            pct_change = 0.0
            ref_price = price
            if pump_pct >= threshold and min_pt.ts <= ts:
                direction = "pump"
                pct_change = pump_pct
                ref_price = min_pt.price
            elif dump_pct <= -threshold and max_pt.ts <= ts:
                direction = "dump"
                pct_change = dump_pct
                ref_price = max_pt.price
            else:
                return None

            # Cooldown check to prevent rapid-tick alert spam
            last_ts = self._last_alert_ts.get(sym, -1e18)
            if (ts - last_ts) < self.cooldown_sec:
                return None

            # Optional volume-spike noise filter (uses per-tick volume delta)
            vol_ratio: Optional[float] = None
            if self.volume_filter_enabled:
                pts = list(buf)
                # Skip first point when cumulative 24h volume makes pts[0].vol_delta huge
                prior = pts[1:-1] if len(pts) >= 3 and pts[0].vol_delta > pts[1].vol_delta * 10 else pts[:-1]
                deltas = [p.vol_delta for p in prior if p.vol_delta > 0]
                cur_delta = pts[-1].vol_delta
                if deltas:
                    avg_delta = sum(deltas) / len(deltas)
                    vol_ratio = (cur_delta / avg_delta) if avg_delta > 0 else 0.0
                    if vol_ratio < self.volume_spike_multiplier:
                        return None

            self._last_alert_ts[sym] = ts
            # Reset baseline window after alert so the same move doesn't immediately refire
            buf.clear()
            buf.append(_PricePoint(ts=ts, price=price, volume=raw_vol, vol_delta=delta_vol))

            event = AlertEvent(
                timestamp=ts,
                coin=sym,
                direction=direction,
                pct_change=round(pct_change, 2),
                from_price=ref_price,
                to_price=price,
                window_sec=self.rolling_window_sec,
                volume_ratio=round(vol_ratio, 2) if vol_ratio is not None else None,
            )
            self._alert_log.appendleft(event)

        if not self.muted and not self.is_quiet_hours(now_dt):
            self.audio.play(direction)

        if self.on_alert:
            try:
                self.on_alert(event)
            except Exception as exc:
                logger.exception("on_alert callback error: %s", exc)
        return event

    def test_sound(self, direction: str = "pump") -> bool:
        """Play a test sound regardless of quiet hours (respects audio device only)."""
        return self.audio.play(direction)

    def get_alert_log(self, limit: int = 30) -> List[AlertEvent]:
        with self._lock:
            return list(self._alert_log)[:limit]

    def clear_state(self) -> None:
        with self._lock:
            self._windows.clear()
            self._last_alert_ts.clear()
