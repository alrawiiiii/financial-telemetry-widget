"""Edge-docking auto-hide side drawer controller for Financial Telemetry Widget."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPolygon
from PySide6.QtWidgets import QApplication, QWidget

logger = logging.getLogger("telemetry.edge_dock")

DEFAULT_EDGE_DOCK_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "side": "right",
    "auto_hide_delay_ms": 650,
    "handle_width": 10,
    "handle_height": 140,
    "slide_duration_ms": 160,
}


class EdgeHandleWindow(QWidget):
    """Thin frameless handle docked to the left or right screen edge."""

    expand_requested = Signal()

    def __init__(self, side: str = "right") -> None:
        super().__init__(None)
        self._side = "left" if str(side).lower() == "left" else "right"
        self._hovered = False
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Hover or click to open Financial Telemetry")

    def set_side(self, side: str) -> None:
        self._side = "left" if str(side).lower() == "left" else "right"
        self.update()

    def enterEvent(self, event: Any) -> None:
        self._hovered = True
        self.update()
        self.expand_requested.emit()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.expand_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return

        bg = QColor(20, 27, 38, 240) if self._hovered else QColor(13, 17, 23, 220)
        border = QColor("#D4AF37") if self._hovered else QColor("#58A6FF")

        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.2))
        painter.drawRoundedRect(1, 1, max(1, w - 2), max(1, h - 2), 4, 4)

        cx = w // 2
        cy = h // 2
        pen = QPen(QColor("#F0F6FC") if self._hovered else QColor("#8B949E"), 1.5)
        painter.setPen(pen)
        if self._side == "right":
            pts = QPolygon([QPoint(cx + 2, cy - 5), QPoint(cx - 2, cy), QPoint(cx + 2, cy + 5)])
        else:
            pts = QPolygon([QPoint(cx - 2, cy - 5), QPoint(cx + 2, cy), QPoint(cx - 2, cy + 5)])
        painter.drawPolyline(pts)


class EdgeDockController(QObject):
    """Manages pos-only slide-in/slide-out edge docking without resizing the main window.

    Uses a dedicated EdgeHandleWindow when collapsed and animates only the main
    widget pos property to avoid Windows DWM layered-window resize storms
    and enter/leave hover loops.
    """

    state_changed = Signal(str)

    STATE_DISABLED = "disabled"
    STATE_EXPANDED = "expanded"
    STATE_COLLAPSED = "collapsed"
    STATE_ANIMATING_IN = "animating_in"
    STATE_ANIMATING_OUT = "animating_out"

    def __init__(
        self,
        widget: QWidget,
        config: Dict[str, Any],
        on_persist: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(widget)
        self._widget = widget
        self._config = config
        self._on_persist = on_persist

        dock_cfg = self._ensure_cfg()
        self._state = self.STATE_EXPANDED if dock_cfg["enabled"] else self.STATE_DISABLED
        self._anim: Optional[QPropertyAnimation] = None

        self.handle = EdgeHandleWindow(side=dock_cfg["side"])
        self.handle.expand_requested.connect(self._on_handle_trigger)
        self.handle.hide()

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._on_auto_hide_timeout)

        if dock_cfg["enabled"]:
            self._snap_widget_to_edge()

    def _ensure_cfg(self) -> Dict[str, Any]:
        dock = self._config.setdefault("edge_dock", {})
        for k, v in DEFAULT_EDGE_DOCK_CONFIG.items():
            dock.setdefault(k, v)
        dock["enabled"] = bool(dock["enabled"])
        dock["side"] = "left" if str(dock["side"]).lower() == "left" else "right"
        dock["auto_hide_delay_ms"] = max(150, min(5000, int(dock["auto_hide_delay_ms"])))
        dock["handle_width"] = max(6, min(24, int(dock["handle_width"])))
        dock["handle_height"] = max(60, min(400, int(dock["handle_height"])))
        dock["slide_duration_ms"] = max(0, min(600, int(dock["slide_duration_ms"])))
        return dock

    def is_enabled(self) -> bool:
        return bool(self._ensure_cfg()["enabled"])

    def is_collapsed(self) -> bool:
        return self._state == self.STATE_COLLAPSED

    def state(self) -> str:
        return self._state

    def side(self) -> str:
        return str(self._ensure_cfg()["side"])

    def _screen_rect(self) -> QRect:
        screen = self._widget.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)

    def expanded_geometry(self) -> QRect:
        avail = self._screen_rect()
        w = max(320, min(self._widget.width(), avail.width()))
        h = max(64, min(self._widget.height(), avail.height()))
        x = avail.left() if self.side() == "left" else (avail.right() - w + 1)
        cur_y = self._widget.y()
        if cur_y < avail.top() or cur_y + h > avail.bottom() + 1:
            y = avail.top() + max(0, (avail.height() - h) // 2)
        else:
            y = cur_y
        return QRect(x, y, w, h)

    def handle_geometry(self) -> QRect:
        avail = self._screen_rect()
        cfg = self._ensure_cfg()
        hw = int(cfg["handle_width"])
        hh = min(int(cfg["handle_height"]), avail.height())
        x = avail.left() if self.side() == "left" else (avail.right() - hw + 1)
        y = avail.top() + max(0, (avail.height() - hh) // 2)
        return QRect(x, y, hw, hh)

    def hidden_pos(self) -> QPoint:
        avail = self._screen_rect()
        exp = self.expanded_geometry()
        x = (avail.left() - exp.width()) if self.side() == "left" else (avail.right() + 1)
        return QPoint(x, exp.y())

    def _stop_anim(self) -> None:
        if self._anim is not None:
            try:
                self._anim.finished.disconnect()
            except Exception:
                pass
            self._anim.stop()
            self._anim.deleteLater()
            self._anim = None

    def _snap_widget_to_edge(self) -> None:
        exp = self.expanded_geometry()
        self._widget.move(exp.topLeft())

    def _persist(self) -> None:
        if self._on_persist:
            self._on_persist()

    def set_enabled(
        self,
        enabled: bool,
        side: Optional[str] = None,
        collapse_immediately: bool = False,
    ) -> None:
        cfg = self._ensure_cfg()
        cfg["enabled"] = bool(enabled)
        if side is not None:
            cfg["side"] = "left" if str(side).lower() == "left" else "right"
        self.handle.set_side(cfg["side"])

        self._auto_hide_timer.stop()
        self._stop_anim()

        if not cfg["enabled"]:
            self.handle.hide()
            self._state = self.STATE_DISABLED
            if not self._widget.isVisible():
                self._widget.show()
            self.state_changed.emit(self._state)
            self._persist()
            return

        if collapse_immediately:
            self._state = self.STATE_EXPANDED
            self.collapse(animated=False)
        else:
            self.handle.hide()
            self._snap_widget_to_edge()
            if not self._widget.isVisible():
                self._widget.show()
            self._state = self.STATE_EXPANDED
            self.state_changed.emit(self._state)
        self._persist()

    def set_side(self, side: str) -> None:
        cfg = self._ensure_cfg()
        cfg["side"] = "left" if str(side).lower() == "left" else "right"
        self.handle.set_side(cfg["side"])
        if cfg["enabled"]:
            self._auto_hide_timer.stop()
            self._stop_anim()
            if self._state == self.STATE_COLLAPSED:
                self.handle.setGeometry(self.handle_geometry())
                self.handle.show()
                self.handle.raise_()
            else:
                self._snap_widget_to_edge()
                self._state = self.STATE_EXPANDED
                self.state_changed.emit(self._state)
        self._persist()

    def collapse(self, animated: bool = True) -> None:
        if not self.is_enabled():
            return
        if self._state in (self.STATE_COLLAPSED, self.STATE_ANIMATING_OUT):
            return
        self._auto_hide_timer.stop()
        self._stop_anim()

        dur = int(self._ensure_cfg()["slide_duration_ms"])
        end_pos = self.hidden_pos()

        def finish() -> None:
            self._anim = None
            self._state = self.STATE_COLLAPSED
            self._widget.hide()
            self.handle.set_side(self.side())
            self.handle.setGeometry(self.handle_geometry())
            self.handle.show()
            self.handle.raise_()
            self.state_changed.emit(self._state)

        if not animated or dur <= 0 or not self._widget.isVisible():
            self._widget.move(end_pos)
            finish()
            return

        self._state = self.STATE_ANIMATING_OUT
        anim = QPropertyAnimation(self._widget, b"pos", self)
        anim.setDuration(dur)
        anim.setStartValue(self._widget.pos())
        anim.setEndValue(end_pos)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(finish)
        self._anim = anim
        anim.start()

    def expand(self, animated: bool = True) -> None:
        if not self.is_enabled():
            return
        self._auto_hide_timer.stop()
        if self._state in (self.STATE_EXPANDED, self.STATE_ANIMATING_IN):
            return
        self._stop_anim()
        self.handle.hide()

        dur = int(self._ensure_cfg()["slide_duration_ms"])
        target_pos = self.expanded_geometry().topLeft()
        start_pos = self.hidden_pos()

        def finish() -> None:
            self._anim = None
            self._widget.move(target_pos)
            self._state = self.STATE_EXPANDED
            self.state_changed.emit(self._state)

        if not animated or dur <= 0:
            self._widget.move(target_pos)
            self._widget.show()
            self._widget.raise_()
            finish()
            return

        self._state = self.STATE_ANIMATING_IN
        self._widget.move(start_pos)
        self._widget.show()
        self._widget.raise_()
        anim = QPropertyAnimation(self._widget, b"pos", self)
        anim.setDuration(dur)
        anim.setStartValue(start_pos)
        anim.setEndValue(target_pos)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(finish)
        self._anim = anim
        anim.start()

    def _on_handle_trigger(self) -> None:
        if self._state == self.STATE_COLLAPSED:
            self.expand(animated=True)

    def on_widget_enter(self) -> None:
        if not self.is_enabled():
            return
        self._auto_hide_timer.stop()

    def on_widget_leave(self) -> None:
        if not self.is_enabled():
            return
        if self._state != self.STATE_EXPANDED:
            return
        delay = int(self._ensure_cfg()["auto_hide_delay_ms"])
        self._auto_hide_timer.start(delay)

    def _on_auto_hide_timeout(self) -> None:
        if not self.is_enabled() or self._state != self.STATE_EXPANDED:
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        if self._widget.underMouse():
            return
        self.collapse(animated=True)

    def cleanup(self) -> None:
        self._auto_hide_timer.stop()
        self._stop_anim()
        self.handle.hide()
        self.handle.close()
