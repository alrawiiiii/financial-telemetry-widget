"""Frameless dark-glass PySide6 Windows Desktop Financial Telemetry Widget."""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QEvent,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QEasingCurve,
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
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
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
    QTabWidget,
    QVBoxLayout,
    QBoxLayout,
    QWidget,
)

from alert_engine import (
    AlertEvent,
    FONT_FAMILIES,
    RapidMoveAlertEngine,
    export_config,
    import_config,
    normalize_config,
    save_config_safe,
)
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

DIALOG_QSS = """
QDialog, QTabWidget, QTabWidget::pane, QTabBar, QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #10151D;
    color: #E6EDF3;
}
QCheckBox { color: #E6EDF3; spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border-radius: 4px;
    border: 1.5px solid #58A6FF;
    background: #161B22;
}
QCheckBox::indicator:hover { border-color: #79C0FF; background: #1C2128; }
QCheckBox::indicator:checked {
    background: #1F6FEB;
    border-color: #58A6FF;
}
QTabWidget::pane { border: 1px solid #30363D; border-radius: 6px; }
QTabBar::tab {
    background: #161B22; color: #C9D1D9; padding: 5px 9px;
    border: 1px solid #30363D; border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px;
}
QTabBar::tab:selected { background: #1F6FEB; color: #FFFFFF; }
QLabel { background: transparent; color: #E6EDF3; }
QListWidget { background: #0D1117; color: #E6EDF3; border: 1px solid #30363D; }
"""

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
QScrollBar:vertical {
    background: #0D131D;
    width: 6px;
    margin: 2px 0;
    border-radius: 3px;
}
QScrollBar::handle:vertical {
    background: #2D3B4E;
    min-height: 24px;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar:horizontal {
    background: #0D131D;
    height: 6px;
    margin: 0 2px;
    border-radius: 3px;
}
QScrollBar::handle:horizontal {
    background: #2D3B4E;
    min-width: 24px;
    border-radius: 3px;
}
QScrollBar::handle:horizontal:hover {
    background: #475569;
}
QScrollBar::add-line, QScrollBar::sub-line {
    height: 0px;
    width: 0px;
    background: none;
    border: none;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: none;
}
QScrollBar::corner {
    background: #0D131D;
}
QMenu {
    background-color: #161B22;
    color: #E6EDF3;
    border: 1px solid #30363D;
    padding: 4px;
}
QMenu::item { padding: 4px 18px; background: transparent; }
QMenu::item:selected { background-color: #1F6FEB; color: #FFFFFF; }
QMenu::separator { height: 1px; background: #30363D; margin: 3px 6px; }
QPushButton::menu-indicator { image: none; width: 0px; }
QToolTip { background-color: #161B22; color: #E6EDF3; border: 1px solid #30363D; }
QCheckBox { background: transparent; color: #E6EDF3; }
QTabWidget::pane { background-color: #10151D; border: 1px solid #30363D; }
QSlider::groove:horizontal { height: 4px; background: #30363D; border-radius: 2px; }
QSlider::handle:horizontal { background: #58A6FF; width: 12px; margin: -5px 0; border-radius: 6px; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {
    background: #21262D; border: none; width: 14px;
}
QComboBox QAbstractItemView { background-color: #161B22; color: #E6EDF3; selection-background-color: #1F6FEB; }
QAbstractScrollArea::corner {
    background: #0D131D;
}
"""


ICON_BTN_QSS = (
    "QPushButton { padding: 0px; margin: 0px; }"
    "QPushButton::menu-indicator { image: none; width: 0px; subcontrol-position: right center; }"
)
MENU_BTN_QSS = "QPushButton::menu-indicator { image: none; width: 0px; }"


def make_icon(name: str, color: str = "#E6EDF3", size: int = 14) -> QIcon:
    """Crisp geometric vector icon drawn with QPainter (no font glyphs, Windows-safe)."""
    scale = 2  # render at 2x for HiDPI crispness
    px = size * scale
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(scale, scale)
    c = QColor(color)
    pen = QPen(c, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = float(size)
    m = s / 14.0  # unit scale (design grid is 14x14)

    def P(x: float, y: float) -> "QPointF":
        return QPointF(x * m, y * m)

    def poly(points: List[tuple[float, float]], fill: bool = False) -> None:
        path = QPainterPath()
        path.moveTo(P(*points[0]))
        for pt in points[1:]:
            path.lineTo(P(*pt))
        path.closeSubpath()
        if fill:
            p.setBrush(c)
        p.drawPath(path)
        p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "settings":
        import math
        cx, cy = 7.0, 7.0
        path = QPainterPath()
        teeth = 8
        for i in range(teeth * 2):
            ang = math.pi * i / teeth
            r = 6.2 if i % 2 == 0 else 4.6
            # widen teeth
            for da in (-0.18, 0.18) if i % 2 == 0 else (0.0,):
                x = cx + r * math.cos(ang + da)
                y = cy + r * math.sin(ang + da)
                if path.elementCount() == 0:
                    path.moveTo(P(x, y))
                else:
                    path.lineTo(P(x, y))
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(P(cx, cy), 2.0 * m, 2.0 * m)
    elif name == "pin":
        path = QPainterPath()
        path.moveTo(P(5.0, 1.8))
        path.lineTo(P(9.0, 1.8))
        path.lineTo(P(8.4, 5.6))
        path.lineTo(P(10.6, 8.0))
        path.lineTo(P(3.4, 8.0))
        path.lineTo(P(5.6, 5.6))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(P(7.0, 8.0), P(7.0, 12.4))
    elif name == "pin_filled":
        path = QPainterPath()
        path.moveTo(P(5.0, 1.8))
        path.lineTo(P(9.0, 1.8))
        path.lineTo(P(8.4, 5.6))
        path.lineTo(P(10.6, 8.0))
        path.lineTo(P(3.4, 8.0))
        path.lineTo(P(5.6, 5.6))
        path.closeSubpath()
        p.setBrush(c)
        p.drawPath(path)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(P(7.0, 8.0), P(7.0, 12.4))
    elif name == "refresh":
        rect = QRectF(2.4 * m, 2.4 * m, 9.2 * m, 9.2 * m)
        p.drawArc(rect, 40 * 16, 280 * 16)
        poly([(9.2, 1.4), (12.2, 3.6), (8.8, 5.0)], fill=True)
    elif name == "minimize":
        p.drawLine(P(2.5, 7.0), P(11.5, 7.0))
    elif name == "close":
        p.drawLine(P(3.2, 3.2), P(10.8, 10.8))
        p.drawLine(P(10.8, 3.2), P(3.2, 10.8))
    elif name == "collapse_left":
        p.drawLine(P(8.8, 2.8), P(4.8, 7.0))
        p.drawLine(P(4.8, 7.0), P(8.8, 11.2))
    elif name == "collapse_right":
        p.drawLine(P(5.2, 2.8), P(9.2, 7.0))
        p.drawLine(P(9.2, 7.0), P(5.2, 11.2))
    elif name == "up":
        poly([(2.6, 9.6), (7.0, 4.2), (11.4, 9.6)], fill=True)
    elif name == "down":
        poly([(2.6, 4.4), (7.0, 9.8), (11.4, 4.4)], fill=True)
    elif name in ("bell", "mute"):
        path = QPainterPath()
        path.moveTo(P(3.0, 10.0))
        path.lineTo(P(4.4, 8.2))
        path.lineTo(P(4.4, 6.0))
        path.cubicTo(P(4.4, 3.2), P(9.6, 3.2), P(9.6, 6.0))
        path.lineTo(P(9.6, 8.2))
        path.lineTo(P(11.0, 10.0))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(P(6.0, 11.8), P(8.0, 11.8))
        if name == "mute":
            p.setPen(QPen(QColor("#F85149"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(P(2.0, 2.0), P(12.0, 12.0))
    elif name == "bolt":
        poly([(7.8, 1.2), (3.2, 7.8), (6.6, 7.8), (5.8, 12.8), (10.8, 5.8), (7.4, 5.8)], fill=True)
    elif name == "dock":
        p.drawRoundedRect(QRectF(1.8 * m, 2.6 * m, 10.4 * m, 8.8 * m), 1.4 * m, 1.4 * m)
        p.drawLine(P(9.2, 2.6), P(9.2, 11.4))
    elif name == "more":
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        for x in (3.0, 7.0, 11.0):
            p.drawEllipse(P(x, 7.0), 1.25 * m, 1.25 * m)
    elif name == "grip":
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        for y in (4.0, 7.0, 10.0):
            for x in (5.2, 8.8):
                p.drawEllipse(P(x, y), 0.9 * m, 0.9 * m)
    else:
        p.drawEllipse(P(7.0, 7.0), 3.0 * m, 3.0 * m)
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)


def style_icon_button(btn: QPushButton, name: str, color: str = "#E6EDF3", w: int = 30, h: int = 26) -> None:
    """Compact icon-only button: no inherited padding, >=28x26, 14px vector icon."""
    btn.setText("")
    btn.setIcon(make_icon(name, color))
    btn.setIconSize(QSize(14, 14))
    btn.setFixedSize(max(28, w), max(26, h))
    btn.setStyleSheet(ICON_BTN_QSS)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class HeartbeatDot(QWidget):
    """Painted status dot (no Unicode glyph)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._color = QColor("#D29922")
        self.setFixedSize(14, 14)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(3, 3, 8, 8)
        p.end()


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
        self.setText(st)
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
        self.setStyleSheet(DARK_QSS + DIALOG_QSS)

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
        self.setStyleSheet(DARK_QSS + DIALOG_QSS)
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

    MOD_ALT = 0x0001
    VK_T = 0x54
    ID_DOCK = 9003

    def __init__(
        self,
        on_mute: Callable[[], None],
        on_ghost: Callable[[], None],
        on_dock_toggle: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self._on_mute = on_mute
        self._on_ghost = on_ghost
        self._on_dock_toggle = on_dock_toggle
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
            if self._on_dock_toggle and user32.RegisterHotKey(None, self.ID_DOCK, self.MOD_ALT, self.VK_T):
                self._registered.append(self.ID_DOCK)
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
                    if msg.wParam == self.ID_DOCK and self._on_dock_toggle:
                        self._on_dock_toggle()
                        return True, 0
            except Exception:
                pass
        return False, 0


FLOAT_MIN_WIDTH = 880
FLOAT_DEFAULT_WIDTH = 980

MONO_STACK = '"Consolas", "Cascadia Code", "JetBrains Mono", "DejaVu Sans Mono", monospace'


def ordered_watchlist(config: Dict[str, Any]) -> List[str]:
    """Coins in the user's manual watchlistOrder (falls back to selected_coins)."""
    crypto = config.get("crypto", {})
    order = crypto.get("watchlistOrder") or crypto.get("selected_coins") or ["BTC"]
    return [str(c).upper() for c in order]


class _CoinOrderRow(QWidget):
    """One watchlist entry inside the Settings order list with Up / Down buttons."""

    def __init__(self, coin: str, on_move: Callable[[str, int], None]) -> None:
        super().__init__()
        self.coin = coin
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 1, 4, 1)
        lay.setSpacing(4)
        lbl = QLabel(coin)
        lbl.setStyleSheet("font-weight: 700; background: transparent;")
        lay.addWidget(lbl)
        lay.addStretch()
        self.up_btn = QPushButton()
        self.down_btn = QPushButton()
        for b, delta, tip, ic in ((self.up_btn, -1, "Move up", "up"), (self.down_btn, 1, "Move down", "down")):
            style_icon_button(b, ic, w=28, h=26)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, d=delta: on_move(coin, d))
            lay.addWidget(b)



class _OrderListWidget(QListWidget):
    """QListWidget with reliable internal drag-and-drop reordering (works with item widgets)."""

    order_changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._drag_row = -1

    def startDrag(self, supported_actions: Any) -> None:
        self._drag_row = self.currentRow()
        super().startDrag(supported_actions)

    def dropEvent(self, event: Any) -> None:
        src = self._drag_row if event.source() is self else -1
        if src < 0:
            event.ignore()
            return
        pos = event.position().toPoint()
        target_item = self.itemAt(pos)
        if target_item is None:
            dst = self.count()
        else:
            dst = self.row(target_item)
            rect = self.visualItemRect(target_item)
            if pos.y() > rect.center().y():
                dst += 1
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if dst > src:
            dst -= 1
        if dst == src or dst < 0:
            return
        item = self.item(src)
        coin = item.data(Qt.ItemDataRole.UserRole)
        self._pending_move = (src, dst, coin)
        QTimer.singleShot(0, self.order_changed.emit)


class SettingsDialog(QDialog):
    """Tabbed v2.0 settings: watchlist order, layout & fonts, alerts & sound, backup."""

    def __init__(self, widget: "TelemetryWidget") -> None:
        super().__init__(widget)
        self.widget = widget
        widget._settings_dialog = self
        self.setWindowTitle("Financial Telemetry Settings")
        self.resize(420, 520)
        self.setStyleSheet(DARK_QSS + DIALOG_QSS)
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._build_watchlist_tab()
        self._build_layout_tab()
        self._build_alerts_tab()
        self._build_backup_tab()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(close_btn)
        lay.addLayout(row)

    # ---- Watchlist order ----
    def _build_watchlist_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)
        hint = QLabel("Drag & drop rows or use the Up / Down buttons to reorder. Saved instantly.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8B949E; font-size: 11px;")
        v.addWidget(hint)
        self.order_list = _OrderListWidget()
        self.order_list.setStyleSheet("QListWidget { background: #0D1117; border: 1px solid #30363D; }")
        self.order_list.order_changed.connect(self._on_rows_moved)
        v.addWidget(self.order_list, 1)
        coins_btn = QPushButton("Add / Remove Coins")
        coins_btn.clicked.connect(self._edit_coins)
        v.addWidget(coins_btn)
        self.tabs.addTab(tab, "Watchlist")
        self.refresh_order_list()

    def refresh_order_list(self) -> None:
        self.order_list.blockSignals(True)
        self.order_list.clear()
        for coin in ordered_watchlist(self.widget.config):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, coin)
            item.setSizeHint(QSize(0, 28))
            item.setFlags(
                (item.flags() | Qt.ItemFlag.ItemIsDragEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled
            )
            self.order_list.addItem(item)
            self.order_list.setItemWidget(item, _CoinOrderRow(coin, self._move_coin))
        self.order_list.blockSignals(False)

    def current_list_order(self) -> List[str]:
        return [
            str(self.order_list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.order_list.count())
        ]

    def _on_rows_moved(self) -> None:
        mv = getattr(self.order_list, "_pending_move", None)
        if not mv:
            return
        self.order_list._pending_move = None
        _src, dst, coin = mv
        order = ordered_watchlist(self.widget.config)
        if coin not in order:
            return
        order.remove(coin)
        order.insert(max(0, min(len(order), dst)), coin)
        self.widget.set_watchlist_order(order)
        QTimer.singleShot(0, self.refresh_order_list)

    def simulate_drag(self, src: int, dst: int) -> None:
        """Programmatic equivalent of dragging row src to position dst (used by tests)."""
        item = self.order_list.item(src)
        self.order_list._pending_move = (src, dst, item.data(Qt.ItemDataRole.UserRole))
        self._on_rows_moved()

    def _move_coin(self, coin: str, delta: int) -> None:
        self.widget.move_coin(coin, delta)
        self.refresh_order_list()

    def _edit_coins(self) -> None:
        self.widget._open_coin_selector()
        self.refresh_order_list()

    # ---- Layout, dimensions, typography ----
    def _slider_row(self, grid: QGridLayout, row: int, label: str, lo: int, hi: int, val: int, suffix: str) -> tuple[QSlider, QLabel]:
        grid.addWidget(QLabel(label), row, 0)
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(max(lo, min(hi, val)))
        v = QLabel(f"{s.value()}{suffix}")
        v.setFixedWidth(58)
        v.setStyleSheet(f"font-family: {MONO_STACK};")
        s.valueChanged.connect(lambda x, lab=v, suf=suffix: lab.setText(f"{x}{suf}"))
        grid.addWidget(s, row, 1)
        grid.addWidget(v, row, 2)
        return s, v

    def _build_layout_tab(self) -> None:
        cfg = self.widget.config
        tab = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(tab)
        g = QGridLayout(tab)
        win = cfg["window"]
        typo = cfg["typography"]
        max_h = self.widget._max_dock_height()
        head = QLabel("PLACEMENT & SIZE")
        head.setStyleSheet("font-weight: 800; color: #D4AF37; letter-spacing: 0.5px;")
        g.addWidget(head, 0, 0, 1, 3)
        prow = QHBoxLayout()
        self.place_left_btn = QPushButton("Left Side")
        self.place_left_btn.setIcon(make_icon("collapse_left"))
        self.place_left_btn.setIconSize(QSize(14, 14))
        self.place_right_btn = QPushButton("Right Side")
        self.place_right_btn.setIcon(make_icon("collapse_right"))
        self.place_right_btn.setIconSize(QSize(14, 14))
        for b, sd in ((self.place_left_btn, "left"), (self.place_right_btn, "right")):
            b.setCheckable(True)
            b.setMinimumHeight(30)
            b.setStyleSheet("font-weight: 800; padding: 5px 10px;")
            b.clicked.connect(lambda _c=False, x=sd: (self.widget.set_dock_side(x), self.refresh_size_ranges()))
            prow.addWidget(b)
        self.place_mode_btn = QPushButton("Edge / Float")
        self.place_mode_btn.setMinimumHeight(30)
        self.place_mode_btn.clicked.connect(lambda: (self.widget._toggle_dock_mode(), self.refresh_size_ranges()))
        prow.addWidget(self.place_mode_btn)
        g.addLayout(prow, 1, 0, 1, 3)
        self.size_hint_lbl = QLabel("")
        self.size_hint_lbl.setWordWrap(True)
        self.size_hint_lbl.setStyleSheet("color: #8B949E; font-size: 10px;")
        g.addWidget(self.size_hint_lbl, 2, 0, 1, 3)
        self.width_slider, self.width_val_lbl = self._slider_row(g, 3, "Width", 240, 420, int(win["width"]), "px")
        self.height_slider, self.height_val_lbl = self._slider_row(g, 4, "Height", 300, max_h, int(win["height"]), "px")
        self.width_slider.valueChanged.connect(lambda v: self.widget.set_dimensions(width=v))
        self.height_slider.valueChanged.connect(lambda v: self.widget.set_dimensions(height=v))

        g.addWidget(QLabel("Font Family"), 5, 0)
        self.font_combo = QComboBox()
        self.font_combo.addItems(FONT_FAMILIES)
        if self.font_combo.findText(typo["fontFamily"]) < 0:
            self.font_combo.addItem(typo["fontFamily"])
        self.font_combo.setCurrentText(typo["fontFamily"])
        self.font_combo.currentTextChanged.connect(lambda f: self.widget.apply_typography(fontFamily=f))
        g.addWidget(self.font_combo, 5, 1, 1, 2)

        self.font_size_slider, _ = self._slider_row(g, 6, "Font Size", 9, 16, int(typo["fontSize"]), "pt")
        self.font_size_slider.valueChanged.connect(lambda v: self.widget.apply_typography(fontSize=v))

        g.addWidget(QLabel("Font Weight"), 7, 0)
        self.weight_combo = QComboBox()
        self.weight_combo.addItems(["400", "500", "600", "700"])
        self.weight_combo.setCurrentText(str(typo["fontWeight"]))
        self.weight_combo.currentTextChanged.connect(
            lambda w: self.widget.apply_typography(fontWeight=int(w)) if w else None
        )
        g.addWidget(self.weight_combo, 7, 1, 1, 2)

        self.padding_slider, _ = self._slider_row(g, 8, "Row Padding", 2, 14, int(typo["rowPadding"]), "px")
        self.padding_slider.valueChanged.connect(lambda v: self.widget.apply_typography(rowPadding=v))

        self.bg_opacity_slider, _ = self._slider_row(
            g, 9, "Background Opacity", 40, 100, int(round(float(win["opacity"]) * 100)), "%"
        )
        self.bg_opacity_slider.valueChanged.connect(self._on_bg_opacity)
        phead = QLabel("PANEL SIZES (4 BOXES)")
        phead.setStyleSheet("font-weight: 800; color: #D4AF37; letter-spacing: 0.5px;")
        g.addWidget(phead, 10, 0, 1, 3)
        pgrid = QGridLayout()
        pgrid.setHorizontalSpacing(6)
        for col, txt in ((1, "Width"), (2, "Height")):
            h = QLabel(txt)
            h.setStyleSheet("color: #8B949E; font-size: 10px;")
            pgrid.addWidget(h, 0, col)
        self.panel_spins: Dict[str, tuple[QSpinBox, QSpinBox]] = {}
        panels = self.widget.config.get("panel_sizes", {})
        for r_i, (zone, title) in enumerate(
            (("currencies", "1. Currencies"), ("fed", "2. Fed Rate"), ("bonds", "3. US Bonds"), ("crypto", "4. Crypto")), start=1
        ):
            pgrid.addWidget(QLabel(title), r_i, 0)
            entry = panels.get(zone, {}) if isinstance(panels.get(zone), dict) else {}
            ws = QSpinBox()
            ws.setRange(0, 700)
            ws.setSingleStep(10)
            ws.setSpecialValueText("Auto")
            ws.setSuffix(" px")
            ws.setValue(int(entry.get("width", 0) or 0))
            hs = QSpinBox()
            hs.setRange(0, 600)
            hs.setSingleStep(10)
            hs.setSpecialValueText("Auto")
            hs.setSuffix(" px")
            hs.setValue(int(entry.get("height", 0) or 0))
            ws.setToolTip("0 = Auto (fill). Otherwise 180-700 px.")
            hs.setToolTip("0 = Auto. Otherwise 120-600 px.")
            ws.valueChanged.connect(lambda v, z=zone: self._on_panel_spin(z, width=v))
            hs.valueChanged.connect(lambda v, z=zone: self._on_panel_spin(z, height=v))
            ws.editingFinished.connect(lambda z=zone, sp=ws: self._snap_panel_spin(z, sp, "width"))
            hs.editingFinished.connect(lambda z=zone, sp=hs: self._snap_panel_spin(z, sp, "height"))
            pgrid.addWidget(ws, r_i, 1)
            pgrid.addWidget(hs, r_i, 2)
            self.panel_spins[zone] = (ws, hs)
        g.addLayout(pgrid, 11, 0, 1, 3)
        self.reset_panels_btn = QPushButton("Reset Auto")
        self.reset_panels_btn.setToolTip("Reset all 4 panel boxes to automatic size")
        self.reset_panels_btn.clicked.connect(self.widget.reset_panel_sizes)
        g.addWidget(self.reset_panels_btn, 12, 0, 1, 3)
        phint = QLabel("0 = Auto. Width 180-700 px | Height 120-600 px. In the Edge sidebar a custom width is capped to the drawer width.")
        phint.setWordWrap(True)
        phint.setStyleSheet("color: #8B949E; font-size: 10px;")
        g.addWidget(phint, 13, 0, 1, 3)
        g.setRowStretch(14, 1)
        self.tabs.addTab(scroll, "Layout && Fonts")
        self.refresh_size_ranges()

    def _on_panel_spin(self, zone: str, width: Optional[int] = None, height: Optional[int] = None) -> None:
        # Values between 1 and the minimum snap up to the minimum allowed size
        if width is not None and 0 < width < 180:
            width = 180
        if height is not None and 0 < height < 120:
            height = 120
        self.widget.set_panel_size(zone, width=width, height=height)
        self.sync_panel_controls()

    def _snap_panel_spin(self, zone: str, spin: QSpinBox, key: str) -> None:
        self.sync_panel_controls()

    def sync_panel_controls(self) -> None:
        panels = self.widget.config.get("panel_sizes", {})
        for zone, (ws, hs) in getattr(self, "panel_spins", {}).items():
            entry = panels.get(zone, {}) if isinstance(panels.get(zone), dict) else {}
            for sp, key in ((ws, "width"), (hs, "height")):
                sp.blockSignals(True)
                sp.setValue(int(entry.get(key, 0) or 0))
                sp.blockSignals(False)

    def refresh_size_ranges(self) -> None:
        edge = self.widget._is_edge_mode()
        side = self.widget._dock_side()
        self.width_slider.blockSignals(True)
        self.width_slider.setRange(240, 420 if edge else 1100)
        if not edge:
            self.width_slider.setMinimum(FLOAT_MIN_WIDTH)
        self.width_slider.setValue(max(self.width_slider.minimum(), min(self.width_slider.maximum(), int(self.widget.config["window"]["width"]))))
        self.width_slider.blockSignals(False)
        self.width_val_lbl.setText(f"{self.width_slider.value()}px")
        self.place_left_btn.setChecked(side == "left")
        self.place_right_btn.setChecked(side == "right")
        self.place_mode_btn.setText("Mode: Edge-Dock to Float" if edge else "Mode: Floating to Edge")
        self.size_hint_lbl.setText(
            ("Edge-Dock: drag the inner edge to resize width, top/bottom edge or corners to resize height. "
             if edge else "Floating: drag any edge or corner (or the bottom-right grip) to resize; drag the body to move. ")
            + f"Width {self.width_slider.minimum()}-{self.width_slider.maximum()}px."
        )

    def _on_bg_opacity(self, v: int) -> None:
        self.widget.opacity_slider.setValue(v)

    # ---- Alerts (extended in audio step) ----
    def _build_alerts_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)
        alerts = self.widget.config["alerts"]
        head = QLabel("ALERT SOUND")
        head.setStyleSheet("font-weight: 800; color: #D4AF37;")
        v.addWidget(head)
        vrow = QHBoxLayout()
        vrow.addWidget(QLabel("Volume"))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(int(alerts.get("volume", 80)))
        self.volume_val_lbl = QLabel(f"{self.volume_slider.value()}%")
        self.volume_val_lbl.setFixedWidth(46)
        self.volume_val_lbl.setStyleSheet(f"font-family: {MONO_STACK};")
        self.volume_slider.valueChanged.connect(self._on_volume)
        vrow.addWidget(self.volume_slider, 1)
        vrow.addWidget(self.volume_val_lbl)
        v.addLayout(vrow)
        self.mute_check = QCheckBox("Mute alert sounds")
        self.mute_check.setChecked(bool(alerts.get("muted", False)))
        self.mute_check.toggled.connect(self._on_mute_check)
        v.addWidget(self.mute_check)
        trow = QHBoxLayout()
        self.test_pump_btn = QPushButton("Test Sound: Pump")
        self.test_pump_btn.setIcon(make_icon("up", "#3FB950"))
        self.test_pump_btn.setIconSize(QSize(14, 14))
        self.test_dump_btn = QPushButton("Test Sound: Dump")
        self.test_dump_btn.setIcon(make_icon("down", "#F85149"))
        self.test_dump_btn.setIconSize(QSize(14, 14))
        self.test_pump_btn.clicked.connect(lambda: self.widget._test_alert_sound("pump"))
        self.test_dump_btn.clicked.connect(lambda: self.widget._test_alert_sound("dump"))
        trow.addWidget(self.test_pump_btn)
        trow.addWidget(self.test_dump_btn)
        v.addLayout(trow)

        thead = QLabel("PER-COIN TARGET PRICE ALERTS")
        thead.setStyleSheet("font-weight: 800; color: #D4AF37;")
        v.addWidget(thead)
        tgrid = QGridLayout()
        tgrid.addWidget(QLabel("Coin"), 0, 0)
        tgrid.addWidget(QLabel("Above (pump)"), 0, 1)
        tgrid.addWidget(QLabel("Below (dump)"), 0, 2)
        self.target_coin_combo = QComboBox()
        self.target_coin_combo.setEditable(True)
        self.target_coin_combo.setMinimumWidth(64)
        self.target_coin_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target_coin_combo.setMinimumContentsLength(4)
        coins = list(dict.fromkeys(ordered_watchlist(self.widget.config) + list(self.widget.config["crypto"].get("available_coins", []))))
        self.target_coin_combo.addItems(coins)
        self.target_above = QDoubleSpinBox()
        self.target_below = QDoubleSpinBox()
        for sp in (self.target_above, self.target_below):
            sp.setRange(0.0, 1_000_000_000.0)
            sp.setDecimals(4)
            sp.setSpecialValueText("off")
            sp.setMinimumWidth(90)
        self.target_coin_combo.currentTextChanged.connect(lambda _t: self._load_target())
        tgrid.addWidget(self.target_coin_combo, 1, 0)
        tgrid.addWidget(self.target_above, 1, 1)
        tgrid.addWidget(self.target_below, 1, 2)
        v.addLayout(tgrid)
        srow = QHBoxLayout()
        self.save_target_btn = QPushButton("Save Target")
        self.clear_target_btn = QPushButton("Clear Target")
        self.save_target_btn.clicked.connect(self._save_target)
        self.clear_target_btn.clicked.connect(self._clear_target)
        srow.addWidget(self.save_target_btn)
        srow.addWidget(self.clear_target_btn)
        v.addLayout(srow)
        self.targets_lbl = QLabel("")
        self.targets_lbl.setWordWrap(True)
        self.targets_lbl.setStyleSheet("color: #8B949E; font-size: 11px;")
        v.addWidget(self.targets_lbl)
        self._load_target()
        self._refresh_targets_label()

        btn = QPushButton("Sensitivity, Cooldown && Quiet Hours")
        btn.setIcon(make_icon("settings"))
        btn.setIconSize(QSize(14, 14))
        btn.clicked.connect(self.widget._open_alert_settings)
        v.addWidget(btn)
        v.addStretch()
        self.alerts_tab_layout = v
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(tab)
        self.tabs.addTab(scroll, "Alerts && Sound")

    def _on_volume(self, value: int) -> None:
        self.volume_val_lbl.setText(f"{value}%")
        self.widget.set_alert_volume(value)

    def _on_mute_check(self, checked: bool) -> None:
        if self.widget.mute_btn.isChecked() != checked:
            self.widget.mute_btn.setChecked(checked)

    def sync_sound_controls(self) -> None:
        alerts = self.widget.config["alerts"]
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(int(alerts.get("volume", 80)))
        self.volume_slider.blockSignals(False)
        self.volume_val_lbl.setText(f"{self.volume_slider.value()}%")
        self.mute_check.blockSignals(True)
        self.mute_check.setChecked(bool(alerts.get("muted", False)))
        self.mute_check.blockSignals(False)

    def _current_target_coin(self) -> str:
        return self.target_coin_combo.currentText().strip().upper()

    def _load_target(self) -> None:
        t = self.widget.config["alerts"].get("price_targets", {}).get(self._current_target_coin(), {})
        self.target_above.setValue(float(t.get("above", 0.0) or 0.0))
        self.target_below.setValue(float(t.get("below", 0.0) or 0.0))

    def _save_target(self) -> None:
        coin = self._current_target_coin()
        if not coin:
            return
        self.widget.set_price_target(coin, self.target_above.value() or None, self.target_below.value() or None)
        self._refresh_targets_label()

    def _clear_target(self) -> None:
        coin = self._current_target_coin()
        if coin:
            self.widget.set_price_target(coin, None, None)
        self._load_target()
        self._refresh_targets_label()

    def _refresh_targets_label(self) -> None:
        targets = self.widget.config["alerts"].get("price_targets", {})
        if not targets:
            self.targets_lbl.setText("No target prices set.")
            return
        parts = []
        for coin, t in targets.items():
            bits = []
            if t.get("above"):
                bits.append(f"above {t['above']:g}")
            if t.get("below"):
                bits.append(f"below {t['below']:g}")
            parts.append(f"{coin} " + " ".join(bits))
        self.targets_lbl.setText("Active: " + "  |  ".join(parts))

    # ---- Backup ----
    def _build_backup_tab(self) -> None:
        tab = QWidget()
        v = QVBoxLayout(tab)
        info = QLabel("Export / import all preferences (order, sound, dimensions, fonts, docking).")
        info.setWordWrap(True)
        v.addWidget(info)
        self.export_btn = QPushButton("Export Settings...")
        self.import_btn = QPushButton("Import Settings...")
        self.export_btn.clicked.connect(self._export)
        self.import_btn.clicked.connect(self._import)
        v.addWidget(self.export_btn)
        v.addWidget(self.import_btn)
        self.backup_status = QLabel("")
        self.backup_status.setWordWrap(True)
        v.addWidget(self.backup_status)
        v.addStretch()
        self.tabs.addTab(tab, "Backup")

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Settings", "telemetry_settings.json", "JSON (*.json)")
        if path:
            self.export_to(path)

    def export_to(self, path: str) -> None:
        try:
            export_config(self.widget.config, Path(path))
            self.backup_status.setText(f"Exported to {path}")
        except Exception as exc:
            self.backup_status.setText(f"Export failed: {exc}")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Settings", "", "JSON (*.json)")
        if path:
            self.import_from(path)

    def import_from(self, path: str) -> None:
        try:
            cfg = import_config(Path(path), self.widget.config_path)
        except Exception as exc:
            self.backup_status.setText(f"Import failed: {exc}")
            return
        self.widget.apply_full_config(cfg)
        self.refresh_order_list()
        self.backup_status.setText(f"Imported from {path}")



HEARTBEAT_COLORS = {
    "live": "#3FB950",
    "delayed": "#D29922",
    "offline": "#F85149",
}


class EdgeHandle(QWidget):
    """Thin semi-transparent dark-glass pill shown when the edge drawer is collapsed."""

    hover_entered = Signal()
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.heartbeat = "delayed"
        self.flash: Optional[str] = None  # "pump" | "dump" while an alert flash is active
        self.side = "right"
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Hover or click to open  |  Alt+T")

    def enterEvent(self, event: Any) -> None:
        self.hover_entered.emit()
        super().enterEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()

    def current_color(self) -> str:
        if self.flash == "pump":
            return "#3FB950"
        if self.flash == "dump":
            return "#F85149"
        return HEARTBEAT_COLORS.get(self.heartbeat, "#D29922")

    def paintEvent(self, _event: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        color = QColor(self.current_color())
        flashing = self.flash is not None
        # glow
        glow = QColor(color)
        glow.setAlpha(150 if flashing else 60)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect(0, 0, int(w), int(h), w / 2.0, w / 2.0)
        body = QColor(color) if flashing else QColor(13, 17, 23, 215)
        p.setBrush(body)
        pen = QPen(color, 1.2)
        p.setPen(pen)
        p.drawRoundedRect(1, 1, int(w - 2), int(h - 2), (w - 2) / 2.0, (w - 2) / 2.0)
        # heartbeat dot
        r = max(2.0, min(3.5, w / 2.0 - 1.0))
        p.setPen(Qt.PenStyle.NoPen)
        dot = QColor("#0D1117") if flashing else QColor(color)
        p.setBrush(dot)
        cx, cy = w / 2.0, h / 2.0
        p.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
        # subtle grip ticks above/below the dot
        if not flashing and h > 60:
            tick = QColor(color)
            tick.setAlpha(120)
            p.setPen(QPen(tick, 1.0))
            for dy in (-18, -12, 12, 18):
                p.drawLine(int(cx - 1), int(cy + dy), int(cx + 1), int(cy + dy))
        p.end()


class TelemetryWidget(QWidget):
    """Main 4-zone frameless Windows desktop telemetry widget."""

    currencies_ready = Signal(object)
    fed_ready = Signal(object)
    bonds_ready = Signal(object)
    crypto_tick_ready = Signal(object)
    crypto_status_ready = Signal(str, str)
    funding_ready = Signal(object)
    alert_fired = Signal(object)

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
        pal = self.palette()
        pal.setColor(pal.ColorRole.Window, QColor("#0D1117"))
        pal.setColor(pal.ColorRole.Base, QColor("#0D1117"))
        self.setPalette(pal)

        self._apply_window_flags(initial=True)
        self._build_ui()
        self._setup_shortcuts()
        self._setup_tray()
        self._restore_geometry_clamped()

        # Connect signals
        self.currencies_ready.connect(self._on_currencies_payload)
        self.fed_ready.connect(self._on_fed_payload)
        self.bonds_ready.connect(self._on_bonds_payload)
        self.crypto_tick_ready.connect(self._queue_crypto_tick)
        self.crypto_status_ready.connect(self._on_crypto_status)
        self.funding_ready.connect(self._on_funding_rates)
        self.alert_fired.connect(self._on_alert_event)

        # Throttled UI batch timer (100-250ms guardrail)
        self._batch_timer = QTimer(self)
        self._batch_timer.timeout.connect(self._flush_crypto_ticks)
        self._batch_timer.start(int(config["ui"].get("tick_batch_ms", 150)))

        # 1-second timer for FOMC & Macro event countdowns
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_countdowns)
        self._clock_timer.start(1000)
        self._update_countdowns()
        self._apply_typography()
        self._setup_edge_dock()
        self._adapt_macro_banner()
        self._apply_panel_sizes()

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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.root_frame = QFrame()
        self.root_frame.setObjectName("RootFrame")
        root_lay = QVBoxLayout(self.root_frame)
        root_lay.setContentsMargins(10, 8, 10, 8)
        root_lay.setSpacing(8)
        outer.addWidget(self.root_frame)

        # ---- Top Control Bar ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        self.top_bar = top_bar

        title = QLabel("FINANCIAL TELEMETRY")
        self.title_lbl = title
        title.setStyleSheet("font-size: 13px; font-weight: 800; color: #D4AF37; letter-spacing: 0.6px;")
        top_bar.addWidget(title)

        self.compact_summary_lbl = QLabel("")
        self.compact_summary_lbl.setStyleSheet("color: #9CC2FF; font-weight: 600; font-size: 12px;")
        self.compact_summary_lbl.setVisible(False)
        top_bar.addWidget(self.compact_summary_lbl)

        top_bar.addStretch()

        # Profile switcher
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(["Full 4-Zone", "Macro Focus", "Crypto Scalping"])
        cur_prof = str(self.config["window"].get("profile", "Full 4-Zone"))
        idx = self.profile_combo.findText(cur_prof)
        if idx >= 0:
            self.profile_combo.setCurrentIndex(idx)
        self.profile_combo.currentTextChanged.connect(self._apply_profile)
        top_bar.addWidget(self.profile_combo)

        # Opacity slider
        op_lbl = QLabel("Op")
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

        # Panic Mute toggle
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setObjectName("DangerBtn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setChecked(bool(self.config["alerts"].get("muted", False)))
        self.mute_btn.setToolTip("Panic Mute Audio Alerts (Ctrl+Shift+M)")
        self.mute_btn.toggled.connect(self._toggle_mute)
        top_bar.addWidget(self.mute_btn)

        # Snap-to-corner button
        snap_btn = QPushButton("Snap")
        snap_btn.setStyleSheet(MENU_BTN_QSS)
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

        # Edge-dock controls
        self.heartbeat_dot = HeartbeatDot()
        self.heartbeat_dot.setToolTip("Telemetry heartbeat")
        top_bar.addWidget(self.heartbeat_dot)

        # Prominent Left / Right placement toggle (works in Edge-Dock and Floating modes)
        self.side_group = QWidget()
        sg = QHBoxLayout(self.side_group)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setSpacing(2)
        self.side_left_btn = QPushButton("Left")
        self.side_left_btn.setIcon(make_icon("collapse_left"))
        self.side_left_btn.setIconSize(QSize(14, 14))
        self.side_right_btn = QPushButton("Right")
        self.side_right_btn.setIcon(make_icon("collapse_right"))
        self.side_right_btn.setIconSize(QSize(14, 14))
        for b, sd in ((self.side_left_btn, "left"), (self.side_right_btn, "right")):
            b.setCheckable(True)
            b.setStyleSheet("padding: 3px 7px; font-weight: 700;")
            b.setToolTip(f"Place the widget on the {sd} side of the screen")
            b.clicked.connect(lambda _c=False, x=sd: self.set_dock_side(x))
            sg.addWidget(b)
        self.side_btn = self.side_left_btn  # backward-compatible alias
        top_bar.addWidget(self.side_group)

        self.mode_btn = QPushButton("Float")
        self.mode_btn.setStyleSheet("padding: 3px 6px;")
        self.mode_btn.setToolTip("Switch Edge-Dock / Floating mode")
        self.mode_btn.clicked.connect(self._toggle_dock_mode)
        top_bar.addWidget(self.mode_btn)

        self.pin_open_btn = QPushButton()
        self.pin_open_btn.setCheckable(True)
        style_icon_button(self.pin_open_btn, "pin")
        self.pin_open_btn.setToolTip("Pin Open: pause auto-hide while trading (not Always-on-Top)")
        self.pin_open_btn.toggled.connect(self._toggle_pin_open)
        top_bar.addWidget(self.pin_open_btn)

        self.collapse_btn = QPushButton()
        style_icon_button(self.collapse_btn, "collapse_right")
        self.collapse_btn.setToolTip("Collapse to edge handle (Alt+T)")
        self.collapse_btn.clicked.connect(lambda: self.collapse_drawer(animated=True))
        top_bar.addWidget(self.collapse_btn)

        # v2 Settings (order, layout, fonts, sound, backup)
        self.settings_btn = QPushButton()
        style_icon_button(self.settings_btn, "settings")
        self.settings_btn.setToolTip("Settings: watchlist order, size, fonts, sound, backup")
        self.settings_btn.clicked.connect(self._open_settings)
        top_bar.addWidget(self.settings_btn)

        self.more_btn = QPushButton()
        style_icon_button(self.more_btn, "more")
        self.more_btn.setToolTip("More controls: profile, pin, strip, ghost, mute, snap")
        self.more_menu = QMenu(self)
        self.more_btn.setMenu(self.more_menu)
        self.more_btn.setVisible(False)
        top_bar.addWidget(self.more_btn)

        # Refresh / Minimize / Close
        ref_btn = QPushButton()
        style_icon_button(ref_btn, "refresh")
        self.refresh_btn = ref_btn
        ref_btn.setToolTip("Refresh feeds now")
        ref_btn.clicked.connect(lambda: self.on_manual_refresh() if self.on_manual_refresh else None)
        top_bar.addWidget(ref_btn)

        min_btn = QPushButton()
        style_icon_button(min_btn, "minimize")
        self.min_btn = min_btn
        min_btn.setToolTip("Hide to System Tray")
        min_btn.clicked.connect(self.hide)
        top_bar.addWidget(min_btn)

        close_btn = QPushButton()
        style_icon_button(close_btn, "close")
        self.close_btn = close_btn
        close_btn.clicked.connect(self._quit_app)
        top_bar.addWidget(close_btn)

        root_lay.addLayout(top_bar)

        # Secondary control row (used in narrow Edge-Dock sidebar)
        self.ctrl_row2_widget = QWidget()
        self.ctrl_row2 = QHBoxLayout(self.ctrl_row2_widget)
        self.ctrl_row2.setContentsMargins(0, 0, 0, 0)
        self.ctrl_row2.setSpacing(4)
        root_lay.addWidget(self.ctrl_row2_widget)

        # Dedicated full-width Left / Right placement row (always visible, both modes)
        self.side_row_widget = QWidget()
        sr = QHBoxLayout(self.side_row_widget)
        sr.setContentsMargins(0, 0, 0, 0)
        sr.setSpacing(4)
        sr.addWidget(self.side_group, 1)
        self.side_left_btn.setMinimumHeight(26)
        self.side_right_btn.setMinimumHeight(26)
        root_lay.addWidget(self.side_row_widget)
        self._secondary_ctrls: List[QWidget] = [
            self.profile_combo, op_lbl, self.opacity_slider, self.pin_btn,
            self.strip_btn, self.ghost_btn, self.mute_btn, snap_btn,
        ]
        self._chrome_mode: Optional[str] = None

        # ---- Macro Event Countdown Banner ----
        self.macro_banner = QFrame()
        self.macro_banner.setObjectName("MacroBanner")
        mb_lay = QHBoxLayout(self.macro_banner)
        self.macro_banner_layout = mb_lay
        mb_lay.setContentsMargins(10, 4, 10, 4)
        self.macro_event_lbl = QLabel("Next Macro Event: --")
        self.macro_event_lbl.setWordWrap(True)
        self.macro_event_lbl.setMinimumWidth(60)
        self.macro_event_lbl.setStyleSheet("color: #E3B341; font-weight: 700; font-size: 11px;")
        mb_lay.addWidget(self.macro_event_lbl)
        mb_lay.addStretch()
        self.alert_pulse_lbl = QLabel("")
        self.alert_pulse_lbl.setWordWrap(True)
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
        self.grid.setRowStretch(0, 1)
        self.grid.setRowStretch(1, 1)
        self.zones_scroll = QScrollArea()
        self.zones_scroll.setWidgetResizable(True)
        self.zones_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.zones_scroll.setWidget(self.grid_container)
        self.zones_scroll.setFrameShape(QFrame.Shape.NoFrame)
        for wdg in (self.zones_scroll, self.zones_scroll.viewport(), self.grid_container):
            wdg.setAutoFillBackground(False)
            wdg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.zones_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        self.zones_scroll.viewport().setStyleSheet("background: transparent; border: none;")
        self.grid_container.setStyleSheet("background: transparent; border: none;")
        root_lay.addWidget(self.zones_scroll, 1)
        self._layout_mode: Optional[str] = None
        self._apply_zone_layout()

        # Bottom resize grip row
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(2, 0, 0, 0)
        self.footer_lbl = QLabel("Ctrl+Shift+M: Panic Mute  |  Ctrl+Shift+G: Ghost Click-Through")
        self.footer_lbl.setWordWrap(False)
        self.footer_lbl.setMinimumWidth(20)
        self.footer_lbl.setStyleSheet("color: #6E7681; font-size: 10px;")
        grip_row.addWidget(self.footer_lbl)
        grip_row.addStretch()
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(14, 14)
        grip_row.addWidget(self.size_grip)
        root_lay.addLayout(grip_row)

        self._apply_profile(cur_prof)
        self._adapt_chrome_for_mode()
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
        lbl = QLabel("1. GLOBAL CURRENCIES INDEX")
        self._zone_titles = [(lbl, "1. GLOBAL CURRENCIES INDEX", "1. CURRENCIES")]
        lbl.setStyleSheet("font-weight: 800; color: #79C0FF; font-size: 11px;")
        self.fx_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.fx_badge)
        lay.addLayout(hdr)

        self.fx_rows_layout = QVBoxLayout()
        self.fx_rows_layout.setSpacing(5)
        placeholder = QLabel("Loading DXY & major FX pairs...")
        placeholder.setMinimumWidth(20)
        placeholder.setStyleSheet("color: #8B949E;")
        self.fx_rows_layout.addWidget(placeholder)
        lay.addLayout(self.fx_rows_layout)
        lay.addStretch()
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        return card

    # ---- Zone 2: Fed Rate Monitor ----
    def _build_zone2_fed(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel("2. FED RATE MONITOR")
        self._zone_titles.append((lbl, "2. FED RATE MONITOR", "2. FED RATE"))
        lbl.setStyleSheet("font-weight: 800; color: #D2A8FF; font-size: 11px;")
        self.fed_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.fed_badge)
        lay.addLayout(hdr)

        rate_row = QHBoxLayout()
        self.fed_range_lbl = QLabel("--% - --%")
        self.fed_range_lbl.setStyleSheet("font-size: 20px; font-weight: 800; color: #F0F6FC;")
        rate_row.addWidget(self.fed_range_lbl)
        rate_row.addStretch()
        self.fomc_cd_lbl = QLabel("Next FOMC: --")
        self.fomc_cd_lbl.setStyleSheet("color: #E3B341; font-weight: 700; font-size: 11px;")
        rate_row.addWidget(self.fomc_cd_lbl)
        lay.addLayout(rate_row)

        self.fed_source_lbl = QLabel("Implied probabilities (FRED + ZQ=F)")
        self.fed_source_lbl.setMinimumWidth(20)
        self.fed_source_lbl.setStyleSheet("color: #8B949E; font-size: 10px;")
        lay.addWidget(self.fed_source_lbl)

        self.prob_bars: Dict[str, tuple[QProgressBar, QLabel]] = {}
        for key, title, color in [
            ("cut", "Cut (-25bp)", "#3FB950"),
            ("hold", "Hold", "#58A6FF"),
            ("hike", "Hike (+25bp)", "#F85149"),
        ]:
            row = QHBoxLayout()
            t_lbl = QLabel(title)
            t_lbl.setFixedWidth(92)
            bar = QProgressBar()
            bar.setMinimumWidth(24)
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
            self._prob_titles = getattr(self, "_prob_titles", []) + [t_lbl]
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
        lbl = QLabel("3. USA GOVERNMENT BONDS")
        self._zone_titles.append((lbl, "3. USA GOVERNMENT BONDS", "3. US BONDS"))
        lbl.setStyleSheet("font-weight: 800; color: #FFA657; font-size: 11px;")
        self.bonds_badge = StatusBadge("RECONNECTING")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.bonds_badge)
        lay.addLayout(hdr)

        self.bond_cards_grid = QGridLayout()
        self.bond_cards_grid.setSpacing(6)
        self.bond_labels: Dict[str, tuple[QLabel, QLabel]] = {}
        self._bond_cards: List[QFrame] = []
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
            box.setMinimumHeight(76)
            box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            bl.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
            self._bond_cards.append(box)
            self.bond_cards_grid.addWidget(box, idx // 2, idx % 2)
            self.bond_labels[tenor] = (val, bps)
        lay.addLayout(self.bond_cards_grid)

        # 2Y-10Y Spread indicator
        self.spread_frame = QFrame()
        self.spread_frame.setMinimumWidth(0)
        self.spread_frame.setStyleSheet(
            "background: rgba(20, 30, 44, 220); border: 1px solid #30363D; border-radius: 8px;"
        )
        sp_lay = QHBoxLayout(self.spread_frame)
        sp_lay.setContentsMargins(8, 5, 8, 5)
        sp_title = QLabel("2Y-10Y Spread:")
        sp_title.setMinimumWidth(20)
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
        lay.addStretch()
        return card

    # ---- Zone 4: Live Crypto Watchlist & Rapid-Move Alerts ----
    def _build_zone4_crypto(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ZoneCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel("4. LIVE CRYPTO & RAPID ALERTS")
        self._zone_titles.append((lbl, "4. LIVE CRYPTO & RAPID ALERTS", "4. CRYPTO & ALERTS"))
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
        self._coins_btn = coins_btn
        coins_btn.clicked.connect(self._open_coin_selector)
        cfg_btn = QPushButton("Alerts")
        cfg_btn.setIcon(make_icon("settings"))
        cfg_btn.setIconSize(QSize(14, 14))
        cfg_btn.clicked.connect(self._open_alert_settings)
        test_pump_btn = QPushButton("Test")
        test_pump_btn.setIcon(make_icon("up", "#3FB950"))
        test_pump_btn.setIconSize(QSize(12, 12))
        test_pump_btn.setToolTip("Test Rapid Pump ascending double-chime")
        test_pump_btn.clicked.connect(lambda: self._test_alert_sound("pump"))
        test_dump_btn = QPushButton("Test")
        test_dump_btn.setIcon(make_icon("down", "#F85149"))
        test_dump_btn.setIconSize(QSize(12, 12))
        test_dump_btn.setToolTip("Test Rapid Dump descending double-tone")
        test_dump_btn.clicked.connect(lambda: self._test_alert_sound("dump"))
        self.log_btn = QPushButton("Log (0)")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self._toggle_alert_drawer)
        self._zone4_tools = [coins_btn, cfg_btn, test_pump_btn, test_dump_btn, self.log_btn]
        for b in self._zone4_tools:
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
        self.crypto_rows_layout.setSpacing(4)
        self.crypto_rows_layout.addStretch()
        scroll.setWidget(self.crypto_list_widget)
        lay.addWidget(scroll, 1)

        # Collapsible Alert Log drawer
        self.alert_drawer = QListWidget()
        self.alert_drawer.setMaximumHeight(92)
        self.alert_drawer.setVisible(False)
        self.alert_drawer.setStyleSheet(
            "QListWidget { background: #0B0F15; border: 1px solid #30363D; border-radius: 6px; font-size: 11px; }"
        )
        lay.addWidget(self.alert_drawer)

        self._rebuild_crypto_rows(ordered_watchlist(self.config))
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
            rl.setContentsMargins(8, 4, 8, 4)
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
                "sym": sym_lbl,
                "price": price_lbl,
                "chg": chg_lbl,
                "fund": fund_lbl,
            }

    # ---- Shortcuts & Tray ----
    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Shift+M"), self, activated=lambda: self.mute_btn.toggle())
        QShortcut(QKeySequence("Ctrl+Shift+G"), self, activated=lambda: self.ghost_btn.toggle())
        self.dock_shortcut = QShortcut(QKeySequence("Alt+T"), self, activated=self.toggle_drawer)
        self.dock_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._hotkey_filter = _WinGlobalHotkeyFilter(
            on_mute=lambda: self.mute_btn.toggle(),
            on_ghost=lambda: self.ghost_btn.toggle(),
            on_dock_toggle=self.toggle_drawer,
        )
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
        menu.addAction("Toggle Panic Mute", lambda: self.mute_btn.toggle())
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
            row.setMinimumHeight(28)
            row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 5, 8, 5)
            rl.setSizeConstraint(QHBoxLayout.SizeConstraint.SetMinimumSize)
            name = QLabel(q.label)
            name.setFixedWidth(74)
            name.setStyleSheet("font-weight: 700; color: #E6EDF3;")
            price = QLabel(f"{q.price:.{q.decimals}f}")
            price.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            price.setStyleSheet("font-weight: 700; color: #F0F6FC;")
            pos = q.change_pct_24h >= 0
            arrow = "+" if pos else "-"
            color = "#3FB950" if pos else "#F85149"
            chg = QLabel(f"{q.change_pct_24h:+.2f}%")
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
        if hasattr(self, "zones_scroll"):
            self.zone1.layout().activate()
            self._apply_panel_sizes()

    @Slot(object)
    def _on_fed_payload(self, payload: PanelPayload) -> None:
        ts_str = datetime.fromtimestamp(payload.updated_at).strftime("%H:%M:%S")
        self.fed_badge.set_status(payload.status, f"{payload.source} @ {ts_str}")
        snap: Optional[FedRateSnapshot] = payload.data
        if not snap:
            return
        self.fed_range_lbl.setText(f"{snap.lower_bound:.2f}% - {snap.upper_bound:.2f}%")
        imp_txt = f"  |  Implied: {snap.implied_rate:.2f}%" if snap.implied_rate is not None else ""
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
                arrow = "+" if bq.change_bps > 0 else ("-" if bq.change_bps < 0 else "=")
                bps_lbl.setText(f"{bq.change_bps:+.1f} bps")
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
        if hasattr(self, "heartbeat_dot"):
            self._set_heartbeat(self._map_feed_status(status))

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
            arrow = "+" if tick.change_pct_24h >= 0 else "-"
            row["chg"].setText(f"{tick.change_pct_24h:+.2f}%")
            row["chg"].setStyleSheet(f"font-weight: 700; color: {c_color};")

            if coin == "BTC":
                self._last_btc_str = f"BTC {price_fmt} ({tick.change_pct_24h:+.2f}%)"
                self._refresh_compact_summary()

    @Slot(object)
    def _on_alert_event(self, event: AlertEvent) -> None:
        if hasattr(self, "edge_handle") and self.is_collapsed():
            self.flash_handle(event.direction, 2000)
        is_pump = event.direction == "pump"
        color = "#3FB950" if is_pump else "#F85149"
        bg = "rgba(20, 60, 36, 230)" if is_pump else "rgba(75, 22, 26, 230)"
        icon = "PUMP" if is_pump else "DUMP"
        line = f"[{event.time_str}] {event.coin} {icon} {event.pct_change:+.2f}% (${event.to_price:,.2f})"
        self.alert_drawer.insertItem(0, line)
        while self.alert_drawer.count() > 50:
            self.alert_drawer.takeItem(self.alert_drawer.count() - 1)
        self.log_btn.setText(f"Log ({self.alert_drawer.count()})")

        # Visual pulse in macro banner + coin row
        self.alert_pulse_lbl.setText(f"{event.coin} {icon} {event.pct_change:+.2f}%")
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
        self._macro_event_name = ev_name
        self._macro_event_cd = format_countdown(ev_dt, now)
        self._refresh_macro_banner_text()

    def _refresh_compact_summary(self) -> None:
        self.compact_summary_lbl.setText(f"  {self._last_dxy_str}  |  {self._last_10y_str}  |  {self._last_btc_str}")

    # ---- Controls & Layout Profiles ----
    def _apply_profile(self, profile_name: str) -> None:
        self.config["window"]["profile"] = profile_name
        if profile_name == "Macro Focus":
            self.zone1.setVisible(True)
            self.zone2.setVisible(True)
            self.zone3.setVisible(True)
            self.zone4.setVisible(False)
        elif profile_name == "Crypto Scalping":
            self.zone1.setVisible(False)
            self.zone2.setVisible(False)
            self.zone3.setVisible(False)
            self.zone4.setVisible(True)
        else:
            self.zone1.setVisible(True)
            self.zone2.setVisible(True)
            self.zone3.setVisible(True)
            self.zone4.setVisible(True)
        self._persist_config()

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

    def _toggle_mute(self, checked: bool) -> None:
        self.config["alerts"]["muted"] = bool(checked)
        self.alert_engine.set_muted(checked)
        self.mute_btn.setText("MUTED" if checked else "Mute")
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is not None and hasattr(dlg, "mute_check"):
            dlg.sync_sound_controls()
        self._persist_config()

    def _toggle_compact_strip(self, checked: bool) -> None:
        # Showing the zones again lets the layout shrink the window, so capture first.
        restore_h = self._full_height
        self.config["window"]["compact_strip"] = bool(checked)
        self.grid_container.setVisible(not checked)
        self.zones_scroll.setVisible(not checked)
        self.ctrl_row2_widget.setVisible((not checked) and self._is_edge_mode())
        self.side_row_widget.setVisible(not checked)
        self.macro_banner.setVisible(not checked)
        self.footer_lbl.setVisible(not checked)
        self.compact_summary_lbl.setVisible(checked)
        if checked:
            self._full_height = max(440, self.height())
            self.resize(self.width(), 58)
        else:
            target_h = restore_h
            self.resize(self.width(), target_h)
            self._full_height = target_h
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
            picked = dlg.get_selected()
            prev = ordered_watchlist(self.config)
            chosen = [c for c in prev if c in picked] + [c for c in picked if c not in prev]
            self.config["crypto"]["watchlistOrder"] = list(chosen)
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
            edges = self._resize_edges_at(event.position().toPoint())
            if edges:
                self._resize_state = (edges, QRect(self.geometry()), event.globalPosition().toPoint())
                event.accept()
                return
            if self._is_edge_mode():
                event.accept()  # docked drawer stays glued to the screen edge
                return
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: Any) -> None:
        state = getattr(self, "_resize_state", None)
        if state is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self._apply_interactive_resize(event.globalPosition().toPoint())
            event.accept()
            return
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self.setCursor(self._cursor_for_edges(self._resize_edges_at(event.position().toPoint())))

    def mouseReleaseEvent(self, event: Any) -> None:
        if getattr(self, "_resize_state", None) is not None:
            self._resize_state = None
            self._persist_config()
            event.accept()
            return
        if self._is_edge_mode():
            event.accept()
            return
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
        if getattr(self, "_collapsed", False) and hasattr(self, "edge_handle"):
            self.edge_handle.setGeometry(0, 0, self.width(), self.height())
        if hasattr(self, "more_btn") and hasattr(self, "_secondary_ctrls"):
            self._adapt_floating_header()
        if hasattr(self, "_zone_titles") and self._crypto_rows:
            narrow = self._is_edge_mode() and self.width() < 300
            if narrow != getattr(self, "_narrow_rows", None):
                self._narrow_rows = narrow
                self._adapt_zone_density()
        if hasattr(self, "macro_banner_layout"):
            self._adapt_macro_banner()
            self._apply_panel_sizes()
        if not self.config["window"].get("compact_strip", False):
            self._full_height = self.height()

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


    # ======================= v2.0: ordering, layout, typography =======================
    def _is_edge_mode(self) -> bool:
        return str(self.config.get("dock", {}).get("mode", "edge")) == "edge"

    def _max_dock_height(self) -> int:
        screen = self.screen() or QApplication.primaryScreen()
        sh = screen.availableGeometry().height() if screen else 1080
        return max(300, int(sh * 0.9))

    def _apply_zone_layout(self) -> None:
        """Edge mode: vertical stack in a scroll area. Floating: classic 2x2 grid."""
        mode = "edge" if self._is_edge_mode() else "floating"
        if mode == self._layout_mode:
            return
        self._layout_mode = mode
        zones = [self.zone1, self.zone2, self.zone3, self.zone4]
        for z in zones:
            self.grid.removeWidget(z)
        if mode == "edge":
            # Crypto watchlist first in the narrow sidebar, then macro zones
            for i, z in enumerate([self.zone4, self.zone1, self.zone2, self.zone3]):
                self.grid.addWidget(z, i, 0)
                z.setMinimumHeight(150 if z is not self.zone4 else 220)
            self.grid.setColumnStretch(0, 1)
            self.grid.setColumnStretch(1, 0)
        else:
            self.grid.addWidget(self.zone1, 0, 0)
            self.grid.addWidget(self.zone2, 0, 1)
            self.grid.addWidget(self.zone3, 1, 0)
            self.grid.addWidget(self.zone4, 1, 1)
            for z in zones:
                z.setMinimumHeight(0)
            self.grid.setColumnStretch(0, 1)
            self.grid.setColumnStretch(1, 1)
        for z in zones:
            z.setVisible(True)
        self._apply_profile(str(self.config["window"].get("profile", "Full 4-Zone")))

    def set_watchlist_order(self, order: List[str]) -> None:
        current = ordered_watchlist(self.config)
        cleaned = [c.upper() for c in order if c.upper() in current]
        cleaned += [c for c in current if c not in cleaned]
        if not cleaned:
            return
        self.config["crypto"]["watchlistOrder"] = list(cleaned)
        self.config["crypto"]["selected_coins"] = list(cleaned)
        self._rebuild_crypto_rows(cleaned)
        self._persist_config()

    def move_coin(self, coin: str, delta: int) -> bool:
        order = ordered_watchlist(self.config)
        coin = coin.upper()
        if coin not in order:
            return False
        i = order.index(coin)
        j = i + delta
        if j < 0 or j >= len(order):
            return False
        order[i], order[j] = order[j], order[i]
        self.set_watchlist_order(order)
        return True

    def rendered_coin_order(self) -> List[str]:
        """Coins in the order their rows currently appear in Zone 4."""
        out: List[str] = []
        frames = {id(v["frame"]): c for c, v in self._crypto_rows.items()}
        for i in range(self.crypto_rows_layout.count()):
            w = self.crypto_rows_layout.itemAt(i).widget()
            if w is not None and id(w) in frames:
                out.append(frames[id(w)])
        return out

    def set_dimensions(self, width: Optional[int] = None, height: Optional[int] = None) -> None:
        win = self.config["window"]
        w = int(width if width is not None else self.width())
        h = int(height if height is not None else win.get("height", self.height()))
        if self._is_edge_mode():
            w = max(240, min(420, w))
        else:
            w = max(FLOAT_MIN_WIDTH, min(1100, w))
        h = max(300, min(self._max_dock_height(), h))
        win["width"] = w
        win["height"] = h
        self._full_height = h
        if self._is_edge_mode() and not getattr(self, "_collapsed", False):
            if not win.get("compact_strip", False):
                target = self.expanded_geometry()
                self.setGeometry(target)
            else:
                self.resize(w, self.height())
                self._place_expanded(animated=False)
        elif not win.get("compact_strip", False):
            self.resize(w, h)
        else:
            self.resize(w, self.height())
        self._sync_size_controls()
        self._persist_config()

    def _sync_size_controls(self) -> None:
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is None:
            return
        win = self.config["window"]
        for slider, val in ((dlg.width_slider, int(win["width"])), (dlg.height_slider, int(win["height"]))):
            slider.blockSignals(True)
            slider.setValue(max(slider.minimum(), min(slider.maximum(), val)))
            slider.blockSignals(False)
        dlg.refresh_size_ranges()

    def apply_typography(self, **changes: Any) -> None:
        typo = self.config.setdefault("typography", {})
        typo.update({k: v for k, v in changes.items() if v is not None})
        normalize_config(self.config, self.config)
        self._apply_typography()
        self._persist_config()

    def _apply_typography(self) -> None:
        typo = self.config.get("typography", {})
        fam = str(typo.get("fontFamily", "Segoe UI"))
        size = int(typo.get("fontSize", 11))
        weight = int(typo.get("fontWeight", 500))
        pad = int(typo.get("rowPadding", 5))
        font = QFont(fam)
        font.setPointSize(size)
        font.setWeight(QFont.Weight(weight) if weight in (400, 500, 600, 700) else QFont.Weight.Medium)
        self.setFont(font)
        base_stack = f'"{fam}", "Segoe UI", sans-serif'
        self.setStyleSheet(
            DARK_QSS
            + f'\nQWidget {{ font-family: {base_stack}; font-size: {size}pt; font-weight: {weight}; }}\n'
        )
        numeric_css = f"font-family: {MONO_STACK}; font-size: {size}pt; font-weight: {weight};"
        for row in self._crypto_rows.values():
            rl = row["frame"].layout()
            rl.setContentsMargins(8, pad, 8, pad)
            row["price"].setStyleSheet(numeric_css + " color: #E6EDF3;")
            row["chg"].setStyleSheet(numeric_css + " color: #8B949E;")
            row["sym"].setStyleSheet(f"font-weight: {max(weight, 600)}; color: #F0F6FC;")
        self._row_padding = pad
        if hasattr(self, "_zone_titles"):
            self._adapt_zone_density()

    def _open_settings(self) -> None:
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is None:
            dlg = SettingsDialog(self)
            self._settings_dialog = dlg
        else:
            dlg.refresh_order_list()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def apply_full_config(self, cfg: Dict[str, Any]) -> None:
        """Replace live config (e.g. after import) and refresh every dependent control."""
        self.config.clear()
        self.config.update(cfg)
        normalize_config(self.config, self.config)
        self.alert_engine.update_settings(self.config["alerts"])
        self._rebuild_crypto_rows(ordered_watchlist(self.config))
        self._layout_mode = None
        self._apply_zone_layout()
        self.set_dimensions(self.config["window"]["width"], self.config["window"]["height"])
        self._apply_typography()
        self.opacity_slider.setValue(int(round(float(self.config["window"]["opacity"]) * 100)))
        self.mute_btn.setChecked(bool(self.config["alerts"].get("muted", False)))
        if self.on_coins_changed:
            self.on_coins_changed(ordered_watchlist(self.config))
        self._persist_config()

    def _resize_edges_at(self, pos: QPoint) -> str:
        """Return edges ('l','r','t','b' combos) under pos for interactive resizing."""
        if getattr(self, "_collapsed", False) or self.config["window"].get("compact_strip", False):
            return ""
        m = 8
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        edges = ""
        if self._is_edge_mode():
            # Only the inner edge (away from the screen edge) resizes width; top/bottom resize height
            if self._dock_side() == "right" and x <= m:
                edges += "l"
            elif self._dock_side() == "left" and x >= w - m:
                edges += "r"
        else:
            if x <= m:
                edges += "l"
            elif x >= w - m:
                edges += "r"
        if y <= m:
            edges += "t"
        elif y >= h - m:
            edges += "b"
        return edges

    def _inner_edge_hit(self, pos: QPoint) -> bool:
        return bool(self._resize_edges_at(pos))

    def _cursor_for_edges(self, edges: str) -> Qt.CursorShape:
        if edges in ("lt", "rb"):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in ("rt", "lb"):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in ("l", "r"):
            return Qt.CursorShape.SizeHorCursor
        if edges in ("t", "b"):
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _apply_interactive_resize(self, gpos: QPoint) -> None:
        edges, start_geo, start_g = self._resize_state
        dx = gpos.x() - start_g.x()
        dy = gpos.y() - start_g.y()
        w, h = start_geo.width(), start_geo.height()
        if "l" in edges:
            w -= dx
        elif "r" in edges:
            w += dx
        if "t" in edges:
            h -= dy
        elif "b" in edges:
            h += dy
        win = self.config["window"]
        if self._is_edge_mode():
            w = max(240, min(420, int(w)))
        else:
            w = max(FLOAT_MIN_WIDTH, min(1100, int(w)))
        h = max(300, min(self._max_dock_height(), int(h)))
        if self._is_edge_mode():
            win["width"] = w
            if "t" in edges or "b" in edges:
                win["height"] = h
            self.set_dimensions(width=w, height=win["height"])
            return
        # Floating: keep the opposite edge anchored
        nx, ny = start_geo.x(), start_geo.y()
        if "l" in edges:
            nx = start_geo.right() - w + 1
        if "t" in edges:
            ny = start_geo.bottom() - h + 1
        win["width"] = w
        win["height"] = h
        self._full_height = h
        self.setGeometry(nx, ny, w, h)
        win["x"], win["y"] = nx, ny
        self._sync_size_controls()


    def _adapt_chrome_for_mode(self) -> None:
        """Edge sidebar is narrow: move secondary controls to a second row and shrink labels."""
        mode = "edge" if self._is_edge_mode() else "floating"
        if mode == self._chrome_mode:
            return
        self._chrome_mode = mode
        target = self.ctrl_row2 if mode == "edge" else self.top_bar
        for wdg in self._secondary_ctrls:
            self.top_bar.removeWidget(wdg)
            self.ctrl_row2.removeWidget(wdg)
        if mode == "edge":
            # Secondary controls stay reachable through the More menu (kept hidden here)
            for wdg in self._secondary_ctrls:
                wdg.hide()
            self.title_lbl.setText("TELEMETRY")
            self.profile_combo.setMaximumWidth(118)
        else:
            # reinsert before settings button
            idx = self.top_bar.indexOf(self.settings_btn)
            for off, wdg in enumerate(self._secondary_ctrls):
                self.top_bar.insertWidget(idx + off, wdg)
                wdg.show()
            self.title_lbl.setText("FINANCIAL TELEMETRY")
            self.profile_combo.setMaximumWidth(16777215)
        # Edge sidebar: dock controls live on the second row so the header never overlaps
        dock_ctrls = [self.heartbeat_dot, self.mode_btn, self.pin_open_btn, self.collapse_btn]
        for wdg in dock_ctrls:
            self.top_bar.removeWidget(wdg)
            self.ctrl_row2.removeWidget(wdg)
        if mode == "edge":
            for wdg in dock_ctrls:
                self.ctrl_row2.addWidget(wdg)
            self.ctrl_row2.addStretch()
        else:
            idx = self.top_bar.indexOf(self.settings_btn)
            for off, wdg in enumerate(dock_ctrls):
                self.top_bar.insertWidget(idx + off, wdg)
        self.ctrl_row2_widget.setVisible(mode == "edge")
        self.more_btn.setVisible(mode == "edge")
        self._rebuild_more_menu()
        for b in getattr(self, "_zone4_tools", []):
            b.setStyleSheet("padding: 3px 4px; font-size: 10px;" if mode == "edge" else "")
        if hasattr(self, "footer_lbl"):
            self.footer_lbl.setText("Alt+T Dock | Ctrl+Shift+M Mute | Ctrl+Shift+G Ghost")
            self.footer_lbl.setStyleSheet(
                "color: #6E7681; font-size: 9px;" if mode == "edge" else "color: #6E7681; font-size: 10px;"
            )
        for z in (self.zone1, self.zone2, self.zone3, self.zone4):
            z.setMinimumWidth(0)
        self.setMinimumWidth(240 if mode == "edge" else FLOAT_MIN_WIDTH)
        self._adapt_zone_density()
        self._adapt_floating_header()
        if hasattr(self, "macro_banner_layout"):
            self._adapt_macro_banner()
            self._apply_panel_sizes()


    def _rebuild_more_menu(self) -> None:
        m = self.more_menu
        m.clear()
        prof = m.addMenu("Profile")
        for name in ["Full 4-Zone", "Macro Focus", "Crypto Scalping"]:
            act = prof.addAction(name)
            act.setCheckable(True)
            act.setChecked(self.profile_combo.currentText() == name)
            act.triggered.connect(lambda _c=False, n=name: self.profile_combo.setCurrentText(n))
        m.addAction("Toggle Always on Top", lambda: self.pin_btn.toggle())
        m.addAction("Toggle Compact Strip", lambda: self.strip_btn.toggle())
        m.addAction("Toggle Ghost Click-Through", lambda: self.ghost_btn.toggle())
        m.addAction("Toggle Panic Mute", lambda: self.mute_btn.toggle())
        snap = m.addMenu("Snap")
        for label, corner in [
            ("Top-Left", "top-left"), ("Top-Right", "top-right"),
            ("Bottom-Left", "bottom-left"), ("Bottom-Right", "bottom-right"),
        ]:
            snap.addAction(label, lambda _c=False, cr=corner: self.snap_to_corner(cr))
        m.addAction("Settings...", self._open_settings)


    # ======================= v2.0: edge docking, heartbeat, Alt+T =======================
    def _setup_edge_dock(self) -> None:
        self._collapsed = False
        self._anim: Optional[QPropertyAnimation] = None
        self._feed_state = "delayed"
        self._flash_direction: Optional[str] = None
        self.edge_handle = EdgeHandle(self)
        self.edge_handle.hover_entered.connect(lambda: self.expand_drawer(animated=True))
        self.edge_handle.clicked.connect(lambda: self.expand_drawer(animated=True))
        self.edge_handle.hide()
        self._autohide_timer = QTimer(self)
        self._autohide_timer.setSingleShot(True)
        self._autohide_timer.timeout.connect(self._on_autohide_timeout)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_handle_flash)
        self.setMouseTracking(True)
        self.root_frame.setMouseTracking(True)
        dock = self.config.setdefault("dock", {})
        self.pin_open_btn.blockSignals(True)
        self.pin_open_btn.setChecked(bool(dock.get("pinnedOpen", False)))
        self.pin_open_btn.blockSignals(False)
        self._refresh_dock_buttons()
        self._set_heartbeat(self._feed_state)
        if self._is_edge_mode():
            self._place_expanded(animated=False)

    def is_collapsed(self) -> bool:
        return bool(getattr(self, "_collapsed", False))

    def _screen_rect(self) -> QRect:
        screen = self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

    def _dock_side(self) -> str:
        return str(self.config.get("dock", {}).get("dockSide", "right"))

    def expanded_geometry(self) -> QRect:
        avail = self._screen_rect()
        win = self.config["window"]
        w = max(240, min(420, int(win.get("width", 360))))
        h = max(300, min(int(avail.height() * 0.95), int(win.get("height", 760))))
        h = min(h, avail.height())
        x = avail.left() if self._dock_side() == "left" else avail.right() - w + 1
        y = avail.top() + max(0, (avail.height() - h) // 2)
        return QRect(x, y, w, h)

    def collapsed_geometry(self) -> QRect:
        avail = self._screen_rect()
        dock = self.config.get("dock", {})
        hw = max(6, min(16, int(dock.get("handleWidth", 8))))
        hh = max(60, min(400, int(dock.get("handleHeight", 140))))
        hh = min(hh, avail.height())
        x = avail.left() if self._dock_side() == "left" else avail.right() - hw + 1
        y = avail.top() + max(0, (avail.height() - hh) // 2)
        return QRect(x, y, hw, hh)

    def _animate_to(self, target: QRect, animated: bool, on_done: Optional[Callable[[], None]] = None) -> None:
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        dur = int(self.config.get("dock", {}).get("slideDurationMs", 180))
        if not animated or dur <= 0 or not self.isVisible():
            self.setGeometry(target)
            if on_done:
                on_done()
            return
        anim = QPropertyAnimation(self, b"geometry", self)
        anim.setDuration(dur)
        anim.setStartValue(self.geometry())
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if on_done:
            anim.finished.connect(on_done)
        self._anim = anim
        anim.start()

    def _place_expanded(self, animated: bool = False) -> None:
        if not self._is_edge_mode():
            return
        self.setMinimumWidth(240)
        self.setMaximumWidth(16777215)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self._animate_to(self.expanded_geometry(), animated)

    def _show_handle_only(self, show_handle: bool) -> None:
        self.root_frame.setVisible(not show_handle)
        if show_handle:
            self.edge_handle.setGeometry(0, 0, self.width(), self.height())
            self.edge_handle.side = self._dock_side()
            self.edge_handle.show()
            self.edge_handle.raise_()
        else:
            self.edge_handle.hide()

    def collapse_drawer(self, animated: bool = True) -> None:
        if not self._is_edge_mode() or self._collapsed:
            return
        self._autohide_timer.stop()
        self._collapsed = True
        target = self.collapsed_geometry()

        def finish() -> None:
            if self._collapsed:
                self.setMinimumSize(target.size())
                self.setMaximumSize(target.size())
                self.setGeometry(target)
                self._show_handle_only(True)

        # shrink constraints first so the animation can reach handle size
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        self.root_frame.setVisible(False)
        self._animate_to(target, animated, finish)

    def expand_drawer(self, animated: bool = True) -> None:
        if not self._is_edge_mode():
            return
        self._autohide_timer.stop()
        was_collapsed = self._collapsed
        self._collapsed = False
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        self.setMinimumWidth(240)
        self._show_handle_only(False)
        self._animate_to(self.expanded_geometry(), animated and was_collapsed)

    def toggle_drawer(self) -> None:
        """Alt+T: expand/collapse the edge drawer (in floating mode, show/hide the widget)."""
        if not self._is_edge_mode():
            self._toggle_visibility()
            return
        if self._collapsed:
            self.expand_drawer(animated=True)
        else:
            self.collapse_drawer(animated=True)

    def _settings_is_open(self) -> bool:
        for name in ("_settings_dialog",):
            dlg = getattr(self, name, None)
            if dlg is not None and dlg.isVisible():
                return True
        return QApplication.activeModalWidget() is not None

    def _on_autohide_timeout(self) -> None:
        dock = self.config.get("dock", {})
        if not self._is_edge_mode() or self._collapsed:
            return
        if not dock.get("autoHide", True) or dock.get("pinnedOpen", False) or self._settings_is_open():
            return
        if self.underMouse():
            return
        self.collapse_drawer(animated=True)

    def _schedule_autohide(self) -> None:
        dock = self.config.get("dock", {})
        if not self._is_edge_mode() or self._collapsed:
            return
        if not dock.get("autoHide", True) or dock.get("pinnedOpen", False):
            return
        self._autohide_timer.start(int(dock.get("autoHideDelayMs", 600)))

    def enterEvent(self, event: Any) -> None:
        self._autohide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._schedule_autohide()
        super().leaveEvent(event)

    def _toggle_pin_open(self, checked: bool) -> None:
        self.config.setdefault("dock", {})["pinnedOpen"] = bool(checked)
        self.pin_open_btn.setIcon(make_icon("pin_filled", "#58A6FF") if checked else make_icon("pin"))
        if checked:
            self._autohide_timer.stop()
        self._persist_config()

    def _refresh_dock_buttons(self) -> None:
        edge = self._is_edge_mode()
        side = self._dock_side()
        for b, sd in ((self.side_left_btn, "left"), (self.side_right_btn, "right")):
            b.blockSignals(True)
            b.setChecked(side == sd)
            b.blockSignals(False)
        self.side_group.setVisible(True)
        self.pin_open_btn.setVisible(edge)
        self.collapse_btn.setVisible(edge)
        self.collapse_btn.setIcon(make_icon("collapse_left" if side == "left" else "collapse_right"))
        self.mode_btn.setText("Float" if edge else "Edge")

    def _toggle_dock_side(self) -> None:
        self.set_dock_side("left" if self._dock_side() == "right" else "right")

    def set_dock_side(self, side: str) -> None:
        """Place the widget box on the left or right side of the screen (edge or floating)."""
        side = "left" if str(side).lower() == "left" else "right"
        dock = self.config.setdefault("dock", {})
        dock["dockSide"] = side
        self._refresh_dock_buttons()
        if not self._is_edge_mode():
            avail = self._screen_rect()
            margin = 14
            x = avail.left() + margin if side == "left" else avail.right() - self.width() + 1 - margin
            y = max(avail.top(), min(self.y(), avail.bottom() - self.height() + 1))
            self.move(x, y)
            self.config["window"]["x"] = self.x()
            self.config["window"]["y"] = self.y()
            self.config["window"]["snap_corner"] = "top-left" if side == "left" else "top-right"
            self._persist_config()
            return
        if self._is_edge_mode():
            if self._collapsed:
                target = self.collapsed_geometry()
                self.setMinimumSize(target.size())
                self.setMaximumSize(target.size())
                self.setGeometry(target)
                self.edge_handle.setGeometry(0, 0, target.width(), target.height())
            else:
                self._place_expanded(animated=True)
        self._persist_config()

    def _toggle_dock_mode(self) -> None:
        dock = self.config.setdefault("dock", {})
        dock["mode"] = "floating" if self._is_edge_mode() else "edge"
        normalize_config(self.config, self.config)
        self._collapsed = False
        self._autohide_timer.stop()
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        self._show_handle_only(False)
        self._layout_mode = None
        self._apply_zone_layout()
        self._chrome_mode = None
        self._adapt_chrome_for_mode()
        self._refresh_dock_buttons()
        if self._is_edge_mode():
            self._place_expanded(animated=False)
        else:
            win = self.config["window"]
            cur = int(win.get("width", 360))
            # Edge widths (<=420) or any narrow width fall back to the 980px floating default
            w = cur if cur >= FLOAT_MIN_WIDTH else FLOAT_DEFAULT_WIDTH
            w = min(1100, w)
            win["width"] = w
            h = max(420, int(win.get("height", 680)))
            self.setMinimumWidth(FLOAT_MIN_WIDTH)
            self.resize(w, h)
            self._restore_floating_position()
        self._persist_config()

    def _restore_floating_position(self) -> None:
        avail = self._screen_rect()
        x = int(self.config["window"].get("x", 80))
        y = int(self.config["window"].get("y", 60))
        if not avail.intersects(QRect(x, y, self.width(), self.height())):
            x, y = avail.left() + 14, avail.top() + 14
        x = max(avail.left(), min(x, avail.right() - 100))
        y = max(avail.top(), min(y, avail.bottom() - 60))
        self.move(x, y)

    # ---- heartbeat ----
    def heartbeat_state(self) -> str:
        return self._feed_state

    def heartbeat_color(self) -> str:
        return HEARTBEAT_COLORS.get(self._feed_state, "#D29922")

    def _set_heartbeat(self, state: str) -> None:
        self._feed_state = state
        color = HEARTBEAT_COLORS.get(state, "#D29922")
        self.heartbeat_dot.set_color(color)
        self.heartbeat_dot.setToolTip(f"Telemetry feed: {state.upper()}")
        self.edge_handle.heartbeat = state
        self.edge_handle.update()

    @staticmethod
    def _map_feed_status(status: str) -> str:
        st = str(status).upper()
        if st == "LIVE":
            return "live"
        if st in ("DELAYED", "RECONNECTING", "CACHED", "CONNECTING"):
            return "delayed"
        return "offline"

    def flash_handle(self, direction: str, duration_ms: int = 2000) -> None:
        """Briefly glow the collapsed edge handle green (pump) or red (dump)."""
        self._flash_direction = "pump" if direction == "pump" else "dump"
        self.edge_handle.flash = self._flash_direction
        self.edge_handle.update()
        self._flash_timer.start(int(duration_ms))

    def _clear_handle_flash(self) -> None:
        self._flash_direction = None
        self.edge_handle.flash = None
        self.edge_handle.update()


    def _adapt_zone_density(self) -> None:
        """Let the 4 zones shrink cleanly down to a 240px sidebar."""
        edge = self._is_edge_mode()
        for lbl, full, short in getattr(self, "_zone_titles", []):
            lbl.setText(short if edge else full)
            lbl.setMinimumWidth(20)
        for badge in (self.fx_badge, self.fed_badge, self.bonds_badge, self.crypto_badge):
            badge.setMinimumWidth(0)
        for z in (self.zone1, self.zone2, self.zone3, self.zone4):
            lay = z.layout()
            m = 6 if edge else 10
            lay.setContentsMargins(m, 8, m, 8)
        for row in self._crypto_rows.values():
            narrow = edge and self.width() < 300
            row["sym"].setFixedWidth(40 if narrow else (46 if edge else 54))
            row["chg"].setFixedWidth(70 if narrow else (80 if edge else 84))
            row["chg"].setMinimumWidth(70 if narrow else (80 if edge else 84))
            row["fund"].setFixedWidth(0 if narrow else (58 if edge else 62))
            row["fund"].setVisible(not narrow)
            row["price"].setMinimumWidth(20)
        for t_lbl in getattr(self, "_prob_titles", []):
            t_lbl.setFixedWidth(92)
            t_lbl.setMinimumWidth(92)
        self.fomc_cd_lbl.setMinimumWidth(30)
        self.macro_banner.setMinimumWidth(0)
        outer = self.layout()
        om = 3 if edge else 6
        outer.setContentsMargins(om, om, om, om)
        rm = 5 if edge else 10
        self.root_frame.layout().setContentsMargins(rm, 8, rm, 8)
        for b in getattr(self, "_zone4_tools", []):
            b.setMinimumWidth(0)
        if getattr(self, "_zone4_tools", None):
            coins_btn, cfg_btn, tp, td, log_btn = self._zone4_tools
            coins_btn.setText("Coins")
            cfg_btn.setText("Alerts")
            tp.setText("Test")
            td.setText("Test")
            tp.setToolTip("Test Rapid Pump ascending double-chime")
            td.setToolTip("Test Rapid Dump descending double-tone")


    def _adapt_floating_header(self) -> None:
        """Floating windows narrower than the full toolbar use the compact More menu instead."""
        if not hasattr(self, "more_btn") or self._is_edge_mode():
            return
        compact = self.width() < 1040
        for wdg in self._secondary_ctrls:
            wdg.setVisible(not compact)
        self.more_btn.setVisible(compact)
        if compact:
            self.title_lbl.setText("TELEMETRY")
        else:
            self.title_lbl.setText("FINANCIAL TELEMETRY")


    def set_alert_volume(self, value: int) -> None:
        v = int(max(0, min(100, int(value))))
        self.config["alerts"]["volume"] = v
        self.alert_engine.set_volume(v)
        self._persist_config()

    def set_price_target(self, coin: str, above: Optional[float], below: Optional[float]) -> None:
        targets = self.config["alerts"].setdefault("price_targets", {})
        coin = coin.upper()
        entry: Dict[str, float] = {}
        if above and above > 0:
            entry["above"] = float(above)
        if below and below > 0:
            entry["below"] = float(below)
        if entry:
            targets[coin] = entry
        else:
            targets.pop(coin, None)
        self.alert_engine.update_settings(self.config["alerts"])
        self._persist_config()


    # ======================= DES-6 polish: banner, footer, panel sizes =======================
    def _is_narrow_sidebar(self) -> bool:
        return self._is_edge_mode() or self.width() <= 460

    def _refresh_macro_banner_text(self) -> None:
        name = getattr(self, "_macro_event_name", None)
        cd = getattr(self, "_macro_event_cd", "")
        if not name:
            return
        if self.width() <= 460 and self._is_edge_mode():
            short = name.split(" (")[0].strip()
            cd_short = " ".join(cd.split()[:3])
            self.macro_event_lbl.setText(f"Next: {short} | {cd_short}")
        else:
            self.macro_event_lbl.setText(f"Next Macro Event: {name} in {cd}")

    def _adapt_macro_banner(self) -> None:
        lay = getattr(self, "macro_banner_layout", None)
        if lay is None:
            return
        narrow = self._is_edge_mode() and self.width() <= 460
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        if lay.direction() != direction:
            lay.setDirection(direction)
        self.macro_event_lbl.setWordWrap(False)
        self.alert_pulse_lbl.setWordWrap(False)
        if narrow:
            self.macro_event_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lay.setSpacing(4)
        self._refresh_macro_banner_text()

    def _panel_frames(self) -> Dict[str, QFrame]:
        return {"currencies": self.zone1, "fed": self.zone2, "bonds": self.zone3, "crypto": self.zone4}

    def set_panel_size(self, zone: str, width: Optional[int] = None, height: Optional[int] = None) -> None:
        panels = self.config.setdefault("panel_sizes", {})
        entry = panels.setdefault(zone, {"width": 0, "height": 0})
        if width is not None:
            entry["width"] = int(width)
        if height is not None:
            entry["height"] = int(height)
        normalize_config(self.config, self.config)
        self._apply_panel_sizes()
        self._persist_config()

    def reset_panel_sizes(self) -> None:
        self.config["panel_sizes"] = {
            z: {"width": 0, "height": 0} for z in ("currencies", "fed", "bonds", "crypto")
        }
        self._apply_panel_sizes()
        self._persist_config()
        dlg = getattr(self, "_settings_dialog", None)
        if dlg is not None and hasattr(dlg, "sync_panel_controls"):
            dlg.sync_panel_controls()

    def _apply_panel_sizes(self) -> None:
        if not hasattr(self, "zone1"):
            return
        panels = self.config.get("panel_sizes", {}) or {}
        edge = self._is_edge_mode()
        base_min_h = {"currencies": 150, "fed": 150, "bonds": 150, "crypto": 220}
        for zone, frame in self._panel_frames().items():
            entry = panels.get(zone) if isinstance(panels.get(zone), dict) else {}
            w = int(entry.get("width", 0) or 0)
            h = int(entry.get("height", 0) or 0)
            if h > 0:
                frame.setMinimumHeight(h)
                frame.setMaximumHeight(h)
            else:
                frame.setMaximumHeight(16777215)
                base = base_min_h[zone] if edge else 0
                if zone == "currencies":
                    # Always fit all FX rows (header + 5 rows) so nothing clips vertically
                    lay = frame.layout()
                    lay.activate()
                    content = lay.totalMinimumSize().height()
                    rows_h = 0
                    n = self.fx_rows_layout.count()
                    for i in range(n):
                        rw = self.fx_rows_layout.itemAt(i).widget()
                        if rw is not None:
                            rows_h += max(rw.minimumHeight(), rw.minimumSizeHint().height(), rw.sizeHint().height())
                    rows_h += max(0, n - 1) * self.fx_rows_layout.spacing()
                    base = max(base, content, frame.minimumSizeHint().height(), rows_h + 64)
                if edge and zone in ("fed", "bonds"):
                    lay = frame.layout()
                    lay.activate()
                    base = max(base, lay.totalMinimumSize().height(), frame.minimumSizeHint().height())
                    base = max(base, 195 if zone == "fed" else 270)
                    if zone == "bonds":
                        for bc in getattr(self, "_bond_cards", []):
                            bc.setMinimumHeight(76)
                frame.setMinimumHeight(base)
            if w > 0:
                if edge:
                    # Never exceed the drawer: clamp to available content width
                    avail = max(120, self.zones_scroll.viewport().width() - 2)
                    cw = min(w, avail)
                    frame.setMinimumWidth(0)
                    frame.setMaximumWidth(cw)
                else:
                    frame.setMinimumWidth(w)
                    frame.setMaximumWidth(w)
            else:
                frame.setMinimumWidth(0)
                frame.setMaximumWidth(16777215)

    def _quit_app(self) -> None:
        if hasattr(self, "_hotkey_filter"):
            self._hotkey_filter.unregister()
        self._persist_geometry()
        if self.tray:
            self.tray.hide()
        QApplication.quit()
