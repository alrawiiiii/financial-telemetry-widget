"""v2.0.1 Windows 11 rendering guards: Fusion + dark palette, zero missing-glyph characters."""

from __future__ import annotations

import copy
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QTabWidget,
    QToolButton,
)

import main as app_main
from alert_engine import DEFAULT_CONFIG, RapidMoveAlertEngine, normalize_config
from ui_widget import SettingsDialog, TelemetryWidget, make_icon

FORBIDDEN = "⚙📌🔔⚡↻❯❮▲▼◄►◀▶✕⟨⟩⋯▾⠿📍—●•·–→…"


def _app() -> QApplication:
    app = QApplication.instance() or QApplication([])
    app_main.apply_windows_dark_theme(app)
    return app


def test_fusion_style_and_full_dark_palette() -> None:
    app = _app()
    assert app.style().objectName().lower() == "fusion"
    pal = app.palette()
    expected = {
        QPalette.ColorRole.Window: "#0D1117",
        QPalette.ColorRole.WindowText: "#E6EDF3",
        QPalette.ColorRole.Base: "#161B22",
        QPalette.ColorRole.AlternateBase: "#1C2128",
        QPalette.ColorRole.ToolTipBase: "#161B22",
        QPalette.ColorRole.ToolTipText: "#E6EDF3",
        QPalette.ColorRole.Text: "#E6EDF3",
        QPalette.ColorRole.Button: "#21262D",
        QPalette.ColorRole.ButtonText: "#E6EDF3",
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Link: "#58A6FF",
        QPalette.ColorRole.Highlight: "#1F6FEB",
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.Mid: "#30363D",
        QPalette.ColorRole.Dark: "#0D1117",
    }
    for role, hexcol in expected.items():
        assert pal.color(role) == QColor(hexcol), role


def _texts(root):
    out = []
    widgets = [root] + root.findChildren(QPushButton) + root.findChildren(QLabel) + root.findChildren(QTabWidget) + root.findChildren(QToolButton)
    for wdg in widgets:
        if isinstance(wdg, QTabWidget):
            for i in range(wdg.count()):
                out.append(("tab", wdg.tabText(i)))
        elif hasattr(wdg, "text"):
            out.append((type(wdg).__name__, wdg.text()))
        if wdg.toolTip():
            out.append((type(wdg).__name__ + ".tooltip", wdg.toolTip()))
    return out


def test_no_forbidden_glyphs_in_ui_texts(tmp_path: Path) -> None:
    app = _app()
    cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
    engine = RapidMoveAlertEngine(cfg)
    widget = TelemetryWidget(cfg, tmp_path / "config.json", engine)
    widget.show()
    app.processEvents()
    dlg = SettingsDialog(widget)
    bad = []
    for root in (widget, dlg):
        for kind, txt in _texts(root):
            hits = [ch for ch in txt if ch in FORBIDDEN or ord(ch) > 0x2000]
            if hits:
                bad.append((kind, txt, hits))
    # collapsed / pinned / floating states rewrite some button texts
    widget.pin_open_btn.setChecked(True)
    widget.set_dock_side("left")
    widget._toggle_dock_mode()
    app.processEvents()
    for kind, txt in _texts(widget):
        hits = [ch for ch in txt if ch in FORBIDDEN or ord(ch) > 0x2000]
        if hits:
            bad.append((kind, txt, hits))
    assert not bad, bad
    src = Path(__file__).resolve().parents[1] / "ui_widget.py"
    assert all(ord(ch) < 128 for ch in src.read_text(encoding="utf-8")), "non-ASCII char in ui_widget.py"
    widget.close()


def test_compact_icon_buttons_have_vector_icons_and_no_padding(tmp_path: Path) -> None:
    app = _app()
    cfg = normalize_config(copy.deepcopy(DEFAULT_CONFIG))
    widget = TelemetryWidget(cfg, tmp_path / "config.json", RapidMoveAlertEngine(cfg))
    widget.show()
    app.processEvents()
    for btn in (widget.settings_btn, widget.more_btn, widget.refresh_btn, widget.min_btn,
                widget.close_btn, widget.pin_open_btn, widget.collapse_btn):
        assert btn.text() == ""
        assert not btn.icon().isNull()
        assert btn.iconSize().width() == 14 and btn.iconSize().height() == 14
        assert btn.width() >= 28 and btn.height() >= 26
        assert "padding: 0px" in btn.styleSheet()
    assert "menu-indicator" in widget.more_btn.styleSheet()
    assert "menu-indicator" in widget.styleSheet()
    for name in ("settings", "pin", "refresh", "minimize", "close", "collapse_left",
                 "collapse_right", "up", "down", "bell", "mute", "bolt", "dock", "more"):
        ic = make_icon(name)
        assert not ic.isNull() and not ic.pixmap(14, 14).isNull()
    widget.close()
