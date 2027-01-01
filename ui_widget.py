"""Frameless dark-glass PySide6 Windows Desktop Financial Telemetry Widget."""

from __future__ import annotations

import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QEvent, QSize
from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from alert_engine import AlertEvent, RapidMoveAlertEngine, save_config_safe
from btc_history import BtcHistoryPanel
from edge_dock import EdgeDockController
from volume_control import SpeakerVolumeControl
from data_feeds import (
    BondsSnapshot,
    CryptoTick,
    CurrencyQuote,
    FedRateSnapshot,
    PanelPayload,
    format_countdown,
    get_next_fomc_datetime,
    get_next_macro_event,
)

logger = logging.getLogger("telemetry.ui")

DARK_QSS = """
QWidget {
    color: #E6EDF3;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 12px;
}
QFrame#RootFrame {
    background-color: rgba(13, 17, 23, 242);
    border: 1px solid rgba(99, 130, 170, 95);
    border-radius: 14px;
}
QFrame#SingleZoneFlat {
    background-color: transparent;
    border: none;
    border-radius: 0px;
}
QFrame#ZoneCard {
    background-color: rgba(20, 26, 36, 235);
    border: 1px solid rgba(72, 92, 118, 90);
    border-radius: 11px;
}
QFrame#MacroBanner {
    background-color: rgba(26, 35, 50, 220);
    border: 1px solid rgba(212, 175, 55, 110);
    border-radius: 8px;
}
QPushButton {
    background-color: rgba(34, 44, 60, 210);
    border: 1px solid rgba(90, 112, 140, 110);
    border-radius: 6px;
    padding: 4px 8px;
    color: #DCE6F2;
}
QPushButton:hover {
    background-color: rgba(48, 62, 84, 230);
    border-color: rgba(130, 170, 220, 160);
}
QPushButton:checked {
    background-color: rgba(31, 111, 235, 195);
    border-color: #58A6FF;
    color: #FFFFFF;
}
QPushButton#DangerBtn:checked {
    background-color: rgba(218, 54, 51, 210);
    border-color: #FF7B72;
}
QComboBox, QLineEdit, QDoubleSpinBox, QSpinBox {
    background-color: rgba(15, 20, 28, 230);
    border: 1px solid rgba(85, 105, 130, 120);
    border-radius: 6px;
    padding: 3px 6px;
    color: #E6EDF3;
}
QProgressBar {
    background-color: rgba(30, 38, 52, 220);
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: right;
}
QScrollArea {
    border: none;
    background: transparent;
}
"""


def make_app_icon() -> QIcon:
    """Create a crisp programmatic tray/window icon without external asset files."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 64, 64)
    grad.setColorAt(0.0, QColor("#152033"))
    grad.setColorAt(1.0, QColor("#0B1018"))
    p.setBrush(grad)
    p.setPen(QPen(QColor("#D4AF37"), 3))
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    # Pulse line
    p.setPen(QPen(QColor("#3FB950"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    path = QPainterPath()
    path.moveTo(12, 38)
    path.lineTo(24, 38)
    path.lineTo(31, 20)
    path.lineTo(39, 44)
    path.lineTo(45, 30)
    path.lineTo(53, 30)
    p.drawPath(path)
    p.end()
    return QIcon(pm)


class StatusBadge(QLabel):
    """Compact LIVE / DELAYED / CACHED / RECONNECTING status pill."""

    COLORS = {
        "LIVE": ("#123524", "#3FB950"),
        "DELAYED": ("#3B2E12", "#D29922"),
        "CACHED": ("#1F2A3A", "#79C0FF"),
        "RECONNECTING": ("#3D181A", "#F85149"),
    }

    def __init__(self, status: str = "RECONNECTING") -> None:
        super().__init__(status)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(19)
        self.set_status(status)

    def set_status(self, status: str, tooltip: str = "") -> None:
        st = status.upper()
        bg, fg = self.COLORS.get(st, ("#1F2A3A", "#8B949E"))
        self.setText(f"● {st}")
        self.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {fg}; "
            f"border-radius: 9px; padding: 0px 7px; font-size: 10px; font-weight: 700;"
        )
        if tooltip:
            self.setToolTip(tooltip)


class SparklineWidget(QWidget):
    """Lightweight custom-painted mini sparkline."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._points: List[float] = []
        self._positive: bool = True
        self.setFixedSize(68, 22)

    def set_data(self, points: List[float], positive: bool) -> None:
        self._points = [p for p in points if p is not None]
        self._positive = positive
        self.update()

    def paintEvent(self, _event: Any) -> None:
        if len(self._points) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lo, hi = min(self._points), max(self._points)
        span = (hi - lo) if (hi - lo) > 1e-12 else 1.0
        w = self.width() - 4
        h = self.height() - 4
        path = QPainterPath()
        n = len(self._points)
        for i, val in enumerate(self._points):
            x = 2.0 + (i / (n - 1)) * w
            y = 2.0 + (1.0 - (val - lo) / span) * h
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        color = QColor("#3FB950") if self._positive else QColor("#F85149")
        p.setPen(QPen(color, 1.6))
        p.drawPath(path)
        p.end()


class CoinSelectorDialog(QDialog):
    """Searchable multi-coin selector checklist + custom symbol adder."""

    def __init__(
        self,
        available_coins: List[str],
        selected_coins: List[str],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Cryptocurrencies")
        self.resize(300, 380)
        self.setStyleSheet(DARK_QSS + "QDialog { background-color: #10151D; }")

        layout = QVBoxLayout(self)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search or add coin (e.g. BTC, SOL, PEPE)...")
        self.search_box.textChanged.connect(self._filter_list)
        layout.addWidget(self.search_box)

        add_row = QHBoxLayout()
        self.custom_input = QLineEdit()
        self.custom_input.setPlaceholderText("Custom symbol (e.g. PEPE)")
        add_btn = QPushButton("+ Add")
        add_btn.clicked.connect(self._add_custom)
        add_row.addWidget(self.custom_input)
        add_row.addWidget(add_btn)
        layout.addLayout(add_row)

        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet("QListWidget { background: #0D1117; border: 1px solid #30363D; }")
        selected_set = {c.upper() for c in selected_coins}
        merged = list(dict.fromkeys([c.upper() for c in available_coins] + list(selected_set)))
        for coin in merged:
            item = QListWidgetItem(coin)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if coin in selected_set else Qt.CheckState.Unchecked)
            self.list_widget.addItem(item)
        layout.addWidget(self.list_widget)

        btns = QHBoxLayout()
        ok_btn = QPushButton("Apply")
        cancel_btn = QPushButton("Cancel")
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)

    def _filter_list(self, text: str) -> None:
        q = text.strip().upper()
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            it.setHidden(bool(q) and q not in it.text().upper())

    def _add_custom(self) -> None:
        sym = self.custom_input.text().strip().upper().replace("USDT", "")
        if not sym or not sym.isalnum():
            return
        for i in range(self.list_widget.count()):
            if self.list_widget.item(i).text().upper() == sym:
                self.list_widget.item(i).setCheckState(Qt.CheckState.Checked)
                self.custom_input.clear()
                return
        item = QListWidgetItem(sym)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked)
        self.list_widget.addItem(item)
        self.custom_input.clear()

    def get_selected(self) -> List[str]:
        out: List[str] = []
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it.text().upper())
        return out or ["BTC"]


