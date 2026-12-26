# QA & Error-Test Report — Financial Telemetry Widget

## 1. Functional & Live End-to-End Checks (12/12 PASSED)
- **Zone 1 (Global Currencies Index):** Live DXY, EUR/USD, GBP/USD, USD/JPY, USD/CHF, XAU/USD via Yahoo Finance with 24h % change, directional arrows, mini-sparklines, and automatic failover to Frankfurter ECB (`DELAYED`) and disk cache (`CACHED`).
- **Zone 2 (Fed Rate Monitor):** Live target rate range via FRED (`DFEDTARL`/`DFEDTARU`), live FOMC countdown timer, and market-implied Cut/Hold/Hike probabilities derived from 30-Day Fed Funds Futures (`ZQ=F`).
- **Zone 3 (USA Government Bonds):** Live 2Y, 5Y, 10Y, 30Y yields and daily bps changes via official US Treasury Daily Yield Curve CSV, secondary failover to FRED (`DGS2/5/10/30`), and 2Y–10Y yield curve spread indicator (verified both `NORMAL` and `INVERTED` states).
- **Zone 4 (Live Crypto & Rapid-Move Alerts):** Multi-coin selector, live Binance WebSocket stream (`data-stream.binance.vision` + `stream.binance.com` failover), automatic REST fallback, Binance Futures funding rate display, 150ms UI tick batching, programmatic PCM WAV double-chime synthesis (ascending pump / descending dump), Test Sound buttons, Mute toggle, and Alert Log drawer.
- **Window & Ergonomics:** Frameless dark-glass UI, Always-on-Top, Opacity slider, Snap-to-Corner + edge auto-snap, Ghost Click-Through (`Ctrl+Shift+G`), Panic Mute (`Ctrl+Shift+M`), Compact Strip mode, Layout Profiles (`Full 4-Zone`, `Macro Focus`, `Crypto Scalping`), Macro Event Countdown banner, System Tray icon, and rotating log (`logs/widget.log`).

## 2. Stress & Failure Scenarios Verified
| Scenario | Test Result | Behavior Verified |
|---|---|---|
| HTTP 429 Rate-Limit + Retry-After | PASS | Backoff retry, then clean failover to secondary provider (`DELAYED`). |
| HTTP 500 / 503 Server Error | PASS | Fails over to secondary provider (Frankfurter / FRED) without blanking UI. |
| Invalid JSON & Schema Drift | PASS | Rejected safely; no unhandled exceptions; falls back to cache or `RECONNECTING`. |
| Offline / No-Internet Mode | PASS | Serves stale disk cache (`CACHED`) with timestamp; if no cache, shows `RECONNECTING`. |
| Missing or Corrupt `config.json` | PASS | Corrupt file backed up to `config.corrupt.bak` and reset to validated safe defaults. |
| Out-of-Range / Wrong-Type Config | PASS | Opacity, dimensions, thresholds, and cooldown clamped safely. |
| Rapid-Tick Alert Spam (200–500 ticks) | PASS | Cooldown prevents duplicate spam; UI batches ticks at 150ms without freezing. |
| Volume-Spike Noise Filter & Quiet Hours | PASS | Low-volume wicks filtered; quiet hours & Panic Mute suppress sound while logging. |
| Disconnected Monitor / Off-Screen Coords | PASS | Saved `(99999, 99999)` geometry clamped back onto active screen on startup. |

## 3. Bugs Discovered & Fixed Before Delivery
1. **Binance WebSocket HTTP 451 Geo-Restriction:**
   - *Reproduced:* Connecting directly to `wss://stream.binance.com:9443` returned HTTP 451 from restricted regions.
   - *Fix:* Switched primary WS/REST to Binance's global public market-data mirrors (`wss://data-stream.binance.vision` & `https://data-api.binance.vision`) with automatic failover rotation to `binance.com`.
2. **Zone 4 Scroll Area White Background:**
   - *Reproduced:* Visual inspection of rendered UI showed a white default Qt palette background inside the Zone 4 `QScrollArea` viewport.
   - *Fix:* Applied `background: transparent` to `QScrollArea`, its viewport, and the inner coin container.
3. **Zone 1 Loading Placeholder Ghosting:**
   - *Reproduced:* Placeholder label lingered momentarily behind the DXY row during layout replacement.
   - *Fix:* Detached placeholder via `setParent(None)` before `deleteLater()`.
4. **Windows `winsound` `SND_MEMORY | SND_ASYNC` RuntimeError (caught by Tester):**
   - *Reproduced:* Windows API rejects `SND_MEMORY` combined with `SND_ASYNC`.
   - *Fix:* Generated pump/dump WAV chimes are written to `%TEMP%\financial_telemetry_audio\` at startup and played via `SND_FILENAME | SND_ASYNC` (with daemon-thread `SND_MEMORY` fallback and `WARNING`-level logging).
5. **Global Hotkeys (`Ctrl+Shift+M` / `Ctrl+Shift+G`) Local-Only (caught by Tester):**
   - *Reproduced:* `QShortcut` stops working when focus leaves the widget or Ghost Click-Through mode is active.
   - *Fix:* Added `_WinGlobalHotkeyFilter` using Windows `RegisterHotKey` + `WM_HOTKEY` native event filter (`QAbstractNativeEventFilter`), with clean `UnregisterHotKey` on exit.
6. **Volume-Spike Filter on Binance 24h Cumulative Volume (caught by Tester):**
   - *Reproduced:* Binance `@ticker` sends cumulative 24h quote volume (`q`), keeping raw ratio near `1.0001`.
   - *Fix:* Switched filter to compute per-tick volume deltas (`raw_vol - prev_raw`), verified with regression test simulating `$1.43B` cumulative volume stream.
7. **Direct `pytest` Invocation Missing Module Path (caught by Tester):**
   - *Fix:* Added `pytest.ini` (`pythonpath = .`). All **13/13** tests pass via `venv/bin/pytest -v`.


## v2.0.1 verification

Implemented in 4 incremental steps (unified config → watchlist order + layout/typography → edge docking → audio volume + target alerts), running `venv/bin/pytest -v -k "not test_live_end_to_end"` after each step.

New coverage:
1. v2 config defaults, clamping of dock/typography/volume/price targets, v1.0 backward compatibility, `export_config` / `import_config` round-trip and invalid-file rejection.
2. WAV amplitude scaling at 0 % / 50 % / 100 %, silence at 0 % or muted, per-coin target-price alerts with cooldown.
3. ▲ / ▼ and drag reordering persisted to `watchlistOrder`, preserved regardless of tick arrival order.
4. Edge-dock left/right placement (edge + floating), collapse to thin handle, expand, Alt+T toggle, heartbeat colors, collapsed-handle alert flash, Pin Open pausing auto-hide, typography / dimensions / row padding, volume and target controls.

5. Per-panel width/height (`panel_sizes`) for the 4 zone boxes apply and persist; Reset Auto restores automatic sizing.
6. Visual polish: dark-glass scrollbars, transparent scroll viewport, Zone 1 row height, concise Fed labels, bond cards min 76 px with Zone 2 >= 195 px and Zone 3 >= 270 px in Edge mode, Floating minimum width 880 px and default 980 px when switching from Edge.

Result: **23 passed, 1 deselected** (`test_live_end_to_end`) with `QT_QPA_PLATFORM=offscreen` (24 collected).

Preview renders: `docs/widget_preview.png` (Edge-Dock sidebar) and `docs/widget_preview_floating.png` (Floating 2x2 after switching from the default Edge config).
