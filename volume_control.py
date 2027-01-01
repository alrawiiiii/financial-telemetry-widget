"""Audio WAV amplitude scaling and QPainter top-bar speaker + volume popup control."""

from __future__ import annotations

import io
import struct
import wave
from typing import Any, Optional

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def clamp_volume(volume_pct: Any) -> int:
    try:
        return max(0, min(100, int(round(float(volume_pct)))))
    except (TypeError, ValueError):
        return 80


def scale_wav_pcm(wav_bytes: bytes, volume_pct: int) -> bytes:
    """Scale 16-bit PCM WAV sample amplitudes by volume_pct (0..100)."""
    vol = clamp_volume(volume_pct)
    scale = vol / 100.0
    with wave.open(io.BytesIO(wav_bytes), 'rb') as rf:
        params = rf.getparams()
        raw = rf.readframes(rf.getnframes())
    if params.sampwidth != 2:
        return wav_bytes
    n_samples = len(raw) // 2
    if n_samples == 0:
        return wav_bytes
    samples = struct.unpack(f'<{n_samples}h', raw)
    if vol == 0:
        scaled = (0,) * n_samples
    else:
        scaled = tuple(max(-32767, min(32767, int(round(s * scale)))) for s in samples)
    out = io.BytesIO()
    with wave.open(out, 'wb') as wf:
        wf.setparams(params)
        wf.writeframes(struct.pack(f'<{n_samples}h', *scaled))
    return out.getvalue()