class AlertSettingsDialog(QDialog):
    """Configure sensitivity %, rolling window, cooldown, volume filter, quiet hours."""

    def __init__(self, alerts_cfg: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Alert Engine Settings")
        self.resize(340, 300)
        self.setStyleSheet(DARK_QSS + "QDialog { background-color: #10151D; }")
        self._cfg = dict(alerts_cfg)

        layout = QVBoxLayout(self)
        grid = QGridLayout()

        grid.addWidget(QLabel("Default Move Threshold (%):"), 0, 0)
        self.thresh_spin = QDoubleSpinBox()
        self.thresh_spin.setRange(0.1, 25.0)
        self.thresh_spin.setSingleStep(0.1)
        self.thresh_spin.setValue(float(alerts_cfg.get("default_threshold_pct", 1.5)))
        grid.addWidget(self.thresh_spin, 0, 1)

        grid.addWidget(QLabel("Rolling Window (sec):"), 1, 0)
        self.window_spin = QSpinBox()
        self.window_spin.setRange(10, 1800)
        self.window_spin.setSingleStep(10)
        self.window_spin.setValue(int(alerts_cfg.get("rolling_window_sec", 60)))
        grid.addWidget(self.window_spin, 1, 1)

        grid.addWidget(QLabel("Cooldown (sec):"), 2, 0)
        self.cooldown_spin = QSpinBox()
        self.cooldown_spin.setRange(5, 600)
        self.cooldown_spin.setValue(int(alerts_cfg.get("cooldown_sec", 30)))
        grid.addWidget(self.cooldown_spin, 2, 1)

        self.vol_check = QCheckBox("Noise Filter: require volume spike (1.5x)")
        self.vol_check.setChecked(bool(alerts_cfg.get("volume_filter_enabled", False)))
        grid.addWidget(self.vol_check, 3, 0, 1, 2)

        self.quiet_check = QCheckBox("Quiet Hours (mute sound):")
        self.quiet_check.setChecked(bool(alerts_cfg.get("quiet_hours_enabled", False)))
        grid.addWidget(self.quiet_check, 4, 0)

        qrow = QHBoxLayout()
        self.q_start = QLineEdit(str(alerts_cfg.get("quiet_start", "01:00")))
        self.q_end = QLineEdit(str(alerts_cfg.get("quiet_end", "07:00")))
        self.q_start.setFixedWidth(60)
        self.q_end.setFixedWidth(60)
        qrow.addWidget(self.q_start)
        qrow.addWidget(QLabel("to"))
        qrow.addWidget(self.q_end)
        grid.addLayout(qrow, 4, 1)

        grid.addWidget(QLabel("Per-coin overrides (BTC:1.0,SOL:2.0):"), 5, 0, 1, 2)
        raw_map = alerts_cfg.get("per_coin_thresholds", {})
        override_str = ",".join(f"{k}:{v}" for k, v in raw_map.items()) if isinstance(raw_map, dict) else ""
        self.override_input = QLineEdit(override_str)
        grid.addWidget(self.override_input, 6, 0, 1, 2)

        layout.addLayout(grid)
        btns = QHBoxLayout()
        ok_btn = QPushButton("Save")
        cancel_btn = QPushButton("Cancel")
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)

    def get_updated_config(self) -> Dict[str, Any]:
        out = dict(self._cfg)
        out["default_threshold_pct"] = round(self.thresh_spin.value(), 2)
        out["rolling_window_sec"] = int(self.window_spin.value())
        out["cooldown_sec"] = int(self.cooldown_spin.value())
        out["volume_filter_enabled"] = self.vol_check.isChecked()
        out["quiet_hours_enabled"] = self.quiet_check.isChecked()
        out["quiet_start"] = self.q_start.text().strip() or "01:00"
        out["quiet_end"] = self.q_end.text().strip() or "07:00"
        overrides: Dict[str, float] = {}
        for token in self.override_input.text().split(","):
            if ":" in token:
                k, v = token.split(":", 1)
                try:
                    overrides[k.strip().upper()] = max(0.1, float(v.strip()))
                except ValueError:
                    continue
        out["per_coin_thresholds"] = overrides
        return out



