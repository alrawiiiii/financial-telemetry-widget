<p align="center">
  <img src="docs/hero-banner.svg" alt="Financial Telemetry Widget Hero Banner" width="100%" />
</p>

<h1 align="center">⚡ Financial Telemetry Widget</h1>

<p align="center">
  <b>ويدجت سطح مكتب خفيف وفوري لمتابعة الأسواق العالمية والكريبتو لحظة بلحظة على الويندوز</b><br/>
  <i>A sleek, dark-glass, always-on-top Windows desktop telemetry widget for FX, Fed Rates, US Bonds, and Live Crypto with Rapid-Move Audio Alerts.</i>
</p>

<p align="center">
  <a href="https://github.com/alrawiiiii/financial-telemetry-widget/releases/latest/download/FinancialTelemetryWidget.exe">
    <img src="https://img.shields.io/badge/⬇_Download_for_Windows_(.exe)-v2.0.1-2ea44f?style=for-the-badge&logo=windows" alt="Download Windows EXE" />
  </a>
  <img src="https://img.shields.io/badge/Tests-13%2F13_Passed-3FB950?style=for-the-badge" alt="Tests Passed" />
  <img src="https://img.shields.io/badge/Platform-Windows_10%2F11-0078D6?style=for-the-badge" alt="Windows 10/11" />
</p>

<p align="center">
  <sub>مفتوح المصدر 100% ومجاني — إذا ظهر تحذير Windows SmartScreen (لعدم وجود شهادة توقيع مدفوعة): اضغط <b>More info ← Run anyway</b>.</sub>
</p>

---

## 🖥️ تصميم الواجهة الحقيقية (Live UI Preview)

<p align="center">
  <img src="docs/widget_preview.png" alt="Financial Telemetry Widget v2.0 Edge-Dock sidebar" width="40%" />
  <img src="docs/widget_preview_floating.png" alt="Financial Telemetry Widget v2.0 Floating 2x2 mode" width="95%" />
</p>

<p align="center"><em>Edge-Dock sidebar (left) · Floating 2x2 grid (right, opens at 980 px)</em></p>

---

## 🆕 What's new in v2.0

- **Edge-Dock slide-out drawer:** the widget docks as a narrow sidebar on the left or right screen edge and collapses into a thin handle (6–16 px). Hover or click the handle, or press **`Alt+T`**, to slide it open; it auto-hides after the pointer leaves (delay configurable).
- **◀ Left / Right ▶ placement row:** one click moves the widget box to the left or right side of the screen, in both Edge-Dock and Floating modes. **Float / Edge** switches modes; Floating keeps the classic 2x2 grid, Edge stacks the 4 zones vertically in a scroll area.
- **📌 Pin Open:** pauses auto-hide during active trading (separate from Always-on-Top). Click again to resume.
- **Telemetry heartbeat dot** on the handle and header: green = live, amber = reconnecting/delayed, red = offline. While collapsed, the handle flashes green (pump) or red (dump) for ~2 s when an alert fires.
- **Manual coin order:** ▲ / ▼ buttons and drag-and-drop in Settings → Watchlist, saved to `crypto.watchlistOrder`.
- **Size controls:** Width and Height sliders in Settings → Layout & Fonts, plus drag the inner edge / top / bottom edges (Edge-Dock) or any edge or corner (Floating) to resize. Sizes are saved.
- **Individual panel sizes (4 boxes):** Settings → Layout & Fonts → **Panel Sizes (4 Boxes)** sets Width and Height for each zone (Currencies, Fed Rate, US Bonds, Crypto); **Reset Auto** returns every box to automatic sizing.
- **Typography:** font family, size, weight, row padding, background opacity; numeric labels use monospace tabular styling.
- **Sound:** volume slider 0–100 %, mute, and Test Sound ▲ Pump / ▼ Dump. Per-coin target price alerts (above → pump tone, below → dump tone) share the anti-spam cooldown.
- **Backup:** Export Settings / Import Settings (`settings.json`).
- Global hotkeys: **`Alt+T`** toggle dock, `Ctrl+Shift+M` mute, `Ctrl+Shift+G` ghost mode.

---

## 🔥 ليش تحمّل Financial Telemetry Widget؟

بدل ما تفتح 6 تبويبات بالمتصفح (TradingView + Investing + CME + Binance) وتستهلك الرام وتفوّت الحركات المفاجئة، **كل مؤشرات الماكرو والكريبتو قدامك بلوحة زجاجية داكنة وحدة** تشتغل فوق أي نافذة بدون ما تعيق شغلك أو شارتاتك:

- **صفر إعدادات معقدة:** حمّل ملف `.exe` واحد وشغّله مباشرة — ما يحتاج لا API Keys ولا اشتراكات ولا تثبيت Python.
- **تنبيهات صوتية تسبق السوق:** نغمة صعود مزدوجة (`Rapid Pump ▲`) ونغمة هبوط مزدوجة (`Rapid Dump ▼`) مبنية برمجياً بالصوت مع فلتر ضد الحركات الكاذبة وفترة تهدئة ضد السبام.
- **وضع الشبح (Ghost Click-Through):** بضغطة `Ctrl+Shift+G` يصير الويدجت شفاف للماوس — تشوف الأرقام فوق الشارت وتضغط من خلاله مباشرة!
- **ما يطفى ولا ينكسر:** لو مصدر تعطل أو صار ضغط (429/5xx) أو انقطع النت، يتحول تلقائياً للمصدر البديل أو الكاش مع شارات واضحة (`LIVE` / `DELAYED` / `CACHED` / `RECONNECTING`).

---


### ⚔️ مقارنة سريعة: ليش هذا الويدجت بدل المتصفح؟

