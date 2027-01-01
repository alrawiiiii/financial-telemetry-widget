"""Entry point for the Windows Financial Telemetry Desktop Widget."""

from __future__ import annotations

import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, List

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from alert_engine import RapidMoveAlertEngine, load_config_safe
from btc_history import BtcHistoryFetcher, BtcHistoryWorker
from data_feeds import CryptoStreamWorker, DataFeedManager, ResilientHttpClient
from ui_widget import TelemetryWidget


def resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def apply_fusion_dark_theme(app: QApplication) -> None:
    """Force Qt Fusion style with a dark palette so Windows 11 never draws white native chrome."""
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0B0F15"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#E6EDF3"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#11161F"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#161D28"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#161D28"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#E6EDF3"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#E6EDF3"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#1B2230"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#E6EDF3"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#1F6FEB"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(pal)


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "widget.log"
    handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(handler)


class BackgroundPoller:
    """Runs non-blocking periodic REST feeds on daemon threads."""

    def __init__(
        self,
        feeds: DataFeedManager,
        widget: TelemetryWidget,
        config: Dict[str, Any],
    ) -> None:
        self.feeds = feeds
        self.widget = widget
        self.config = config
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="RestPoller", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def trigger_now(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        last_fx = 0.0
        last_fed = 0.0
        last_bonds = 0.0
        last_fund = 0.0
        while not self._stop.is_set():
            now = time.time()
            poll = self.config.get("polling", {})
            forced = self._wake.is_set()
            if forced:
                self._wake.clear()

            if forced or (now - last_fx) >= float(poll.get("fx_interval_sec", 30)):
                last_fx = now
                try:
                    self.widget.currencies_ready.emit(self.feeds.fetch_currencies())
                except Exception as exc:
                    logging.getLogger("telemetry.main").warning("FX poll error: %s", exc)

            if forced or (now - last_fed) >= float(poll.get("fed_interval_sec", 300)):
                last_fed = now
                try:
                    self.widget.fed_ready.emit(self.feeds.fetch_fed_monitor())
                except Exception as exc:
                    logging.getLogger("telemetry.main").warning("Fed poll error: %s", exc)

            if forced or (now - last_bonds) >= float(poll.get("bonds_interval_sec", 120)):
                last_bonds = now
                try:
                    self.widget.bonds_ready.emit(self.feeds.fetch_us_bonds())
                except Exception as exc:
                    logging.getLogger("telemetry.main").warning("Bonds poll error: %s", exc)

            if forced or (now - last_fund) >= float(poll.get("funding_interval_sec", 60)):
                last_fund = now
                if self.config.get("ui", {}).get("show_funding_rate", True):
                    try:
                        coins = list(self.config["crypto"]["selected_coins"])
                        rates = self.feeds.fetch_binance_funding_rates(coins)
                        if rates:
                            self.widget.funding_ready.emit(rates)
                    except Exception:
                        pass

            self._wake.wait(timeout=2.0)


def main() -> int:
    app_dir = resolve_app_dir()
    log_dir = app_dir / "logs"
    setup_logging(log_dir)
    logger = logging.getLogger("telemetry.main")

    config_path = app_dir / "config.json"
    config, recovered = load_config_safe(config_path)
    if recovered:
        logger.warning("Recovered from corrupt config.json; safe defaults restored.")

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    apply_fusion_dark_theme(app)
    app.setQuitOnLastWindowClosed(False)

    http = ResilientHttpClient(timeout_sec=float(config["polling"].get("http_timeout_sec", 8)))
    feeds = DataFeedManager(
        cache_path=log_dir / "cache.json",
        http_client=http,
        show_gold=bool(config["ui"].get("show_gold", True)),
    )

    alert_engine = RapidMoveAlertEngine(config)

    crypto_worker: CryptoStreamWorker

    def on_coins_changed(coins: List[str]) -> None:
        crypto_worker.set_coins(coins)

    poller_ref: Dict[str, Any] = {}

    def on_manual_refresh() -> None:
        if "poller" in poller_ref:
            poller_ref["poller"].trigger_now()
        if "btc_worker" in poller_ref:
            poller_ref["btc_worker"].trigger_now()

    widget = TelemetryWidget(
        config=config,
        config_path=config_path,
        alert_engine=alert_engine,
        on_coins_changed=on_coins_changed,
        on_manual_refresh=on_manual_refresh,
    )

    alert_engine.on_alert = lambda ev: widget.alert_fired.emit(ev)

    def handle_crypto_tick(tick: Any) -> None:
        alert_engine.process_tick(tick.coin, tick.price, tick.quote_volume, now_ts=tick.ts)
        widget.crypto_tick_ready.emit(tick)

    crypto_worker = CryptoStreamWorker(
        feed_manager=feeds,
        coins=list(config["crypto"]["selected_coins"]),
        on_tick=handle_crypto_tick,
        on_status=lambda st, src: widget.crypto_status_ready.emit(st, src),
        reconnect_base_sec=float(config["crypto"].get("ws_reconnect_base_sec", 1.5)),
        reconnect_max_sec=float(config["crypto"].get("ws_reconnect_max_sec", 30.0)),
        rest_poll_sec=float(config["crypto"].get("rest_poll_sec", 5.0)),
    )

    poller = BackgroundPoller(feeds, widget, config)
    poller_ref["poller"] = poller

    btc_fetcher = BtcHistoryFetcher(
        cache_path=log_dir / "btc_history_cache.json",
        timeout_sec=float(config["polling"].get("http_timeout_sec", 8)),
    )
    btc_worker = BtcHistoryWorker(
        fetcher=btc_fetcher,
        on_snapshot=lambda snap: widget.btc_history_ready.emit(snap),
        refresh_interval_sec=float(config["polling"].get("btc_history_interval_sec", 180)),
    )
    poller_ref["btc_worker"] = btc_worker

    widget.show()
    poller.start()
    crypto_worker.start()
    btc_worker.start()

    code = app.exec()
    crypto_worker.stop()
    poller.stop()
    btc_worker.stop()
    try:
        http.session.close()
    except Exception:
        pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())
