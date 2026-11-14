# HUD: referans tasarım ↔ mevcut Kontrol Merkezi — eksikler ve sonraki aşama planı (P2-5)

Referans: `örnek hud/Ekran görüntüsü 2026-11-10 234337.png` (kopyası `docs/reference/hud/`).
Mevcut: `hud/control_center.py` (636 satır) + `hud/viewmodel.py` (413 satır, Tk'siz, testli).
Bu belge **yalnızca analiz ve plan**; bu aşamada tasarım değişikliği yapılmadı.
Kısıtlar: Tk 9.0 (Qt/web yok), ViewModel sözleşmesi korunur, onay yalnızca HUD'dan.

## 1. Bileşen karşılaştırması

| Referans bileşeni | Mevcut durum | Veri kaynağı hazır mı? | Boşluk |
|---|---|---|---|
| Sol gezinme (Command Center, AI Core, Agents, Tasks, Calendar, Memory, Conversations, Knowledge Base, Tools&Skills, Workflows) | Yok; sol panel kutu listesi (sohbet, önceki görevler, projeler, skill, hafıza, rutin) | Kısmen (`tasks`, `memory_items`, `skills`, `tools`, `projects`, `routines`) | Gezinme çubuğu + sayfa/sekme yönlendirmesi; rozet sayaçları |
| Üst durum şeridi ("SYSTEM STATUS • OPTIMAL", saat/tarih) | Düz metin `status` etiketi | Evet (`status()`: bağlantı, kaynak, bütçe, aktif görev, onay) | Renkli durum hapı, büyük saat, tarih |
| Arama, bildirim, ayar, operatör rozeti | Yok | Hayır (arama için indeks yok; bildirim = olay veriyolu + onaylar) | Arama kutusu (başta yalnızca araç/görev/hafıza filtresi), bildirim listesi, ayar penceresi |
| AI Core Overview (AI Core, Memory, Voice, Agents, LLMs, System durum satırları) | Yok | Kısmen: bağlantı, hafıza sayısı, araç sayısı; "LLMs" ve "Agents" için gerçek sayaç yok | Özet kartları. "LLMs 4 connected" **gösterilmemeli**: yalnızca Gemini gerçek; diğerleri bağlı değil (`providers-status.md`) |
| Merkez orb ("JARVIS AI CORE v3.0.0") | Var (Canvas orb + ses dalgası, 210 px) | Evet | Görsel kalite (parlama, halka, yörünge; PIL sabit varlık) — master plan %60–70 yakınlık bekliyor |
| Live Intelligence Feed | Yok (feed araçları + olay veriyolu var) | Kısmen: `EventBus`, onaylı feed kaynakları; `feed_network` kapalı | Olay akışı paneli. Dış içerik **güvenilmeyen** işaretli gösterilmeli |
| Active Agents (Coding, Research, Memory, Browser, Task, System) | Yok; "çalışan araçlar/görevler" listesi var | Kısmen: görev defteri + job lane'leri; ajan kavramı yok | Ajan kartları ya araç/lane kartlarına eşlenir ya da çıkarılır (sahte "Active/Standby" gösterme) |
| Mission Timeline | Yok; görev listesi + adım etiketi var | Evet: `previous_tasks`, `task_detail`, `steps` | Zaman çizelgesi bileşeni |
| Quick Commands (yeni görev, takvim, sesli sohbet, iş akışı) | Yok; komut kutusu + dosya ekleme var | Kısmen | Hızlı komut düğmeleri (hepsi mevcut tool/UI eylemine bağlanmalı) |
| System Monitor (CPU/RAM/Disk halkaları) | Yazı etiketi `res_label` | Evet (`resources()` sampler) | Halka/ark göstergeleri (Canvas) |
| Memory Insights (anı sayısı, oturum turu, araç çağrısı, harita) | Yok; hafıza listesi + onay bekleyenler var | Kısmen (`memory_items`, görev sayısı) | Sayaç kartı; "memory map" ertelenmeli |
| LLM Status (Claude, OpenAI, Gemini, Groq, Ollama…) | Yok; `live_usage_status`, bütçe var | Yalnızca Gemini | Sağlayıcı kartı: yalnızca gerçek durum (Gemini bağlı; diğerleri "uygulanmadı") |
| Voice Status paneli + "Tap to Speak" | Yok (orb ses dalgası var) | Evet: `ui` durumu, mic bayrakları | Ses durum kartı + mikrofon düğmesi (mute/pause ile uyumlu) |
| Focus Mode | Yok | Hayır | İsteğe bağlı; düşük öncelik |
| Alt çubuk (konum, hava, ağ) | Yok | Konum/saat: `engines.local`; hava: ağ gerektirir; ağ durumu: sampler | Konum/saat/ağ göstergesi; hava ağ onayı gerektirir |
| "TALK TO JARVIS" büyük düğme + Executive Briefing | Yok; briefing aracı var (`briefing_tools`) | Evet (`core/briefing.py`) | Alt çubuğa konuşma düğmesi, briefing düğmesi |
| Kozmetik: gradyan paneller, cam efekti, ikon seti, Inter/benzeri font | Düz renkli paneller, Consolas/Segoe UI | PIL ile üretilmiş sabit varlık gerekir | Tema modülü (renk/font/ikon jetonları) |

### Mevcutta olup referansta olmayanlar (korunmalı)
Onay bandı (ONAYLA/REDDET, geri sayım), dosya ekleme + çalışma alanı bağlama, canlı ekran önizleme (varsayılan kapalı), görev duraklat/iptal/devam, grant (L2) yönetimi, skill onay/engelleme, hafıza onayı, rutin onayı, log sekmesi, bütçe/Live kullanım göstergesi. Bunlar P0'da güvenlik açısından kritik hale geldi; yeni tasarım bunları **kaldırmamalı**, yeniden konumlandırmalı.

## 2. Dürüstlük kuralı (tasarım yanıltmamalı)
Referanstaki bazı kartlar mevcut gerçekle çelişir: "4 LLM connected", "Agents 2 running", "Memory 3,380". Bunlar sahte sayı olarak çizilmez. Her kart ya gerçek ViewModel verisinden beslenir ya da "bağlı değil / uygulanmadı" yazar (bkz. `feature_status`, `providers-status.md`).

## 3. Sonraki HUD aşaması için teknik plan (HUD-V2.1)

### Mimari
1. **Tema katmanı** — `hud/theme.py`: renk/font/boşluk jetonları (şimdi `control_center.py` içinde dağınık sabitler). Tek yerden değişir.
2. **Bileşen kütüphanesi** — `hud/widgets.py`: `Card`, `StatusPill`, `RingGauge` (Canvas yay), `Sparkline`, `NavButton`, `BadgeCount`, `TimelineRow`. Tk'ye özgü, ViewModel'den bağımsız çizim; hepsi `update(data: dict)` arayüzü.
3. **ViewModel genişletme** (Tk'siz, testli): `overview()` (AI Core Overview satırları), `llm_status()` (yalnızca gerçek sağlayıcılar), `timeline(limit)`, `intel_feed(limit)` (olay veriyolu → satırlar, kaynak güvenilirliği işaretli), `memory_stats()`, `quick_commands()` (kayıtlı eylemler listesi). Her biri `tests/test_hud*.py` ile test edilir.
4. **Yerleşim** — `ControlCenter._build` bölünür: `_build_nav`, `_build_header`, `_build_center`, `_build_right`, `_build_footer`; her biri kendi sınıfı/dosyası (`hud/pages/…`). 636 satırlık tek dosya parçalanır (davranış korunarak, önce yeniden düzenleme commit'i).
5. **Yenileme** — mevcut `refresh` döngüsü kalır; bileşenler yalnızca veri değiştiğinde çizer (Canvas yeniden çizim maliyeti için fark kontrolü).

### Aşamalar (her biri ayrı dal/commit, geri alınabilir; bayrak `control_center` korunur)
| Aşama | İçerik | Doğrulama |
|---|---|---|
| A | Yeniden düzenleme: `theme.py`, `widgets.py`; davranış değişmez | Mevcut testler aynen yeşil |
| B | Üst şerit (durum hapı, saat/tarih) + sistem monitörü halkaları + alt çubuk (konum/saat/ağ) | ViewModel testleri + elle ekran |
| C | Sol gezinme + sayfa yönlendirme; mevcut kutular sayfalara taşınır (hiçbiri silinmez) | Kullanıcı akışı listesi (onay, ek, proje) elle |
| D | Orb görsel iyileştirme (PIL varlıkları) + Voice Status + Talk düğmesi | Cihazda elle: mikrofon/pause uyumu |
| E | Mission Timeline, Live Feed, Memory Insights, LLM Status (gerçek veriyle) | ViewModel testleri; sahte veri yok testi |
| F | Arama, bildirimler, ayarlar | Kullanılabilirlik elle |

### Riskler / açık noktalar
- Tk 9.0 Canvas performansı: halka/dalga animasyonu için ≤ 30 fps sınırı ve fark kontrolü; ölçülmedi → **NOT VERIFIED**.
- DPI/çift monitör yerleşimi cihazda doğrulanmadı (master plan [?]).
- Yeni görsellerin (PIL) üretimi ek bağımlılık gerektirebilir: kurulum **ayrı onay** ister.
- Referans görsel Tk ile birebir elde edilemez (master plan: yaklaşık %60–70).
- Onay bandı her sayfada görünür kalmalı (gezinme eklenince kaybolmamalı) — A ve C aşamasında test edilir.
- Otomatik test yalnızca ViewModel/mantığı kapsar; görünüm doğrulaması elle → NOT VERIFIED.