| الميزة | Financial Telemetry Widget | 5 تبويبات متصفح + TradingView |
|---|---|---|
| **السعر والاشتراكات** | مجاني 100%، صفر API Keys | اشتراكات مدفوعة للتنبيهات والـ FX |
| **استهلاك الرام** | خفيف جداً (تطبيق مكتبي واحد) | مئات الميجابايتات لكل تبويب |
| **تنبيهات الصعود/الهبوط السريع** | فورية بالصوت + ومضة بصرية (`±1.5%`) | محدودة أو تتأخر وتضيع بين التبويبات |
| **العمل فوق الشارت بدون إعاقة** | وضع الشبح `Ctrl+Shift+G` (شفاف للماوس) | غير متوفر |
| **ثبات البيانات عند انقطاع النت** | تبديل تلقائي للمصادر + كاش ذكي | صفحة فارغة أو خطأ 429 |

---

## 🧩 اللوحات الأربع (4 Dedicated Zones)

| اللوحة | شنو تعرض بالضبط؟ | المصادر والبدائل (Failover) |
|---|---|---|
| **1. Global Currencies Index**<br/>مؤشر العملات العالمية | مؤشر الدولار **DXY** + أزواج **EUR/USD, GBP/USD, USD/JPY, USD/CHF** + **الذهب XAU/USD** مع التغيّر اليومي، أسهم الاتجاه، ومخطط مصغّر (Sparkline). | Yahoo Finance ← Frankfurter ECB ← Cache |
| **2. Fed Rate Monitor**<br/>مراقب فائدة الفيدرالي | نطاق الفائدة الحالي من الفيدرالي، عدّاد تنازلي لاجتماع **FOMC** القادم، واحتمالات **الخفض / التثبيت / الرفع** بأشرطة تقدم واضحة. | FRED (`DFEDTARL`/`DFEDTARU`) + عقود `ZQ=F` ← Cache |
| **3. USA Government Bonds**<br/>سندات الخزانة الأمريكية | عوائد **2Y / 5Y / 10Y / 30Y** مع التغيّر بنقاط الأساس (`bps`) + مؤشر **2Y–10Y Yield Spread** يميّز بين المنحنى العادي (`NORMAL`) والمقلوب (`INVERTED`). | US Treasury Daily Curve ← FRED (`DGS2/5/10/30`) ← Cache |
| **4. Live Crypto & Rapid Alerts**<br/>الكريبتو والتنبيهات السريعة | اختيار متعدد للعملات (**BTC, ETH, SOL, XRP, BNB...** + عملات مخصصة)، أسعار فورية عبر WebSocket، نسبة **Futures Funding Rate**، ومحرك تنبيهات صوتية وبصرية للصعود والهبوط السريع. | Binance Global WS (`data-stream.binance.vision`) ← Binance REST ← Cache |

---

## ⚙️ شلون يشتغل الويدجت؟ (Architecture & Controls)

```mermaid
flowchart LR
    A[Yahoo / FRED / US Treasury] -->|Async Poller + Failover| C[Disk Cache & Status Badges]
    B[Binance Global WebSocket] -->|Sub-second Stream + REST Fallback| D[Rapid-Move Alert Engine]
    D -->|Rolling Window + Cooldown + Vol Delta| E[Windows WAV Chimes & Alert Log]
    C --> F[PySide6 Frameless Dark-Glass UI]
    D -->|150ms Throttled UI Batch| F
```

### أبرز الأزرار والاختصارات:
- **`Pin`:** تثبيت الويدجت فوق جميع النوافذ (Always on Top).
- **`Op`:** شريط تحكم بالشفافية (40% – 100%).
- **`Strip`:** وضع الشريط المصغّر — يطوي اللوحات الأربع لسطر رفيع وقت الشغل أو التصفح ويرجعها بكلك.
- **`Ghost` (`Ctrl+Shift+G`):** وضع الشبح الشفاف للماوس (يعمل بشكل Global على مستوى الويندوز).
- **`Mute` (`Ctrl+Shift+M`):** كتم فوري لجميع الأصوات (Global Panic Mute).
- **`Snap`:** تثبيت سريع بأي زاوية من الشاشة + التصاق تلقائي بالحواف عند السحب.
- **Profiles:** التبديل السريع بين `Full 4-Zone` و`Macro Focus` و`Crypto Scalping`.
- **Macro Event Banner:** عدّاد علوي لأقرب حدث اقتصادي مهم (NFP / CPI / FOMC).

---

## 📥 التحميل والتشغيل (Quick Start)

### الطريقة الأولى: تحميل النسخة الجاهزة للويندوز (موصى بها)
1. حمّل الملف المباشر من صفحة [Releases](https://github.com/alrawiiiii/financial-telemetry-widget/releases/latest): **`FinancialTelemetryWidget.exe`**.
2. شغّل الملف مباشرة. *(إذا ظهر تحذير Windows SmartScreen لأن النسخة مفتوحة المصدر وغير موقّعة تجارياً: اضغط **More info** ← **Run anyway**).*

### الطريقة الثانية: التشغيل من الكود أو البناء بضغطة واحدة
```bat
git clone https://github.com/alrawiiiii/financial-telemetry-widget.git
cd financial-telemetry-widget
build_exe.bat
```
أو التشغيل المباشر:
```bat
pip install -r requirements.txt
python main.py
```

---

## ✅ الجودة والاختبارات (QA Report)
المشروع مفحوص بـ **23 اختبار آلي وحقيقي** يشمل فحص الـ WebSocket الحي، أخطاء 429 و5xx، JSON تالف، قطع الإنترنت، تلف `config.json`، سبام 500 تك، وتعدد الشاشات. التفاصيل الكاملة موجودة في [`QA_REPORT.md`](QA_REPORT.md) والدليل العربي المختصر في [`README_AR.md`](README_AR.md).
