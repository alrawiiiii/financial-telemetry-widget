# QA Report — Financial Telemetry Widget v1.1.0

## Release Base
- Restored from exact GitHub `v1.0.0` tag (`ac8209cb640ce8956d6de38fbe7f19c72b147a22`).
- New features isolated in `edge_dock.py` and `btc_history.py` with minimal wiring into `main.py`, `ui_widget.py`, `alert_engine.py`, and `config.json`.

## Freeze / Hang Hardening (vs v2.x)
- Replaced v2's `QPropertyAnimation(self, b"geometry")` on translucent frameless windows (which caused DWM layered-surface reallocations, resize storms, and enter/leave bounce loops) with a dedicated `EdgeHandleWindow` + pos-only slide animation and animation-state guards.
- Enforced Qt `Fusion` dark palette and plain ASCII button labels so Windows 11 never renders white native chrome or Unicode tofu boxes.
- All BTC history fetches run on a dedicated daemon thread (`BtcHistoryWorker`, 3-minute refresh, 6–8s HTTP timeouts, Binance -> Binance.US -> CoinGecko -> disk cache failover); HTTP sessions close on shutdown.

## Verification
- Full pytest suite (unit + UI + live public feeds + responsiveness heartbeat): **18/18 passed**.
- 60-second offscreen live runtime soak test: verified no unhandled exceptions, low idle CPU, and stable memory.
- Visual screenshot inspection completed for main 4-zone view, BTC history panel + tooltip, collapsed right handle, expanded right dock, and expanded left dock.
- Real Windows 11 verification (native `winsound`, DWM translucency, real desktop hover/auto-hide) pending on Windows host.