class _WinGlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Windows WM_HOTKEY native event filter for global Panic Mute & Ghost Mode."""

    WM_HOTKEY = 0x0312
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    VK_M = 0x4D
    VK_G = 0x47
    ID_MUTE = 9001
    ID_GHOST = 9002

    def __init__(self, on_mute: Callable[[], None], on_ghost: Callable[[], None]) -> None:
        super().__init__()
        self._on_mute = on_mute
        self._on_ghost = on_ghost
        self._registered: List[int] = []

    def register(self) -> bool:
        if not sys.platform.startswith("win"):
            return False
        try:
            import ctypes
            user32 = ctypes.windll.user32
            mods = self.MOD_CONTROL | self.MOD_SHIFT
            if user32.RegisterHotKey(None, self.ID_MUTE, mods, self.VK_M):
                self._registered.append(self.ID_MUTE)
            if user32.RegisterHotKey(None, self.ID_GHOST, mods, self.VK_G):
                self._registered.append(self.ID_GHOST)
            return bool(self._registered)
        except Exception as exc:
            logger.warning("Global hotkey registration failed: %s", exc)
            return False

    def unregister(self) -> None:
        if not sys.platform.startswith("win") or not self._registered:
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            for hk_id in list(self._registered):
                user32.UnregisterHotKey(None, hk_id)
            self._registered.clear()
        except Exception:
            pass

    def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:
        if sys.platform.startswith("win") and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                import ctypes
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == self.WM_HOTKEY:
                    if msg.wParam == self.ID_MUTE:
                        self._on_mute()
                        return True, 0
                    if msg.wParam == self.ID_GHOST:
                        self._on_ghost()
                        return True, 0
            except Exception:
                pass
        return False, 0

class TelemetryWidget(QWidget):
    """Main 4-zone frameless Windows desktop telemetry widget."""

    currencies_ready = Signal(object)
    fed_ready = Signal(object)
    bonds_ready = Signal(object)
    crypto_tick_ready = Signal(object)
    crypto_status_ready = Signal(str, str)
    funding_ready = Signal(object)
    alert_fired = Signal(object)
    btc_history_ready = Signal(object)

    def __init__(
        self,
        config: Dict[str, Any],
        config_path: Path,
        alert_engine: RapidMoveAlertEngine,
        on_coins_changed: Optional[Callable[[List[str]], None]] = None,
        on_manual_refresh: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.config_path = config_path
        self.alert_engine = alert_engine
        self.on_coins_changed = on_coins_changed
        self.on_manual_refresh = on_manual_refresh

        self._drag_pos: Optional[QPoint] = None
        self._pending_ticks: Dict[str, CryptoTick] = {}
        self._last_prices: Dict[str, float] = {}
        self._funding_rates: Dict[str, float] = {}
        self._crypto_rows: Dict[str, Dict[str, QLabel]] = {}
        self._next_fomc_utc: datetime = get_next_fomc_datetime()
        self._last_dxy_str = "DXY --"
        self._last_10y_str = "10Y --"
        self._last_btc_str = "BTC --"
        self._full_height = int(config["window"]["height"])

        self.setWindowTitle("Financial Telemetry Widget")
        self.setWindowIcon(make_app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(DARK_QSS)

        self._apply_window_flags(initial=True)
        self._build_ui()
        self._setup_shortcuts()
        self._setup_tray()
        self._restore_geometry_clamped()
        self.edge_dock = EdgeDockController(self, self.config, on_persist=self._persist_config)
        self.edge_dock.state_changed.connect(self._update_dock_button_label)
        self._update_dock_button_label(self.edge_dock.state())

        # Connect signals
        self.currencies_ready.connect(self._on_currencies_payload)
        self.fed_ready.connect(self._on_fed_payload)
        self.bonds_ready.connect(self._on_bonds_payload)
        self.crypto_tick_ready.connect(self._queue_crypto_tick)
        self.crypto_status_ready.connect(self._on_crypto_status)
        self.funding_ready.connect(self._on_funding_rates)
        self.alert_fired.connect(self._on_alert_event)
        self.btc_history_ready.connect(self.btc_history_panel.update_snapshot)

        # Throttled UI batch timer (100-250ms guardrail)
        self._batch_timer = QTimer(self)
        self._batch_timer.timeout.connect(self._flush_crypto_ticks)
        self._batch_timer.start(int(config["ui"].get("tick_batch_ms", 150)))

        # 1-second timer for FOMC & Macro event countdowns
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_countdowns)
        self._clock_timer.start(1000)
        self._update_countdowns()

    def _apply_window_flags(self, initial: bool = False) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
        if self.config["window"].get("always_on_top", True):
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self.config["window"].get("ghost_mode", False):
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setWindowOpacity(float(self.config["window"].get("opacity", 0.94)))
        if not initial:
            self.show()

    def _build_ui(self) -> None:
        self._outer_layout = QVBoxLayout(self)
        self._outer_layout.setContentsMargins(6, 6, 6, 6)
        outer = self._outer_layout

        self.root_frame = QFrame()
        self.root_frame.setObjectName("RootFrame")
        self._root_layout = QVBoxLayout(self.root_frame)
        self._root_layout.setContentsMargins(10, 8, 10, 8)
        self._root_layout.setSpacing(8)
        root_lay = self._root_layout
        outer.addWidget(self.root_frame)

        # ---- Top Control Bar ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)

        self.title_lbl = QLabel("FINANCIAL TELEMETRY")
        title = self.title_lbl
        title.setStyleSheet("font-size: 13px; font-weight: 800; color: #D4AF37; letter-spacing: 0.6px;")
        top_bar.addWidget(title)

        self.compact_summary_lbl = QLabel("")
        self.compact_summary_lbl.setStyleSheet("color: #9CC2FF; font-weight: 600; font-size: 12px;")
        self.compact_summary_lbl.setVisible(False)
        top_bar.addWidget(self.compact_summary_lbl)

        top_bar.addStretch()

        # Profile switcher
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(98)
        self.profile_combo.addItems(["Full 4-Zone", "Currencies", "Fed Rate", "US Bonds", "Crypto", "Macro Focus", "Crypto Scalping"])
        cur_prof = str(self.config["window"].get("profile", "Full 4-Zone"))
        idx = self.profile_combo.findText(cur_prof)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        self.profile_combo.currentTextChanged.connect(self._apply_profile)
        top_bar.addWidget(self.profile_combo)

        # Opacity slider
        self.op_lbl = QLabel("Op")
        op_lbl = self.op_lbl
        op_lbl.setStyleSheet("color: #8B949E; font-size: 11px;")
        top_bar.addWidget(op_lbl)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(40, 100)
        self.opacity_slider.setValue(int(float(self.config["window"].get("opacity", 0.94)) * 100))
        self.opacity_slider.setFixedWidth(64)
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        top_bar.addWidget(self.opacity_slider)

        # Always on top toggle
        self.pin_btn = QPushButton("Pin")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(bool(self.config["window"].get("always_on_top", True)))
        self.pin_btn.setToolTip("Always on Top")
        self.pin_btn.toggled.connect(self._toggle_always_on_top)
        top_bar.addWidget(self.pin_btn)

        # Compact Strip toggle
        self.strip_btn = QPushButton("Strip")
        self.strip_btn.setCheckable(True)
        self.strip_btn.setChecked(bool(self.config["window"].get("compact_strip", False)))
        self.strip_btn.setToolTip("Toggle Compact Strip Mode")
        self.strip_btn.toggled.connect(self._toggle_compact_strip)
        top_bar.addWidget(self.strip_btn)

        # Ghost (Click-through) toggle
        self.ghost_btn = QPushButton("Ghost")
        self.ghost_btn.setCheckable(True)
        self.ghost_btn.setToolTip("Click-through Ghost Mode (Ctrl+Shift+G or Tray to exit)")
        self.ghost_btn.toggled.connect(self._toggle_ghost_mode)
        top_bar.addWidget(self.ghost_btn)

        # Speaker icon + volume popup control (replaces text Mute button)
        self.speaker_ctrl = SpeakerVolumeControl(
            volume=int(self.config["alerts"].get("volume", 80)),
            muted=bool(self.config["alerts"].get("muted", False)),
            parent=self,
        )
        self.speaker_ctrl.muted_changed.connect(self._toggle_mute)
        self.speaker_ctrl.volume_changed.connect(self._on_volume_changed)
        self.mute_btn = self.speaker_ctrl
        top_bar.addWidget(self.speaker_ctrl)

        # Snap-to-corner button
        self.snap_btn = QPushButton("Snap")
        snap_btn = self.snap_btn
        snap_btn.setToolTip("Snap widget to screen corner")
        snap_menu = QMenu(self)
        for label, corner in [
            ("Top-Left", "top-left"),
            ("Top-Right", "top-right"),
            ("Bottom-Left", "bottom-left"),
            ("Bottom-Right", "bottom-right"),
        ]:
            act = snap_menu.addAction(label)
            act.triggered.connect(lambda _c=False, cr=corner: self.snap_to_corner(cr))
        snap_btn.setMenu(snap_menu)
        top_bar.addWidget(snap_btn)

        # Edge-Dock side drawer menu
        self.dock_btn = QPushButton("Dock")
        self.dock_btn.setToolTip("Edge-dock auto-hide drawer (Left / Right)")
        dock_menu = QMenu(self)
        act_off = dock_menu.addAction("Off (Floating)")
        act_off.triggered.connect(lambda: self.edge_dock.set_enabled(False))
        act_left = dock_menu.addAction("Dock Left (Auto-Hide)")
        act_left.triggered.connect(lambda: self.edge_dock.set_enabled(True, side="left"))
        act_right = dock_menu.addAction("Dock Right (Auto-Hide)")
        act_right.triggered.connect(lambda: self.edge_dock.set_enabled(True, side="right"))
        dock_menu.addSeparator()
        act_collapse = dock_menu.addAction("Collapse to Edge Now")
        act_collapse.triggered.connect(self._collapse_to_edge_now)
        self.dock_btn.setMenu(dock_menu)
        top_bar.addWidget(self.dock_btn)

        # Refresh / Minimize / Close (plain ASCII, zero Windows font tofu)
        small_btn_qss = "QPushButton { padding: 3px 0px; font-weight: 700; }"
        ref_btn = QPushButton("R")
        ref_btn.setFixedWidth(26)
        ref_btn.setStyleSheet(small_btn_qss)
        ref_btn.setToolTip("Refresh feeds now")
        ref_btn.clicked.connect(lambda: self.on_manual_refresh() if self.on_manual_refresh else None)
        top_bar.addWidget(ref_btn)

        min_btn = QPushButton("-")
        min_btn.setFixedWidth(26)
        min_btn.setStyleSheet(small_btn_qss)
        min_btn.setToolTip("Hide to System Tray")
        min_btn.clicked.connect(self.hide)
        top_bar.addWidget(min_btn)

        close_btn = QPushButton("X")
        close_btn.setFixedWidth(26)
        close_btn.setStyleSheet(small_btn_qss)
        close_btn.setToolTip("Quit Financial Telemetry")
        close_btn.clicked.connect(self._quit_app)
        top_bar.addWidget(close_btn)

        root_lay.addLayout(top_bar)

        # ---- Macro Event Countdown Banner ----
        self.macro_banner = QFrame()
        self.macro_banner.setObjectName("MacroBanner")
        mb_lay = QHBoxLayout(self.macro_banner)
        mb_lay.setContentsMargins(10, 4, 10, 4)
        self.macro_event_lbl = QLabel("Next Macro Event: --")
        self.macro_event_lbl.setStyleSheet("color: #E3B341; font-weight: 700; font-size: 11px;")
        mb_lay.addWidget(self.macro_event_lbl)
        mb_lay.addStretch()
        self.alert_pulse_lbl = QLabel("")
        self.alert_pulse_lbl.setStyleSheet("font-weight: 800; font-size: 11px;")
        mb_lay.addWidget(self.alert_pulse_lbl)
        root_lay.addWidget(self.macro_banner)

        # ---- 4-Zone Modular Grid ----
        self.grid_container = QWidget()
        self.grid = QGridLayout(self.grid_container)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)

        self.zone1 = self._build_zone1_currencies()
        self.zone2 = self._build_zone2_fed()
        self.zone3 = self._build_zone3_bonds()
        self.zone4 = self._build_zone4_crypto()

        self.grid.addWidget(self.zone1, 0, 0)
        self.grid.addWidget(self.zone2, 0, 1)
        self.grid.addWidget(self.zone3, 1, 0)
        self.grid.addWidget(self.zone4, 1, 1)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(0, 4)
        self.grid.setRowStretch(1, 6)
        root_lay.addWidget(self.grid_container, 1)

        # Bottom resize grip row with clickable Sound ON/OFF toggle
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(2, 0, 0, 0)
        grip_row.setSpacing(8)
        self.sound_footer_btn = QPushButton("Sound: ON (Ctrl+Shift+M)")
        self.sound_footer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sound_footer_btn.clicked.connect(lambda: self.toggle_sound())
        grip_row.addWidget(self.sound_footer_btn)
        self.footer_lbl = QLabel("Ctrl+Shift+G: Ghost Click-Through")
        self.footer_lbl.setStyleSheet("color: #6E7681; font-size: 10px;")
        grip_row.addWidget(self.footer_lbl)
        grip_row.addStretch()
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(14, 14)
        grip_row.addWidget(self.size_grip)
        root_lay.addLayout(grip_row)

        self._sync_sound_footer_btn()

        self._apply_profile(cur_prof)
        if self.config["window"].get("compact_strip", False):
            self._toggle_compact_strip(True)

    # ---- Zone 1: Global Currencies Index ----
    def _build_zone1_currencies(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        self.zone1_title = QLabel("1. GLOBAL CURRENCIES INDEX")
        self.zone1_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zone1_title.setToolTip("Double-click to focus Currencies / return to Full 4-Zone")
        self.zone1_title.installEventFilter(self)
        lbl = self.zone1_title
        lbl.setStyleSheet("font-weight: 800; color: #79C0FF; font-size: 11px;")
        self.fx_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.fx_badge)
        lay.addLayout(hdr)

        self.fx_rows_layout = QVBoxLayout()
        self.fx_rows_layout.setSpacing(4)
        placeholder = QLabel("Loading DXY & major FX pairs...")
        placeholder.setStyleSheet("color: #8B949E;")
        self.fx_rows_layout.addWidget(placeholder)
        lay.addLayout(self.fx_rows_layout, 1)
        return card

    # ---- Zone 2: Fed Rate Monitor ----
    def _build_zone2_fed(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        self.zone2_title = QLabel("2. FED RATE MONITOR")
        self.zone2_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zone2_title.setToolTip("Double-click to focus Fed Rate / return to Full 4-Zone")
        self.zone2_title.installEventFilter(self)
        lbl = self.zone2_title
        lbl.setStyleSheet("font-weight: 800; color: #D2A8FF; font-size: 11px;")
        self.fed_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.fed_badge)
        lay.addLayout(hdr)

        self.fed_range_lbl = QLabel("--% – --%")
        self.fed_range_lbl.setStyleSheet("font-size: 20px; font-weight: 800; color: #F0F6FC;")
        lay.addWidget(self.fed_range_lbl)
        self.fomc_cd_lbl = QLabel("Next FOMC: --")
        self.fomc_cd_lbl.setStyleSheet("color: #E3B341; font-weight: 700; font-size: 11px;")
        lay.addWidget(self.fomc_cd_lbl)

        self.fed_source_lbl = QLabel("Implied probabilities (FRED + ZQ=F)")
        self.fed_source_lbl.setStyleSheet("color: #8B949E; font-size: 10px;")
        lay.addWidget(self.fed_source_lbl)

        self.prob_bars: Dict[str, tuple[QProgressBar, QLabel]] = {}
        for key, title, color in [
            ("cut", "Rate Cut (-25bp)", "#3FB950"),
            ("hold", "Hold (No Change)", "#58A6FF"),
            ("hike", "Rate Hike (+25bp)", "#F85149"),
        ]:
            row = QHBoxLayout()
            t_lbl = QLabel(title)
            t_lbl.setFixedWidth(115)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setStyleSheet(
                f"QProgressBar {{ background: #1B2330; border-radius: 5px; height: 10px; }}"
                f"QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}"
            )
            pct_lbl = QLabel("0.0%")
            pct_lbl.setFixedWidth(44)
            pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            pct_lbl.setStyleSheet(f"color: {color}; font-weight: 700;")
            row.addWidget(t_lbl)
            row.addWidget(bar, 1)
            row.addWidget(pct_lbl)
            lay.addLayout(row)
            self.prob_bars[key] = (bar, pct_lbl)

        lay.addStretch()
        return card

    # ---- Zone 3: USA Government Bonds ----
    def _build_zone3_bonds(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        self.zone3_title = QLabel("3. USA GOVERNMENT BONDS")
        self.zone3_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zone3_title.setToolTip("Double-click to focus US Bonds / return to Full 4-Zone")
        self.zone3_title.installEventFilter(self)
        lbl = self.zone3_title
        lbl.setStyleSheet("font-weight: 800; color: #FFA657; font-size: 11px;")
        self.bonds_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.bonds_badge)
        lay.addLayout(hdr)

        self.bond_cards_grid = QGridLayout()
        self.bond_cards_grid.setSpacing(6)
        self.bond_labels: Dict[str, tuple[QLabel, QLabel]] = {}
        for idx, tenor in enumerate(["2Y", "5Y", "10Y", "30Y"]):
            box = QFrame()
            box.setStyleSheet("background: rgba(14, 19, 27, 210); border: 1px solid #2D3748; border-radius: 8px;")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(8, 6, 8, 6)
            bl.setSpacing(2)
            t = QLabel(f"US {tenor}")
            t.setStyleSheet("color: #8B949E; font-size: 11px; font-weight: 700;")
            val = QLabel("--.--%")
            val.setStyleSheet("font-size: 16px; font-weight: 800; color: #F0F6FC;")
            bps = QLabel("0.0 bps")
            bps.setStyleSheet("font-size: 11px; font-weight: 700; color: #8B949E;")
            bl.addWidget(t)
            bl.addWidget(val)
            bl.addWidget(bps)
            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.bond_cards_grid.addWidget(box, idx // 2, idx % 2)
            self.bond_labels[tenor] = (val, bps)
        self.bond_cards_grid.setRowStretch(0, 1)
        self.bond_cards_grid.setRowStretch(1, 1)
        lay.addLayout(self.bond_cards_grid, 1)

        # 2Y-10Y Spread indicator
        self.spread_frame = QFrame()
        self.spread_frame.setStyleSheet(
            "background: rgba(20, 30, 44, 220); border: 1px solid #30363D; border-radius: 8px;"
        )
        sp_lay = QHBoxLayout(self.spread_frame)
        sp_lay.setContentsMargins(8, 5, 8, 5)
        sp_title = QLabel("2Y–10Y Yield Spread:")
        sp_title.setStyleSheet("font-weight: 700; color: #C9D1D9;")
        self.spread_val_lbl = QLabel("-- bps")
        self.spread_val_lbl.setStyleSheet("font-weight: 800; font-size: 13px;")
        self.spread_state_lbl = QLabel("WAITING")
        self.spread_state_lbl.setStyleSheet("font-weight: 800; font-size: 11px; padding: 1px 6px; border-radius: 4px;")
        sp_lay.addWidget(sp_title)
        sp_lay.addWidget(self.spread_val_lbl)
        sp_lay.addStretch()
        sp_lay.addWidget(self.spread_state_lbl)
        lay.addWidget(self.spread_frame)
        return card

    # ---- Zone 4: Live Crypto Watchlist & Rapid-Move Alerts ----
    def _build_zone4_crypto(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)

        hdr = QHBoxLayout()
        self.zone4_title = QLabel("4. LIVE CRYPTO & RAPID ALERTS")
        self.zone4_title.setCursor(Qt.CursorShape.PointingHandCursor)
        self.zone4_title.setToolTip("Double-click to focus Crypto / return to Full 4-Zone")
        self.zone4_title.installEventFilter(self)
        lbl = self.zone4_title
        lbl.setStyleSheet("font-weight: 800; color: #3FB950; font-size: 11px;")
        self.crypto_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.crypto_badge)
        lay.addLayout(hdr)

        # Toolbar for Zone 4
        tools = QHBoxLayout()
        tools.setSpacing(4)
        coins_btn = QPushButton("Coins")
        coins_btn.clicked.connect(self._open_coin_selector)
        cfg_btn = QPushButton("Alerts")
        cfg_btn.clicked.connect(self._open_alert_settings)
        test_pump_btn = QPushButton("Test +")
        test_pump_btn.setToolTip("Test Rapid Pump ascending double-chime")
        test_pump_btn.clicked.connect(lambda: self._test_alert_sound("pump"))
        test_dump_btn = QPushButton("Test -")
        test_dump_btn.setToolTip("Test Rapid Dump descending double-tone")
        test_dump_btn.clicked.connect(lambda: self._test_alert_sound("dump"))
        self.log_btn = QPushButton("Log (0)")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self._toggle_alert_drawer)
        for b in (coins_btn, cfg_btn, test_pump_btn, test_dump_btn, self.log_btn):
            tools.addWidget(b)
        tools.addStretch()
        lay.addLayout(tools)

        # Scrollable coin rows
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.viewport().setStyleSheet("background: transparent;")
        self.crypto_list_widget = QWidget()
        self.crypto_list_widget.setStyleSheet("background: transparent;")
        self.crypto_rows_layout = QVBoxLayout(self.crypto_list_widget)
        self.crypto_rows_layout.setContentsMargins(0, 0, 0, 0)
        self.crypto_rows_layout.setSpacing(3)
        self.crypto_rows_layout.addStretch()
        scroll.setWidget(self.crypto_list_widget)
        scroll.setMinimumHeight(138)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.crypto_scroll = scroll
        lay.addWidget(scroll, 0)

        # BTC History (1H / 24H / 7D + interactive hover chart) stretches to fill remaining space
        self.btc_history_panel = BtcHistoryPanel(card)
        lay.addWidget(self.btc_history_panel, 1)

        # Collapsible Alert Log drawer
        self.alert_drawer = QListWidget()
        self.alert_drawer.setMaximumHeight(92)
        self.alert_drawer.setVisible(False)
        self.alert_drawer.setStyleSheet(
            "QListWidget { background: #0B0F15; border: 1px solid #30363D; border-radius: 6px; font-size: 11px; }"
        )
        lay.addWidget(self.alert_drawer)

        self._rebuild_crypto_rows(self.config["crypto"]["selected_coins"])
        return card

    def _rebuild_crypto_rows(self, coins: List[str]) -> None:
        while self.crypto_rows_layout.count() > 1:
            item = self.crypto_rows_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._crypto_rows.clear()
        for coin in [c.upper() for c in coins]:
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "background: rgba(14, 19, 27, 210); border: 1px solid #263040; border-radius: 7px;"
            )
            rl = QHBoxLayout(row_frame)
            rl.setContentsMargins(8, 2, 8, 2)
            sym_lbl = QLabel(coin)
            sym_lbl.setFixedWidth(54)
            sym_lbl.setStyleSheet("font-weight: 800; color: #F0F6FC;")
            price_lbl = QLabel("--")
            price_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            price_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #E6EDF3;")
            chg_lbl = QLabel("--%")
            chg_lbl.setFixedWidth(68)
            chg_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            chg_lbl.setStyleSheet("font-weight: 700; color: #8B949E;")
            fund_lbl = QLabel("")
            fund_lbl.setFixedWidth(62)
            fund_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            fund_lbl.setStyleSheet("font-size: 10px; color: #8B949E;")
            rl.addWidget(sym_lbl)
            rl.addWidget(price_lbl, 1)
            rl.addWidget(chg_lbl)
            rl.addWidget(fund_lbl)
            self.crypto_rows_layout.insertWidget(self.crypto_rows_layout.count() - 1, row_frame)
            self._crypto_rows[coin] = {
                "frame": row_frame,  # type: ignore
                "price": price_lbl,
                "chg": chg_lbl,
                "fund": fund_lbl,
            }

    # ---- Shortcuts & Tray ----
    def _setup_shortcuts(self) -> None:
        self._last_hotkey_toggle_ts = 0.0
        QShortcut(QKeySequence("Ctrl+Shift+G"), self, activated=lambda: self.ghost_btn.toggle())
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._exit_single_zone_mode)
        self._hotkey_filter = _WinGlobalHotkeyFilter(
            on_mute=self._toggle_sound_hotkey,
            on_ghost=lambda: self.ghost_btn.toggle(),
        )
        # Register QShortcut only when native Windows global hotkey did not claim Ctrl+Shift+M
        if _WinGlobalHotkeyFilter.ID_MUTE not in self._hotkey_filter._registered:
            QShortcut(QKeySequence("Ctrl+Shift+M"), self, activated=self._toggle_sound_hotkey)
        app = QApplication.instance()
        if app and self._hotkey_filter.register():
            app.installNativeEventFilter(self._hotkey_filter)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        menu = QMenu()
        menu.addAction("Show / Hide", self._toggle_visibility)
        menu.addAction("Toggle Always on Top", lambda: self.pin_btn.toggle())
        menu.addAction("Toggle Ghost Click-Through", lambda: self.ghost_btn.toggle())
        menu.addAction("Toggle Alert Sound (ON/OFF)", self.toggle_sound)
        menu.addAction("Toggle Compact Strip", lambda: self.strip_btn.toggle())
        menu.addSeparator()
        menu.addAction("Quit", self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Financial Telemetry Widget")
        self.tray.activated.connect(
            lambda reason: self._toggle_visibility() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None
        )
        self.tray.show()

    def _toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.showNormal()
            self.activateWindow()

    # ---- Slots for Data Payloads ----
    @Slot(object)
    def _on_currencies_payload(self, payload: PanelPayload) -> None:
        ts_str = datetime.fromtimestamp(payload.updated_at).strftime("%H:%M:%S")
        self.fx_badge.set_status(payload.status, f"{payload.source} @ {ts_str}")
        quotes: List[CurrencyQuote] = payload.data or []
        while self.fx_rows_layout.count():
            item = self.fx_rows_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        if not quotes:
            err = QLabel("Reconnecting to FX feeds...")
            err.setStyleSheet("color: #F85149;")
            self.fx_rows_layout.addWidget(err)
            return
        for q in quotes:
            row = QFrame()
            row.setStyleSheet("background: rgba(14, 19, 27, 190); border-radius: 6px;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 3, 8, 3)
            name = QLabel(q.label)
            name.setFixedWidth(74)
            name.setStyleSheet("font-weight: 700; color: #E6EDF3;")
            price = QLabel(f"{q.price:.{q.decimals}f}")
            price.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            price.setStyleSheet("font-weight: 700; color: #F0F6FC;")
            pos = q.change_pct_24h >= 0
            arrow = "▲" if pos else "▼"
            color = "#3FB950" if pos else "#F85149"
            chg = QLabel(f"{arrow} {q.change_pct_24h:+.2f}%")
            chg.setFixedWidth(74)
            chg.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            chg.setStyleSheet(f"color: {color}; font-weight: 700;")
            spark = SparklineWidget()
            spark.set_data(q.sparkline, pos)
            rl.addWidget(name)
            rl.addWidget(price, 1)
            rl.addWidget(chg)
            rl.addWidget(spark)
            self.fx_rows_layout.addWidget(row)
            if q.label == "DXY":
                self._last_dxy_str = f"DXY {q.price:.2f} ({q.change_pct_24h:+.2f}%)"
                self._refresh_compact_summary()

    @Slot(object)
    def _on_fed_payload(self, payload: PanelPayload) -> None:
        ts_str = datetime.fromtimestamp(payload.updated_at).strftime("%H:%M:%S")
        self.fed_badge.set_status(payload.status, f"{payload.source} @ {ts_str}")
        snap: Optional[FedRateSnapshot] = payload.data
        if not snap:
            return
        self.fed_range_lbl.setText(f"{snap.lower_bound:.2f}% – {snap.upper_bound:.2f}%")
        imp_txt = f"  •  Implied: {snap.implied_rate:.2f}%" if snap.implied_rate is not None else ""
        self.fed_source_lbl.setText(f"{snap.source_note}{imp_txt}")
        try:
            self._next_fomc_utc = datetime.fromisoformat(snap.next_fomc_iso)
        except Exception:
            self._next_fomc_utc = get_next_fomc_datetime()
        for key, val in [("cut", snap.cut_prob), ("hold", snap.hold_prob), ("hike", snap.hike_prob)]:
            bar, lbl = self.prob_bars[key]
            bar.setValue(int(round(val)))
            lbl.setText(f"{val:.1f}%")

    @Slot(object)
    def _on_bonds_payload(self, payload: PanelPayload) -> None:
        ts_str = datetime.fromtimestamp(payload.updated_at).strftime("%H:%M:%S")
        self.bonds_badge.set_status(payload.status, f"{payload.source} @ {ts_str}")
        snap: Optional[BondsSnapshot] = payload.data
        if not snap:
            return
        for bq in snap.quotes:
            if bq.tenor in self.bond_labels:
                val_lbl, bps_lbl = self.bond_labels[bq.tenor]
                val_lbl.setText(f"{bq.yield_pct:.3f}%")
                color = "#F85149" if bq.change_bps > 0 else ("#3FB950" if bq.change_bps < 0 else "#8B949E")
                arrow = "▲" if bq.change_bps > 0 else ("▼" if bq.change_bps < 0 else "•")
                bps_lbl.setText(f"{arrow} {bq.change_bps:+.1f} bps")
                bps_lbl.setStyleSheet(f"font-size: 11px; font-weight: 700; color: {color};")
                if bq.tenor == "10Y":
                    self._last_10y_str = f"10Y {bq.yield_pct:.2f}%"
                    self._refresh_compact_summary()
        self.spread_val_lbl.setText(f"{snap.spread_2s10s_bps:+.1f} bps")
        if snap.inverted:
            self.spread_state_lbl.setText("INVERTED")
            self.spread_state_lbl.setStyleSheet(
                "background: #4B1D20; color: #FF7B72; font-weight: 800; font-size: 11px; padding: 2px 7px; border-radius: 5px;"
            )
            self.spread_val_lbl.setStyleSheet("font-weight: 800; font-size: 13px; color: #FF7B72;")
        else:
            self.spread_state_lbl.setText("NORMAL")
            self.spread_state_lbl.setStyleSheet(
                "background: #143625; color: #3FB950; font-weight: 800; font-size: 11px; padding: 2px 7px; border-radius: 5px;"
            )
            self.spread_val_lbl.setStyleSheet("font-weight: 800; font-size: 13px; color: #3FB950;")

    @Slot(object)
    def _queue_crypto_tick(self, tick: CryptoTick) -> None:
        self._pending_ticks[tick.coin] = tick

    @Slot(str, str)
    def _on_crypto_status(self, status: str, source: str) -> None:
        self.crypto_badge.set_status(status, source)

    @Slot(object)
    def _on_funding_rates(self, rates: Dict[str, float]) -> None:
        self._funding_rates.update(rates)
        for coin, rate in rates.items():
            row = self._crypto_rows.get(coin)
            if not row:
                continue
            lbl = row["fund"]
            lbl.setText(f"F:{rate:+.3f}%")
            if abs(rate) >= 0.05:
                lbl.setStyleSheet("font-size: 10px; font-weight: 800; color: #E3B341;")
            else:
                lbl.setStyleSheet("font-size: 10px; color: #8B949E;")

    def _flush_crypto_ticks(self) -> None:
        if not self._pending_ticks:
            return
        batch = dict(self._pending_ticks)
        self._pending_ticks.clear()
        for coin, tick in batch.items():
            row = self._crypto_rows.get(coin)
            if not row:
                continue
            prev = self._last_prices.get(coin)
            self._last_prices[coin] = tick.price
            price_fmt = f"${tick.price:,.2f}" if tick.price >= 1.0 else f"${tick.price:.5f}"
            row["price"].setText(price_fmt)

            # Tick direction flash highlight
            if prev is not None and tick.price != prev:
                flash_color = "#3FB950" if tick.price > prev else "#F85149"
                row["price"].setStyleSheet(f"font-weight: 800; font-size: 13px; color: {flash_color};")
            else:
                row["price"].setStyleSheet("font-weight: 700; font-size: 13px; color: #E6EDF3;")

            c_color = "#3FB950" if tick.change_pct_24h >= 0 else "#F85149"
            arrow = "▲" if tick.change_pct_24h >= 0 else "▼"
            row["chg"].setText(f"{arrow} {tick.change_pct_24h:+.2f}%")
            row["chg"].setStyleSheet(f"font-weight: 700; color: {c_color};")

            if coin == "BTC":
                self._last_btc_str = f"BTC {price_fmt} ({tick.change_pct_24h:+.2f}%)"
                self._refresh_compact_summary()

    @Slot(object)
    def _on_alert_event(self, event: AlertEvent) -> None:
        is_pump = event.direction == "pump"
        color = "#3FB950" if is_pump else "#F85149"
        bg = "rgba(20, 60, 36, 230)" if is_pump else "rgba(75, 22, 26, 230)"
        icon = "▲ PUMP" if is_pump else "▼ DUMP"
        line = f"[{event.time_str}] {event.coin} {icon} {event.pct_change:+.2f}% (${event.to_price:,.2f})"
        self.alert_drawer.insertItem(0, line)
        while self.alert_drawer.count() > 50:
            self.alert_drawer.takeItem(self.alert_drawer.count() - 1)
        self.log_btn.setText(f"Log ({self.alert_drawer.count()})")

        # Visual pulse in macro banner + coin row
        self.alert_pulse_lbl.setText(f"ALERT {event.coin} {icon} {event.pct_change:+.2f}%")
        self.alert_pulse_lbl.setStyleSheet(
            f"background: {bg}; color: {color}; padding: 2px 8px; border-radius: 6px; font-weight: 800;"
        )
        row = self._crypto_rows.get(event.coin)
        if row:
            frame: QFrame = row["frame"]  # type: ignore
            frame.setStyleSheet(f"background: {bg}; border: 1px solid {color}; border-radius: 7px;")
            QTimer.singleShot(
                2200,
                lambda f=frame: f.setStyleSheet(
                    "background: rgba(14, 19, 27, 210); border: 1px solid #263040; border-radius: 7px;"
                ),
            )

    def _test_alert_sound(self, direction: str) -> None:
        self.alert_engine.test_sound(direction)
        sample = AlertEvent(
            timestamp=time.time(),
            coin="TEST",
            direction=direction,
            pct_change=1.85 if direction == "pump" else -1.85,
            from_price=100.0,
            to_price=101.85 if direction == "pump" else 98.15,
            window_sec=60,
        )
        self._on_alert_event(sample)

    def _update_countdowns(self) -> None:
        now = datetime.now(timezone.utc)
        self.fomc_cd_lbl.setText(f"Next FOMC: {format_countdown(self._next_fomc_utc, now)}")
        ev_name, ev_dt = get_next_macro_event(now)
        self.macro_event_lbl.setText(f"Next Macro Event: {ev_name} in {format_countdown(ev_dt, now)}")

    def _refresh_compact_summary(self) -> None:
        self.compact_summary_lbl.setText(f"  {self._last_dxy_str}  |  {self._last_10y_str}  |  {self._last_btc_str}")

    # ---- Controls & Layout Profiles ----
    def _single_zone_map(self) -> Dict[str, QFrame]:
        return {
            "Currencies": self.zone1,
            "Fed Rate": self.zone2,
            "US Bonds": self.zone3,
            "Crypto": self.zone4,
            "Crypto Scalping": self.zone4,
        }

    def _is_single_zone_profile(self, profile_name: Optional[str] = None) -> bool:
        name = profile_name if profile_name is not None else str(self.config["window"].get("profile", "Full 4-Zone"))
        return name in self._single_zone_map()

    def active_single_zone(self) -> Optional[QFrame]:
        name = str(self.config["window"].get("profile", "Full 4-Zone"))
        return self._single_zone_map().get(name)

    def _set_zone_card_chrome(self, zone: QFrame, borderless: bool) -> None:
        target_name = "SingleZoneFlat" if borderless else "ZoneCard"
        if zone.objectName() != target_name:
            zone.setObjectName(target_name)
            zone.style().unpolish(zone)
            zone.style().polish(zone)
        lay = zone.layout()
        if lay is not None:
            if borderless:
                lay.setContentsMargins(4, 2, 4, 2)
            else:
                lay.setContentsMargins(10, 6 if zone is self.zone4 else 8, 10, 6 if zone is self.zone4 else 8)

    def _apply_profile(self, profile_name: str) -> None:
        self.config["window"]["profile"] = profile_name
        # Keep dropdown synced if invoked programmatically (double-click / Esc)
        if hasattr(self, 'profile_combo') and self.profile_combo.currentText() != profile_name:
            idx = self.profile_combo.findText(profile_name)
            if idx >= 0:
                self.profile_combo.blockSignals(True)
                self.profile_combo.setCurrentIndex(idx)
                self.profile_combo.blockSignals(False)

        # Clear grid items without deleting widgets
        while self.grid.count():
            self.grid.takeAt(0)
        for i in range(2):
            self.grid.setRowStretch(i, 0)
            self.grid.setColumnStretch(i, 0)

        all_zones = (self.zone1, self.zone2, self.zone3, self.zone4)
        single_map = self._single_zone_map()
        is_single = profile_name in single_map

        if is_single:
            target = single_map[profile_name]
            for z in all_zones:
                z.setVisible(z is target)
                self._set_zone_card_chrome(z, borderless=(z is target))
            self.grid.addWidget(target, 0, 0)
            self.grid.setRowStretch(0, 1)
            self.grid.setColumnStretch(0, 1)
            self.macro_banner.setVisible(False)
            self._outer_layout.setContentsMargins(2, 2, 2, 2)
            self._root_layout.setContentsMargins(6, 6, 6, 4)
            if hasattr(self, 'crypto_scroll'):
                self.crypto_scroll.setMinimumHeight(60)
            if not self.config['window'].get('compact_strip', False):
                self.setMinimumSize(QSize(320, 230))
        elif profile_name == 'Macro Focus':
            for z in all_zones:
                self._set_zone_card_chrome(z, borderless=False)
            self.zone1.setVisible(True)
            self.zone2.setVisible(True)
            self.zone3.setVisible(True)
            self.zone4.setVisible(False)
            self.grid.addWidget(self.zone1, 0, 0)
            self.grid.addWidget(self.zone2, 0, 1)
            self.grid.addWidget(self.zone3, 1, 0, 1, 2)
            self.grid.setColumnStretch(0, 1)
            self.grid.setColumnStretch(1, 1)
            self.grid.setRowStretch(0, 1)
            self.grid.setRowStretch(1, 1)
            self.macro_banner.setVisible(bool(self.config['ui'].get('show_macro_banner', True)))
            self._outer_layout.setContentsMargins(6, 6, 6, 6)
            self._root_layout.setContentsMargins(10, 8, 10, 8)
            if not self.config['window'].get('compact_strip', False):
                self.setMinimumSize(QSize(560, 380))
        else:
            for z in all_zones:
                z.setVisible(True)
                self._set_zone_card_chrome(z, borderless=False)
            self.grid.addWidget(self.zone1, 0, 0)
            self.grid.addWidget(self.zone2, 0, 1)
            self.grid.addWidget(self.zone3, 1, 0)
            self.grid.addWidget(self.zone4, 1, 1)
            self.grid.setColumnStretch(0, 1)
            self.grid.setColumnStretch(1, 1)
            self.grid.setRowStretch(0, 4)
            self.grid.setRowStretch(1, 6)
            self.macro_banner.setVisible(bool(self.config['ui'].get('show_macro_banner', True)))
            self._outer_layout.setContentsMargins(6, 6, 6, 6)
            self._root_layout.setContentsMargins(10, 8, 10, 8)
            if hasattr(self, 'crypto_scroll'):
                self.crypto_scroll.setMinimumHeight(138)
            if not self.config['window'].get('compact_strip', False):
                self.setMinimumSize(QSize(620, 420))

        self._update_responsive_top_bar()
        self._update_single_zone_font_scale()
        if hasattr(self, 'edge_dock') and self.edge_dock.is_enabled() and not self.edge_dock.is_collapsed():
            self.edge_dock._snap_widget_to_edge()
        self._persist_config()

    def _exit_single_zone_mode(self) -> None:
        if self._is_single_zone_profile():
            self._apply_profile("Full 4-Zone")

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if event.type() == QEvent.Type.MouseButtonDblClick:
            title_map = {
                getattr(self, "zone1_title", None): "Currencies",
                getattr(self, "zone2_title", None): "Fed Rate",
                getattr(self, "zone3_title", None): "US Bonds",
                getattr(self, "zone4_title", None): "Crypto",
            }
            target_profile = title_map.get(obj)
            if target_profile:
                cur = str(self.config["window"].get("profile", "Full 4-Zone"))
                if cur == target_profile or (target_profile == "Crypto" and cur == "Crypto Scalping"):
                    self._apply_profile("Full 4-Zone")
                else:
                    self._apply_profile(target_profile)
                return True
        return super().eventFilter(obj, event)

    def _update_responsive_top_bar(self) -> None:
        narrow = self.width() < 680
        very_narrow = self.width() < 420
        if hasattr(self, 'title_lbl'):
            self.title_lbl.setVisible(self.width() >= 880)
        for name in ('op_lbl', 'opacity_slider', 'pin_btn', 'strip_btn', 'ghost_btn', 'snap_btn'):
            w = getattr(self, name, None)
            if w is not None:
                w.setVisible(not narrow)
        if hasattr(self, 'dock_btn'):
            self.dock_btn.setVisible(not very_narrow)
        if hasattr(self, 'footer_lbl'):
            self.footer_lbl.setVisible(not very_narrow)

    def current_font_scale(self) -> float:
        if not self._is_single_zone_profile():
            return 1.0
        return round(max(1.0, min(2.2, min(self.width() / 460.0, self.height() / 300.0))), 3)

    def _sync_crypto_scroll_height(self, scale: float) -> None:
        if not hasattr(self, 'crypto_scroll'):
            return
        self.crypto_rows_layout.invalidate()
        self.crypto_rows_layout.activate()
        self.crypto_list_widget.adjustSize()
        row_heights = []
        for row in self._crypto_rows.values():
            fr = row.get("frame")
            if fr is not None:
                fr.adjustSize()
                row_heights.append(max(24, fr.sizeHint().height()))
        spacing = self.crypto_rows_layout.spacing()
        sum_h = sum(row_heights) + max(0, len(row_heights) - 1) * spacing + 4
        needed = max(sum_h, self.crypto_list_widget.sizeHint().height() + 4)
        if self._is_single_zone_profile():
            # Reserve at least 110px for BTC history chart, let all 5 coins fit with zero scrollbar
            cap = max(72, self.height() - 210)
            h = min(needed, cap)
            self.crypto_scroll.setMinimumHeight(h)
            self.crypto_scroll.setMaximumHeight(h)
        else:
            self.crypto_scroll.setMinimumHeight(min(needed, 142))
            self.crypto_scroll.setMaximumHeight(min(needed, 156))

    def _update_single_zone_font_scale(self) -> None:
        scale = self.current_font_scale()
        active = self.active_single_zone()
        for z in (self.zone1, self.zone2, self.zone3, self.zone4):
            z_scale = scale if (z is active) else 1.0
            for lbl in z.findChildren(QLabel):
                if isinstance(lbl, StatusBadge) or lbl in (self.zone1_title, self.zone2_title, self.zone3_title, self.zone4_title):
                    continue
                cur_qss = lbl.styleSheet() or ''
                if lbl.property('_base_font_px') is None:
                    m = re.search(r'font-size:\s*(\d+)px', cur_qss)
                    base_px = int(m.group(1)) if m else 12
                    lbl.setProperty('_base_font_px', base_px)
                    if lbl.minimumWidth() > 0 and lbl.minimumWidth() == lbl.maximumWidth():
                        lbl.setProperty('_base_fixed_w', lbl.minimumWidth())
                base_px = int(lbl.property('_base_font_px') or 12)
                base_fw = lbl.property('_base_fixed_w')
                scaled_px = max(9, int(round(base_px * z_scale)))
                if base_fw is not None:
                    lbl.setFixedWidth(int(round(int(base_fw) * z_scale)))
                # Always edit cur_qss in place so dynamic green/red colors are NEVER overwritten!
                if 'font-size:' in cur_qss:
                    new_qss = re.sub(r'font-size:\s*\d+px', f'font-size: {scaled_px}px', cur_qss)
                elif abs(z_scale - 1.0) >= 0.01:
                    sep = '' if (not cur_qss or cur_qss.rstrip().endswith(';')) else ';'
                    new_qss = f'{cur_qss}{sep} font-size: {scaled_px}px;'
                else:
                    new_qss = cur_qss
                if new_qss != cur_qss:
                    lbl.setStyleSheet(new_qss)
        self._sync_crypto_scroll_height(scale if active is self.zone4 else 1.0)

    def _on_opacity_changed(self, value: int) -> None:
        op = max(0.35, min(1.0, value / 100.0))
        self.setWindowOpacity(op)
        self.config["window"]["opacity"] = round(op, 2)
        self._persist_config()

    def _toggle_always_on_top(self, checked: bool) -> None:
        self.config["window"]["always_on_top"] = bool(checked)
        self._apply_window_flags()
        self._persist_config()

    def _toggle_ghost_mode(self, checked: bool) -> None:
        self.config["window"]["ghost_mode"] = bool(checked)
        self._apply_window_flags()
        self._persist_config()

    def _toggle_sound_hotkey(self) -> None:
        now = time.monotonic()
        if (now - getattr(self, '_last_hotkey_toggle_ts', 0.0)) < 0.25:
            return
        self._last_hotkey_toggle_ts = now
        self.toggle_sound()

    def toggle_sound(self) -> None:
        cur_muted = bool(self.config["alerts"].get("muted", False))
        cur_vol = int(self.config["alerts"].get("volume", 80))
        if cur_muted or cur_vol <= 0:
            if cur_vol <= 0:
                self.config["alerts"]["volume"] = 50
                self.alert_engine.set_volume(50)
                self.speaker_ctrl.set_volume(50, emit_signal=False)
            self.speaker_ctrl.set_muted(False, emit_signal=False)
            self._toggle_mute(False)
        else:
            self.speaker_ctrl.set_muted(True, emit_signal=False)
            self._toggle_mute(True)

    def _toggle_mute(self, checked: bool) -> None:
        muted = bool(checked)
        self.config["alerts"]["muted"] = muted
        self.alert_engine.set_muted(muted)
        if hasattr(self, 'speaker_ctrl') and self.speaker_ctrl.is_muted() != muted:
            self.speaker_ctrl.set_muted(muted, emit_signal=False)
        self._sync_sound_footer_btn()
        self._persist_config()

    def _on_volume_changed(self, volume: int) -> None:
        vol = max(0, min(100, int(volume)))
        self.config["alerts"]["volume"] = vol
        self.alert_engine.set_volume(vol)
        self._sync_sound_footer_btn()
        self._persist_config()

    def _sync_sound_footer_btn(self) -> None:
        if not hasattr(self, 'sound_footer_btn'):
            return
        muted = bool(self.config["alerts"].get("muted", False)) or int(self.config["alerts"].get("volume", 80)) <= 0
        if muted:
            self.sound_footer_btn.setText("Sound: OFF (Ctrl+Shift+M)")
            self.sound_footer_btn.setStyleSheet(
                "QPushButton { background: #2D161A; color: #F85149; border: 1px solid #F85149; "
                "border-radius: 5px; padding: 1px 7px; font-size: 10px; font-weight: 700; }"
                "QPushButton:hover { background: #3D1A1F; }"
            )
        else:
            self.sound_footer_btn.setText("Sound: ON (Ctrl+Shift+M)")
            self.sound_footer_btn.setStyleSheet(
                "QPushButton { background: #13251B; color: #3FB950; border: 1px solid #2EA043; "
                "border-radius: 5px; padding: 1px 7px; font-size: 10px; font-weight: 700; }"
                "QPushButton:hover { background: #193324; }"
            )

    def _toggle_compact_strip(self, checked: bool) -> None:
        self.config["window"]["compact_strip"] = bool(checked)
        self.grid_container.setVisible(not checked)
        self.macro_banner.setVisible(not checked)
        self.footer_lbl.setVisible(not checked)
        if hasattr(self, "sound_footer_btn"):
            self.sound_footer_btn.setVisible(not checked)
        self.compact_summary_lbl.setVisible(checked)
        if checked:
            self._full_height = max(440, self.height())
            self.setMinimumHeight(54)
            self.resize(self.width(), 58)
        else:
            target_h = max(230 if self._is_single_zone_profile() else 440, self._full_height)
            min_h = 230 if self._is_single_zone_profile() else 420
            self.setMinimumHeight(min_h)
            self.resize(self.width(), target_h)
        self._persist_config()

    def _toggle_alert_drawer(self, checked: bool) -> None:
        self.alert_drawer.setVisible(checked)

    def _open_coin_selector(self) -> None:
        dlg = CoinSelectorDialog(
            self.config["crypto"]["available_coins"],
            self.config["crypto"]["selected_coins"],
            self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen = dlg.get_selected()
            self.config["crypto"]["selected_coins"] = chosen
            avail = list(dict.fromkeys(self.config["crypto"]["available_coins"] + chosen))
            self.config["crypto"]["available_coins"] = avail
            self._rebuild_crypto_rows(chosen)
            self._persist_config()
            if self.on_coins_changed:
                self.on_coins_changed(chosen)

    def _open_alert_settings(self) -> None:
        dlg = AlertSettingsDialog(self.config["alerts"], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            updated = dlg.get_updated_config()
            self.config["alerts"] = updated
            self.alert_engine.update_settings(updated)
            self._persist_config()

    # ---- Dragging, Snapping & Multi-Monitor Clamping ----
    def snap_to_corner(self, corner: str) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        margin = 14
        w, h = self.width(), self.height()
        if corner == "top-left":
            x, y = avail.left() + margin, avail.top() + margin
        elif corner == "bottom-left":
            x, y = avail.left() + margin, avail.bottom() - h - margin
        elif corner == "bottom-right":
            x, y = avail.right() - w - margin, avail.bottom() - h - margin
        else:
            x, y = avail.right() - w - margin, avail.top() + margin
        self.move(x, y)
        self.config["window"]["snap_corner"] = corner
        self._persist_geometry()

    def _restore_geometry_clamped(self) -> None:
        w = int(self.config["window"].get("width", 1060))
        h = int(self.config["window"].get("height", 680))
        x = int(self.config["window"].get("x", 80))
        y = int(self.config["window"].get("y", 60))
        self.resize(w, h)

        screens = QApplication.screens()
        if not screens:
            self.move(x, y)
            return
        # Ensure window top-left is visible on at least one active monitor
        rect = QRect(x, y, w, h)
        visible = any(s.availableGeometry().intersects(rect) for s in screens)
        if not visible:
            avail = QApplication.primaryScreen().availableGeometry()
            x = max(avail.left() + 14, avail.right() - w - 14)
            y = avail.top() + 14
        self.move(x, y)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event: Any) -> None:
        if self._drag_pos is not None:
            self._drag_pos = None
            # Edge auto-snap within 22px
            screen = self.screen() or QApplication.primaryScreen()
            if screen:
                avail = screen.availableGeometry()
                nx, ny = self.x(), self.y()
                if abs(nx - avail.left()) < 22:
                    nx = avail.left() + 10
                elif abs((nx + self.width()) - avail.right()) < 22:
                    nx = avail.right() - self.width() - 10
                if abs(ny - avail.top()) < 22:
                    ny = avail.top() + 10
                elif abs((ny + self.height()) - avail.bottom()) < 22:
                    ny = avail.bottom() - self.height() - 10
                self.move(nx, ny)
            self._persist_geometry()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if not self.config["window"].get("compact_strip", False):
            self._full_height = self.height()
        self._update_responsive_top_bar()
        self._update_single_zone_font_scale()

    def _persist_geometry(self) -> None:
        self.config["window"]["x"] = self.x()
        self.config["window"]["y"] = self.y()
        self.config["window"]["width"] = self.width()
        if not self.config["window"].get("compact_strip", False):
            self.config["window"]["height"] = self.height()
        self._persist_config()

    def _persist_config(self) -> None:
        try:
            save_config_safe(self.config_path, self.config)
        except Exception as exc:
            logger.debug("Config save error: %s", exc)

    def _update_dock_button_label(self, _state: str = "") -> None:
        if not hasattr(self, "dock_btn") or not hasattr(self, "edge_dock"):
            return
        if self.edge_dock.is_enabled():
            side_txt = "L" if self.edge_dock.side() == "left" else "R"
            self.dock_btn.setText(f"Dock:{side_txt}")
        else:
            self.dock_btn.setText("Dock")

    def _collapse_to_edge_now(self) -> None:
        if not self.edge_dock.is_enabled():
            self.edge_dock.set_enabled(True, side=self.edge_dock.side(), collapse_immediately=True)
        else:
            self.edge_dock.collapse(animated=True)

    def enterEvent(self, event: Any) -> None:
        if hasattr(self, "edge_dock"):
            self.edge_dock.on_widget_enter()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        if hasattr(self, "edge_dock"):
            self.edge_dock.on_widget_leave()
        super().leaveEvent(event)

    def closeEvent(self, event: Any) -> None:
        if hasattr(self, "edge_dock"):
            self.edge_dock.cleanup()
        super().closeEvent(event)

    def _quit_app(self) -> None:
        if hasattr(self, "edge_dock"):
            self.edge_dock.cleanup()
        if hasattr(self, "_hotkey_filter"):
            self._hotkey_filter.unregister()
        self._persist_geometry()
        if self.tray:
            self.tray.hide()
        QApplication.quit()
