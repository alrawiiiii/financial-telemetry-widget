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
    "version": 2,
    "window": {
        "x": 80,
        "y": 60,
        "width": 360,
        "height": 760,
        "opacity": 0.94,
        "always_on_top": True,
        "compact_strip": False,
        "ghost_mode": False,
        "snap_corner": "top-right",
        "profile": "Full 4-Zone",
    },
    "dock": {
        "mode": "edge",
        "dockSide": "right",
        "handleWidth": 8,
        "handleHeight": 140,
        "autoHide": True,
        "autoHideDelayMs": 600,
        "slideDurationMs": 180,
        "pinnedOpen": False,
    },
    "typography": {
        "fontFamily": "Segoe UI",
        "fontSize": 11,
        "fontWeight": 500,
        "rowPadding": 5,
    },
    "panel_sizes": {
        "currencies": {"width": 0, "height": 0},
        "fed": {"width": 0, "height": 0},
        "bonds": {"width": 0, "height": 0},
        "crypto": {"width": 0, "height": 0},
    },
    "ui": {
        "tick_batch_ms": 150,
        "show_gold": True,
        "show_funding_rate": True,
        "show_macro_banner": True,
    },
    "crypto": {
        "selected_coins": ["BTC", "ETH", "SOL", "XRP", "BNB"],
        "watchlistOrder": ["BTC", "ETH", "SOL", "XRP", "BNB"],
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
        "price_targets": {},
    },
    "polling": {
        "fx_interval_sec": 30,
        "fed_interval_sec": 300,
        "bonds_interval_sec": 120,
        "funding_interval_sec": 60,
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



def _num(val: Any, default: float) -> float:
    try:
        if isinstance(val, bool):
            return float(default)
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return float(default)
        return f
    except (TypeError, ValueError):
        return float(default)


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    return int(max(lo, min(hi, round(_num(val, default)))))


def _as_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
    return default


def _coin_list(val: Any) -> List[str]:
    out: List[str] = []
    if isinstance(val, (list, tuple)):
        for c in val:
            if isinstance(c, str):
                sym = c.strip().upper().replace("USDT", "") if c.strip().upper().endswith("USDT") and len(c.strip()) > 4 else c.strip().upper()
                if sym and sym not in out:
                    out.append(sym)
    return out


FONT_FAMILIES = ["Segoe UI", "Consolas", "Cascadia Code", "JetBrains Mono", "Arial"]


def normalize_config(cfg: Dict[str, Any], raw: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Validate & clamp every v2.0 setting in place (safe for v1.0 configs)."""
    raw = raw if isinstance(raw, dict) else {}
    raw_win = raw.get("window") if isinstance(raw.get("window"), dict) else {}
    raw_alerts = raw.get("alerts") if isinstance(raw.get("alerts"), dict) else {}
    raw_crypto = raw.get("crypto") if isinstance(raw.get("crypto"), dict) else {}

    for section in ("window", "dock", "typography", "panel_sizes", "ui", "crypto", "alerts", "polling"):
        if not isinstance(cfg.get(section), dict):
            cfg[section] = copy.deepcopy(DEFAULT_CONFIG[section])

    # ---- dock ----
    dock = cfg["dock"]
    dd = DEFAULT_CONFIG["dock"]
    mode = str(dock.get("mode", "edge")).strip().lower()
    dock["mode"] = mode if mode in ("edge", "floating") else "edge"
    side = str(dock.get("dockSide", "right")).strip().lower()
    dock["dockSide"] = side if side in ("left", "right") else "right"
    dock["handleWidth"] = _clamp_int(dock.get("handleWidth"), 6, 16, 8)
    dock["handleHeight"] = _clamp_int(dock.get("handleHeight"), 60, 400, 140)
    dock["autoHide"] = _as_bool(dock.get("autoHide"), True)
    dock["autoHideDelayMs"] = _clamp_int(dock.get("autoHideDelayMs"), 150, 5000, 600)
    dock["slideDurationMs"] = _clamp_int(dock.get("slideDurationMs"), 0, 600, 180)
    dock["pinnedOpen"] = _as_bool(dock.get("pinnedOpen"), False)

    # ---- window ----
    win = cfg["window"]
    if "backgroundOpacity" in raw_win and "opacity" not in raw_win:
        win["opacity"] = raw_win["backgroundOpacity"]
    op = _num(win.get("opacity"), 0.94)
    if op > 1.0:  # accept 40..100 percentage form
        op = op / 100.0
    win["opacity"] = round(max(0.35, min(1.0, op)), 3)
    win.pop("backgroundOpacity", None)
    win["always_on_top"] = _as_bool(win.get("always_on_top"), True)
    w = _num(win.get("width"), 360)
    h = _num(win.get("height"), 760)
    if dock["mode"] == "edge":
        win["width"] = int(max(240, min(420, round(w))))
    else:
        # Floating: widths narrower than 880 (e.g. carried over from Edge mode) reset to 980
        fw = int(round(w))
        win["width"] = fw if 880 <= fw <= 1100 else (1100 if fw > 1100 else 980)
    win["height"] = int(max(300, min(2160, round(h))))
    win["x"] = int(_num(win.get("x"), 80))
    win["y"] = int(_num(win.get("y"), 60))

    # ---- typography ----
    typo = cfg["typography"]
    fam = str(typo.get("fontFamily", "Segoe UI")).strip() or "Segoe UI"
    typo["fontFamily"] = fam[:64]
    typo["fontSize"] = _clamp_int(typo.get("fontSize"), 8, 18, 11)
    fw = _clamp_int(typo.get("fontWeight"), 400, 700, 500)
    typo["fontWeight"] = int(round(fw / 100.0) * 100)
    typo["rowPadding"] = _clamp_int(typo.get("rowPadding"), 2, 14, 5)

    # ---- crypto watchlist order (selected_coins mirrors watchlistOrder) ----
    crypto = cfg["crypto"]
    selected = _coin_list(crypto.get("selected_coins"))
    order = _coin_list(crypto.get("watchlistOrder"))
    if raw and "watchlistOrder" not in raw_crypto and "selected_coins" in raw_crypto:
        # v1.0 config: the saved selected_coins sequence is the user's order
        order = list(selected)
    if "watchlistOrder" in raw_crypto and "selected_coins" not in raw_crypto:
        selected = list(order)
    if not selected and not order:
        selected = ["BTC", "ETH"]
    membership = selected if selected else list(order)
    merged = [c for c in order if c in membership] + [c for c in membership if c not in order]
    if not merged:
        merged = ["BTC", "ETH"]
    crypto["watchlistOrder"] = list(merged)
    crypto["selected_coins"] = list(merged)
    avail = _coin_list(crypto.get("available_coins")) or list(DEFAULT_CONFIG["crypto"]["available_coins"])
    crypto["available_coins"] = list(dict.fromkeys(avail + merged))

    # ---- per-panel sizes (0 = auto) ----
    panels = cfg["panel_sizes"]
    for zone in ("currencies", "fed", "bonds", "crypto"):
        entry = panels.get(zone)
        if not isinstance(entry, dict):
            entry = {}
        w = _num(entry.get("width"), 0)
        h = _num(entry.get("height"), 0)
        panels[zone] = {
            "width": 0 if w <= 0 else int(max(180, min(700, round(w)))),
            "height": 0 if h <= 0 else int(max(120, min(600, round(h)))),
        }
    for extra in [k for k in panels if k not in ("currencies", "fed", "bonds", "crypto")]:
        panels.pop(extra, None)

    # ---- alerts (+ v2 aliases) ----
    al = cfg["alerts"]
    alias_map = {
        "global_threshold_pct": "default_threshold_pct",
        "window_sec": "rolling_window_sec",
        "volume_spike_filter": "volume_filter_enabled",
        "quiet_hours": "quiet_hours_enabled",
    }
    for alias, canon in alias_map.items():
        if alias in raw_alerts and canon not in raw_alerts:
            al[canon] = raw_alerts[alias]
    al["muted"] = _as_bool(al.get("muted"), False)
    vol = _num(al.get("volume"), 80)
    al["volume"] = int(max(0, min(100, round(vol))))
    al["default_threshold_pct"] = max(0.1, min(50.0, _num(al.get("default_threshold_pct"), 1.5)))
    al["rolling_window_sec"] = _clamp_int(al.get("rolling_window_sec"), 5, 3600, 60)
    al["cooldown_sec"] = _clamp_int(al.get("cooldown_sec"), 1, 3600, 30)
    al["volume_filter_enabled"] = _as_bool(al.get("volume_filter_enabled"), False)
    al["quiet_hours_enabled"] = _as_bool(al.get("quiet_hours_enabled"), False)
    targets_in = al.get("price_targets")
    targets: Dict[str, Dict[str, float]] = {}
    if isinstance(targets_in, dict):
        for k, v in targets_in.items():
            if not isinstance(k, str) or not isinstance(v, dict):
                continue
            entry: Dict[str, float] = {}
            for bound in ("above", "below"):
                if v.get(bound) is None or v.get(bound) == "":
                    continue
                bv = _num(v.get(bound), 0.0)
                if bv > 0:
                    entry[bound] = bv
            if entry:
                targets[k.strip().upper()] = entry
    al["price_targets"] = targets
    cfg["ui"]["tick_batch_ms"] = _clamp_int(cfg["ui"].get("tick_batch_ms"), 50, 1000, 150)
    try:
        cfg["version"] = max(2, int(cfg.get("version", 2)))
    except (TypeError, ValueError):
        cfg["version"] = 2
    return cfg


def load_config_safe(config_path: Path) -> Tuple[Dict[str, Any], bool]:
    """Load config.json safely. Returns (config_dict, recovered_from_error)."""
    config_path = Path(config_path)
    recovered = False
    if not config_path.exists():
        cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
        save_config_safe(config_path, cfg)
        return cfg, False
    try:
        raw = config_path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Config root is not a JSON object")
        cfg = normalize_config(_deep_merge(DEFAULT_CONFIG, parsed), parsed)
        return cfg, False
    except Exception as exc:
        logger.warning("Corrupt config.json (%s); backing up and resetting to safe defaults.", exc)
        recovered = True
        try:
            backup = config_path.with_suffix(".corrupt.bak")
            shutil.copy2(config_path, backup)
        except Exception:
            pass
        cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
        save_config_safe(config_path, cfg)
        return cfg, recovered


def export_config(cfg: Dict[str, Any], dest_path: Path) -> Path:
    """Export a fully validated copy of the settings (profile backup)."""
    dest = Path(dest_path)
    clean = normalize_config(_deep_merge(DEFAULT_CONFIG, cfg if isinstance(cfg, dict) else {}), cfg)
    save_config_safe(dest, clean)
    return dest


def import_config(src_path: Path, config_path: Path) -> Dict[str, Any]:
    """Import settings from a backup file, validate, persist to config_path and return them.

    Raises ValueError if the backup is unreadable or not a JSON object (existing config untouched).
    """
    src = Path(src_path)
    try:
        parsed = json.loads(src.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Invalid settings file: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Invalid settings file: root is not a JSON object")
    cfg = normalize_config(_deep_merge(DEFAULT_CONFIG, parsed), parsed)
    save_config_safe(Path(config_path), cfg)
    return cfg


def save_config_safe(config_path: Path, config: Dict[str, Any]) -> None:
    """Atomically save config.json."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, config_path)


def generate_chime_wav(direction: str, sample_rate: int = 22050, volume: float = 100.0) -> bytes:
    """Generate a clean PCM WAV double-chime in memory with smooth ADSR envelope.

    direction == 'pump': ascending double-chime (660 Hz -> 990 Hz)
    direction == 'dump': descending double-tone (740 Hz -> 440 Hz)
    """
    notes = [(660.0, 0.13), (990.0, 0.19)] if direction == "pump" else [(740.0, 0.14), (440.0, 0.21)]
    gap_sec = 0.045
    samples: List[int] = []
    vol = max(0.0, min(100.0, float(volume))) / 100.0
    max_amp = 0.42 * 32767 * vol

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


def build_wav_bytes(direction: str, volume: float = 100.0, sample_rate: int = 22050) -> bytes:
    """Build a chime WAV whose PCM amplitude is scaled by volume (0..100)."""
    return generate_chime_wav(direction, sample_rate=sample_rate, volume=volume)


class AudioPlayer:
    """Cross-platform non-blocking audio player for generated WAV chimes."""

    def __init__(self, enabled: bool = True, volume: float = 80.0) -> None:
        self.enabled = enabled
        self.muted = False
        self.volume = 80
        self.play_history: List[Tuple[str, float]] = []
        self._wav_files: Dict[str, Path] = {}
        self._pump_wav = b""
        self._dump_wav = b""
        self.set_volume(volume)

    def set_volume(self, volume: float) -> None:
        """Set volume 0..100 and regenerate cached temp WAV files for that level."""
        try:
            v = int(max(0, min(100, round(float(volume)))))
        except (TypeError, ValueError):
            v = 80
        self.volume = v
        self._pump_wav = build_wav_bytes("pump", v)
        self._dump_wav = build_wav_bytes("dump", v)
        self._prepare_wav_files()

    def set_muted(self, muted: bool) -> None:
        self.muted = bool(muted)

    def _prepare_wav_files(self) -> None:
        import tempfile
        tmp_dir = Path(tempfile.gettempdir()) / "financial_telemetry_audio"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            for name, data in (("pump", self._pump_wav), ("dump", self._dump_wav)):
                fpath = tmp_dir / f"chime_{name}_v{self.volume}.wav"
                if not fpath.exists() or fpath.read_bytes() != data:
                    fpath.write_bytes(data)
                self._wav_files[name] = fpath
            # Clean stale volume variants so the cache stays small
            keep = {pth.name for pth in self._wav_files.values()}
            for old in tmp_dir.glob("chime_*.wav"):
                if old.name not in keep:
                    try:
                        old.unlink()
                    except OSError:
                        pass
        except Exception as exc:
            logger.warning("Could not write temp WAV files: %s", exc)

    def get_wav(self, direction: str) -> bytes:
        return self._pump_wav if direction == "pump" else self._dump_wav

    def play(self, direction: str) -> bool:
        """Play pump or dump chime asynchronously without blocking UI."""
        if not self.enabled or self.muted or self.volume <= 0:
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
        self.audio = audio_player or AudioPlayer(enabled=True)
        self.on_alert = on_alert
        self._windows: Dict[str, Deque[_PricePoint]] = {}
        self._last_alert_ts: Dict[str, float] = {}
        self._last_target_price: Dict[str, float] = {}
        self._alert_log: Deque[AlertEvent] = deque(maxlen=max_log_entries)
        self.update_settings(config.get("alerts", DEFAULT_CONFIG["alerts"]))

    def update_settings(self, alerts_cfg: Dict[str, Any]) -> None:
        with self._lock:
            self.muted: bool = bool(alerts_cfg.get("muted", False))
            try:
                self.volume: int = int(max(0, min(100, round(float(alerts_cfg.get("volume", 80))))))
            except (TypeError, ValueError):
                self.volume = 80
            self.audio.set_volume(self.volume)
            self.audio.set_muted(self.muted)
            raw_targets = alerts_cfg.get("price_targets", {})
            self.price_targets: Dict[str, Dict[str, float]] = {}
            if isinstance(raw_targets, dict):
                for k, v in raw_targets.items():
                    if isinstance(v, dict):
                        entry: Dict[str, float] = {}
                        for bound in ("above", "below"):
                            try:
                                bv = float(v.get(bound))  # type: ignore[arg-type]
                            except (TypeError, ValueError):
                                continue
                            if bv > 0 and not math.isnan(bv):
                                entry[bound] = bv
                        if entry:
                            self.price_targets[str(k).upper()] = entry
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
            self.audio.set_muted(self.muted)

    def set_volume(self, volume: float) -> None:
        with self._lock:
            self.volume = int(max(0, min(100, round(float(volume)))))
            self.audio.set_volume(self.volume)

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

    def _check_price_target(self, sym: str, price: float, ts: float) -> Optional[AlertEvent]:
        """Fire when price crosses a per-coin target (above -> pump, below -> dump), honoring cooldown."""
        prev = self._last_target_price.get(sym)
        self._last_target_price[sym] = price
        targets = self.price_targets.get(sym)
        if prev is None or not targets:
            return None
        direction: Optional[str] = None
        level = price
        above = targets.get("above")
        below = targets.get("below")
        if above is not None and prev < above <= price:
            direction, level = "pump", above
        elif below is not None and prev > below >= price:
            direction, level = "dump", below
        if direction is None:
            return None
        last_ts = self._last_alert_ts.get(sym, -1e18)
        if (ts - last_ts) < self.cooldown_sec:
            return None
        self._last_alert_ts[sym] = ts
        pct = ((price - level) / level) * 100.0 if level else 0.0
        event = AlertEvent(
            timestamp=ts,
            coin=sym,
            direction=direction,
            pct_change=round(pct, 2),
            from_price=level,
            to_price=price,
            window_sec=self.rolling_window_sec,
            volume_ratio=None,
        )
        self._alert_log.appendleft(event)
        return event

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

            target_event = self._check_price_target(sym, price, ts)

            # Evict points older than rolling window
            cutoff = ts - self.rolling_window_sec
            while len(buf) > 1 and buf[0].ts < cutoff:
                buf.popleft()

            if target_event is not None:
                event = target_event
                fire_target = True
            elif len(buf) < 2:
                return None
            else:
                fire_target = False

            if not fire_target:
                direction: Optional[str] = None
                pct_change = 0.0
                ref_price = price
                vol_ratio: Optional[float] = None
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
            self.audio.play(event.direction)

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