class _SpeakerIconButton(QPushButton):
    """QPainter-drawn speaker button with wave arcs / mute X and scroll-wheel volume."""

    wheel_delta_steps = Signal(int)
    popup_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self._volume = 80
        self._muted = False
        self._wheel_accum = 0
        self.setCheckable(True)
        self.setFixedSize(28, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QPushButton { background: #1B2230; border: 1px solid #30363D; border-radius: 6px; padding: 0px; }"
            "QPushButton:hover { background: #263042; border-color: #58A6FF; }"
            "QPushButton:checked { background: #3D1A1F; border-color: #F85149; }"
        )

    def set_visual_state(self, volume: int, muted: bool) -> None:
        self._volume = clamp_volume(volume)
        self._muted = bool(muted)
        self.blockSignals(True)
        self.setChecked(self._muted or self._volume <= 0)
        self.blockSignals(False)
        self.update()

    def wheelEvent(self, event: Any) -> None:
        delta = event.angleDelta().y()
        if delta != 0:
            self._wheel_accum += int(delta)
            while abs(self._wheel_accum) >= 120:
                step = 1 if self._wheel_accum > 0 else -1
                self._wheel_accum -= 120 * step
                self.wheel_delta_steps.emit(step)
            event.accept()
            return
        super().wheelEvent(event)

    def contextMenuEvent(self, event: Any) -> None:
        self.popup_requested.emit()
        event.accept()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cy = h / 2.0

        is_silent = self._muted or self._volume <= 0
        cone_color = QColor("#F85149") if is_silent else QColor("#E6EDF3")
        painter.setBrush(cone_color)
        painter.setPen(Qt.PenStyle.NoPen)

        # Speaker body + flared cone
        cone = QPolygonF([
            QPointF(5.5, cy - 2.6),
            QPointF(9.0, cy - 2.6),
            QPointF(13.2, cy - 6.0),
            QPointF(13.2, cy + 6.0),
            QPointF(9.0, cy + 2.6),
            QPointF(5.5, cy + 2.6),
        ])
        painter.drawPolygon(cone)

        if is_silent:
            pen = QPen(QColor("#F85149"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(16.2, cy - 3.3), QPointF(22.0, cy + 3.3))
            painter.drawLine(QPointF(22.0, cy - 3.3), QPointF(16.2, cy + 3.3))
        else:
            pen = QPen(QColor("#3FB950"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            # Inner wave (1..100%)
            arc1 = QRectF(12.2, cy - 3.8, 6.2, 7.6)
            painter.drawArc(arc1, -45 * 16, 90 * 16)
            # Outer wave (50..100%)
            if self._volume >= 50:
                arc2 = QRectF(13.2, cy - 6.2, 9.4, 12.4)
                painter.drawArc(arc2, -45 * 16, 90 * 16)


class _ArrowButton(QPushButton):
    """Tiny QPainter downward chevron button to open the volume popup."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self.setFixedSize(16, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Adjust alert volume (0-100%)")
        self.setStyleSheet(
            "QPushButton { background: #1B2230; border: 1px solid #30363D; border-radius: 6px; padding: 0px; }"
            "QPushButton:hover { background: #263042; border-color: #58A6FF; }"
        )

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        painter.setPen(QPen(QColor("#9EA7B3"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(cx - 3.2, cy - 1.5)
        path.lineTo(cx, cy + 2.0)
        path.lineTo(cx + 3.2, cy - 1.5)
        painter.drawPath(path)


class VolumePopup(QFrame):
    """Dark-styled popup slider for alert chime volume (0-100%)."""

    volume_changed = Signal(int)
    mute_toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("VolumePopup")
        self.setStyleSheet(
            "QFrame#VolumePopup { background-color: #131922; border: 1px solid #30363D; border-radius: 8px; }"
            "QLabel { color: #E6EDF3; font-size: 11px; font-weight: 700; background: transparent; }"
            "QPushButton { background: #1B2230; color: #E6EDF3; border: 1px solid #30363D; border-radius: 5px; padding: 3px 8px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { border-color: #58A6FF; }"
            "QPushButton:checked { background: #3D1A1F; border-color: #F85149; color: #F85149; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Alert Volume")
        self.pct_lbl = QLabel("80%")
        self.pct_lbl.setStyleSheet("color: #58A6FF; font-weight: 800; font-size: 11px;")
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self.pct_lbl)
        lay.addLayout(hdr)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(80)
        self.slider.setFixedWidth(150)
        self.slider.valueChanged.connect(self._on_slider)
        lay.addWidget(self.slider)

        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self.mute_toggled.emit)
        lay.addWidget(self.mute_btn)

    def sync(self, volume: int, muted: bool) -> None:
        v = clamp_volume(volume)
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.pct_lbl.setText(f"{v}%")
        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(bool(muted))
        self.mute_btn.setText("Unmute Sound" if muted else "Mute Sound")
        self.mute_btn.blockSignals(False)

    def _on_slider(self, val: int) -> None:
        self.pct_lbl.setText(f"{val}%")
        self.volume_changed.emit(int(val))


class SpeakerVolumeControl(QWidget):
    """Compact top-bar speaker mute button + dropdown arrow + volume popup."""

    muted_changed = Signal(bool)
    volume_changed = Signal(int)

    def __init__(
        self,
        volume: int = 80,
        muted: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._volume = clamp_volume(volume)
        self._muted = bool(muted)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        self.speaker_btn = _SpeakerIconButton(self)
        self.speaker_btn.toggled.connect(self._on_speaker_toggled)
        self.speaker_btn.wheel_delta_steps.connect(self._on_wheel_step)
        self.speaker_btn.popup_requested.connect(self.open_popup)
        lay.addWidget(self.speaker_btn)

        self.arrow_btn = _ArrowButton(self)
        self.arrow_btn.clicked.connect(self.open_popup)
        lay.addWidget(self.arrow_btn)

        self.popup = VolumePopup(self)
        self.popup.volume_changed.connect(self._on_popup_volume)
        self.popup.mute_toggled.connect(self._on_popup_mute)

        self._refresh_ui()

    def volume(self) -> int:
        return self._volume

    def is_muted(self) -> bool:
        return self._muted

    # QPushButton-compatible helpers for existing shortcuts/tests
    def isChecked(self) -> bool:
        return self._muted

    def setChecked(self, muted: bool) -> None:
        self.set_muted(muted, emit_signal=True)

    def toggle(self) -> None:
        self.set_muted(not self._muted, emit_signal=True)

    def set_muted(self, muted: bool, emit_signal: bool = True) -> None:
        m = bool(muted)
        changed = m != self._muted
        self._muted = m
        self._refresh_ui()
        if emit_signal and changed:
            self.muted_changed.emit(self._muted)

    def set_volume(self, volume: int, emit_signal: bool = True) -> None:
        v = clamp_volume(volume)
        changed = v != self._volume
        self._volume = v
        if v > 0 and self._muted and emit_signal:
            self._muted = False
            self._refresh_ui()
            self.muted_changed.emit(False)
        else:
            self._refresh_ui()
        if emit_signal and changed:
            self.volume_changed.emit(self._volume)

    def open_popup(self) -> None:
        self.popup.sync(self._volume, self._muted)
        self.popup.adjustSize()
        pos = self.mapToGlobal(QPoint(0, self.height() + 4))
        self.popup.move(pos)
        self.popup.show()
        self.popup.raise_()

    def _on_speaker_toggled(self, checked: bool) -> None:
        self.set_muted(checked, emit_signal=True)

    def _on_wheel_step(self, step: int) -> None:
        self.set_volume(self._volume + step * 5, emit_signal=True)

    def _on_popup_volume(self, val: int) -> None:
        self.set_volume(val, emit_signal=True)

    def _on_popup_mute(self, muted: bool) -> None:
        self.set_muted(muted, emit_signal=True)

    def _refresh_ui(self) -> None:
        self.speaker_btn.set_visual_state(self._volume, self._muted)
        self.popup.sync(self._volume, self._muted)
        state = "OFF" if (self._muted or self._volume <= 0) else "ON"
        tip = f"Alert Sound: {state} ({self._volume}%) - Click to toggle, scroll to adjust (Ctrl+Shift+M)"
        self.speaker_btn.setToolTip(tip)
        self.setToolTip(tip)
