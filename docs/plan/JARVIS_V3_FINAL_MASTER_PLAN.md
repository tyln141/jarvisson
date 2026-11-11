# JARVIS V3 — Nihai Master Plan

Tarih: 2026-11-11 · Durum: kodlama öncesi son plan · Önceki `Analiz.txt` değiştirilmedi.

**Son düzeltme (3 madde):** (1) S1-00 güvenli yedek: sır içermeyen, doğrulanmış ZIP; başarısızsa sprint başlamaz (§1.3, §19.2, §20). (2) S1-01: taşıma yerine güvenli **kopyalama**, orijinaller yerinde kalır (§20, §21.1). (3) S1-06: Live token muhasebesi kurulu SDK'ya (`google-genai` 2.34.0) göre doğrulandı ve yeniden tanımlandı; kümülatif/artımlı belirsizliği nedeniyle bütçeye bağlama S2-03'e ayrıldı (§13.5, §14, §15, §20).

Kanıt etiketleri: **[D]** bu oturumda ölçüldü/çalıştırıldı · **[O]** kod/belge okundu · **[Ö]** öneri · **[?]** bilinmiyor, ölçülmeli.

---

## 1. Projenin değişmez ilkeleri

### 1.1 Kesinleşmiş kararlar (tekrar sorulmayacak)
1. Mevcut Python mimarisi korunur, sıfırdan yazım yok.
2. HUD: Tkinter / Tk 9.0. Web ve Qt kapsam dışı.
3. Gemini Live mimarisi sesli asistanın temelidir, korunur.
4. ToolGateway, politika, denetim izi ve onay mekanizması korunur ve geliştirilir.
5. Varsayılan otonomi L1. L2 kontrollü görev paketleriyle, L3 ileri aşamada ve sınırlandırılmış.
6. Kritik ve dış etkili eylemler kullanıcı onayı ister.
7. Binance Trading Engine kapsam dışı.
8. Eski V1 klasörüne (`C:/Users/tayla/JARVIS`) izinsiz müdahale yok.
9. Her kod değişikliğinde yedek, test ve geri alma planı bulunur.
10. Mevcut özellikler ve 235 testin geriye dönük uyumluluğu korunur.

### 1.2 Mimari değişmezler [O]
- Her araç çağrısı `ToolGateway.admit()` içinden geçer.
- Politika fail-closed: bilinmeyen risk = `write`; `critical` bayrakla kapanmaz.
- Onay yalnızca HUD'dan; sesli "evet" onay değildir.
- Denetim izi (JSONL, sır maskeli) her karar ve sonucu kaydeder.
- Otonomi seviyesini model değil politika ve kullanıcı belirler.

### 1.3 Git ve güvenlik kuralları
- `main`'e doğrudan commit yok. Her görev `wp/<id>-<kısa-ad>` dalında yapılır.
- Push yok. `main`'e birleştirme yalnızca kullanıcı onayıyla, yerelde.
- Kullanıcı onayı olmadan riskli dosya silme yok.
- API anahtarı ve gizli dosya değerleri terminale veya rapora yazılmaz (yalnızca yol, sayı, uzunluk).
- Gerçek dış etkili işlemler (WhatsApp gönderimi, yayın, silme) izinsiz denenmez.
- MCP sürümleri sabitlenir, gereksiz yetkiler azaltılır.
- Toplu otomatik düzeltme (`ruff --fix`, toplu biçimlendirme) yok.
- **Yedekleme:** sır içeren dosyalar (`.env`, anahtar/token/kimlik dosyaları, DPAPI deposu, kişisel hafıza) yedeğe **dahil edilmez** ve başka bir konuma kopyalanmaz; şüpheli dosyalar otomatik dahil edilmez, kullanıcıya raporlanır. Yedek başarısızsa sprint başlamaz (S1-00).
- **Dosya koruma:** kullanıcının referans/rapor dosyaları (`örnek hud/`, `Analiz.txt`, raporlar) taşınmaz veya silinmez; yalnızca hash'i doğrulanmış kopyalar oluşturulur (S1-01).
- **Kayıt:** `084b748 fix: add tzdata...` commit'i, kullanıcının açık talimatıyla `main` üzerinde yapıldı. Bu kuraldan önceki tek istisnadır.

---

## 2. Mevcut mimari ve kod tabanı

### 2.1 Konumlar [D]
| Ne | Yol |
|---|---|
| Canlı V3 | `C:/Users/tayla/OneDrive/Desktop/jarvis` (git `main`) |
| Git deposu | `C:/Users/tayla/.jarvis-git/jarvis.git` (OneDrive dışı; çalışma klasöründe yönlendirme dosyası) |
| Python 3.14 ortamı | `%LOCALAPPDATA%/JARVIS/venv314` (3.14.7) |
| Çalışma verisi | `%APPDATA%/JARVIS` (audit, config, jarvis.db, memory.db, DPAPI sırları) |
| Yedek | `C:/Users/tayla/JARVIS_BACKUPS` |
| Eski V1 | `C:/Users/tayla/JARVIS` (dokunulmaz) |

### 2.2 Katmanlar [O]
| Katman | İçerik |
|---|---|
| Giriş/UI | `main.py` (1618 satır), `ui.py` (~96 KB, 115 metot), `wakeup_listener.py`, `hud/` (Kontrol Merkezi + ViewModel) |
| Canlı ses | `JarvisLive` (31 metot): Gemini Live v1alpha, mikrofon/hoparlör, araç çağrıları, `live/reconnect.py` |
| Çekirdek | `core/`: gateway, policy, approvals, audit, redaction, jobs, planner, executor, orchestrator, memory_store, models (yönlendirme + bütçe), skills, features, secure_storage, events, runtime |
| Motorlar | `engines/local` (konum/hava/saat), `engines/system` (monitör, pencere, telemetri, sandbox dosya), `engines/creator`, `engines/dev` |
| Araçlar | `tools/`: 50 `ToolDef` (19 read, 22 write, 8 high, 1 critical) + `main.py` içinde 21 yerleşik; toplam 71 bildirim |
| Depolama | SQLite (jarvis.db, memory.db), JSON hafıza/config, DPAPI sırlar |

### 2.3 Doğrulanmış sağlık durumu [D]
- 235/235 test Python 3.12 ve 3.14.7'de geçiyor. `pip check` temiz.
- Pyright `basic`: 140 hata (kaynak 80, test 60). Ruff: 233 bulgu, `ruff.toml` yok.
- Creator render testi: 26/28 (dar kaynak çöküyor, SAR 404:405).
- 16 modül GUI açmadan 3.14'te içe aktarıldı.
- FFmpeg/FFprobe 9.0.2 kurulu.

### 2.4 Hiç doğrulanmamış [?]
Gemini Live bağlantısı, model adlarının güncelliği, mikrofon/hoparlör, çift alkış, Tk 9.0 HUD açılışı, çift monitör ve DPI, `analyze_screen(monitor_N)`, Creator araçlarının Gemini üzerinden çağrılması, YouTube gerçek hesap akışı.

---

## 3. Hedef mimari ve kapsam matrisi

```
 Kullanıcı (ses / yazı / HUD)
        │
 ┌──────▼────────────────────────────────────────────┐
 │ Orb overlay + Komuta Merkezi (HUD V2, Tk 9.0)      │ ← ViewModel sözleşmesi (Tk'siz, testli)
 └──────┬────────────────────────────────────────────┘
 ┌──────▼───────┐   ┌───────────────┐   ┌────────────┐
 │ Gemini Live  │──►│ Mission       │──►│ EventBus   │──► HUD, Audit, Feed, Metrik
 │ (ses)        │   │ Orchestrator  │   └────────────┘
 └──────────────┘   └──────┬────────┘
                    Plan → Adım → Araç
                    ┌──────▼────────┐
                    │ ToolGateway   │ ← Politika + otonomi seviyesi + grant + bütçe
                    └──────┬────────┘
   local · system · creator · dev · social(ileride) · knowledge(ileride)
                           │
                  LLM sağlayıcı soyutlaması (Gemini; diğerleri ileride)
```

### 3.1 Kapsam matrisi (hiçbir özellik silinmedi)
Durum, koda bakılarak çıkarıldı [O/D]. "Faz" bölüm 15'teki numaralardır.

| Özellik | Kodda bugün | Önceki planda | Bu planda / Faz |
|---|---|---|---|
| Agent Core, görev orkestrasyonu | Var: orchestrator, planner (≤8 adım), executor, jobs | Vardı | Genişler: mission + roller, Faz 3 |
| Uzman ajan rolleri | Yok (`delegate_task` arka plan işi başlatır) | "Rol profili" | Faz 3 (rol = yönerge + araç allowlist + bütçe + lane) |
| Task Manager, arka plan görevleri | Var: kalıcı SQLite, kaynak şeritleri, gerçek iptal | Vardı | Lane'ler Faz 3 |
| Global/Project Memory | Var: kapsam, güven, TTL | Vardı | Sınır + özet Faz 2–3 |
| Knowledge / Skill ekosistemi | Skill: karantina, hash'li onay, engelleme, `use_skill`. `skills/` klasörü yok. Knowledge Base: yok | Eksikti (**düzeltildi**) | Faz 6 (bölüm 8, 9) |
| Skill keşfi, güvenlik analizi, onaylı yükleme | Statik denetim (`audit`) ve onay var; **keşif ve kurulum akışı yok** | Eksikti | Faz 6 |
| Developer Engine | Var: korumalı yama, git, runner, debug döngüsü (7 araç) | Vardı | Diff onayı Faz 6 |
| Creator Engine | Var: kesme, dikey, vurgu (SRT), kapak, taslak, YouTube kapısı | Vardı | Faz 5 |
| Adobe entegrasyonu | JSX üretici, `aerender` komut kurucu, FCPXML; **gerçek uygulamada doğrulanmadı** | Zayıftı (**düzeltildi**) | Faz 5 doğrulama; DaVinci Resolve ile FCPXML denemesi [?] |
| Video analizi, highlight, otomatik düzenleme | Highlight yalnızca SRT metninden; görsel/ses analizi yok | Kısmen | Faz 5: sahne tespiti, ses enerjisi, transkript |
| Thumbnail | Var (PIL) | Vardı | Faz 5 iyileştirme |
| YouTube | OAuth PKCE, yükleme, analitik, yayın kapısı (yalnız sahte HTTP testi) | Vardı | Gerçek private deneme Faz 5 |
| Instagram, TikTok, X, LinkedIn | **Yok.** `drafts.PLATFORMS` yalnızca etiket listesi | **Hiç yoktu (düzeltildi)** | Faz 8, platform başına ayrı onay (bölüm 6.4) |
| Gemini Live, sesli asistan | Var, doğrulanmadı | Vardı | Faz 1 doğrulama |
| Çift monitör, ekran analizi | Var, cihazda doğrulanmadı | Vardı | Faz 1 + HUD |
| System Engine | Var (16 araç) | Vardı | Sürer |
| Model yönlendirme, API bütçesi | Var; **Live kullanımı bütçe dışı** | Vardı | Gözlem defteri Sprint 1 (S1-06); bütçeye bağlama Faz 2 (S2-03) |
| Live Intelligence Feed | Yok | Taslakta "yeni" | Faz 4 (iç olaylar), Faz 8 (dış kaynaklar) |
| HUD V2 | Kontrol Merkezi var (290 satır) | Vardı | Faz 4 |
| Executive Briefing | Yok | WP-36 | Faz 8 |
| Otonomi L0–L3 | Yok (bugün ≈ L1) | Vardı | L1 Faz 3, L2 Faz 7, L3 Faz 8 |
| Güvenlik, izin, onay, audit | Var, güçlü | Vardı | Geliştirilir |
| LLM sağlayıcıları | Yalnız Gemini | **Plandan çıkarılmıştı (düzeltildi)** | Soyutlama Faz 3, ek sağlayıcılar Faz 8+ (bölüm 10) |

---

## 4. Agent Core ve ajan rolleri

### 4.1 Tanım [Ö]
Ajan, bağımsız süreç veya serbest LLM döngüsü **değildir**. Ajan = **rol profili**:
- sistem yönergesi,
- izinli araç listesi (allowlist),
- token bütçesi ve zaman sınırı,
- kaynak şeridi (lane),
- varsayılan otonomi seviyesi.

Tüm roller aynı `Orchestrator`, `Planner` ve `ToolGateway` üzerinden çalışır; güvenlik modeli bölünmez.

### 4.2 Roller
| Rol | Amaç | Araç kümesi (özet) | Lane |
|---|---|---|---|
| `coder` | Kod okuma, yama, test | dev_*, git_info, file_read/search | dev |
| `researcher` | Bilgi toplama | web/okuma araçları, knowledge arama | net |
| `creator` | Video, kapak, taslak | video_*, make_thumbnail, draft_* | media |
| `system` | Monitör, pencere, telemetri | list_*, system_status, workspace | system |
| `memory` | Hafıza ve proje bağlamı | project_memory_*, save/delete_memory | llm |
| `browser` (ileride) | Tarayıcı işleri | browser_control (onaylı) | net |
| `task` | Genel koordinasyon | agent_tools (list/status/cancel) | llm |

Taslaktaki "Active Agents" paneli bu rollerin canlı durumunu (boşta/çalışıyor/bütçe) gösterir.

### 4.3 Mission modeli
`Mission` (kullanıcı hedefi) → `Plan` (≤8 adım, kod doğrular) → `Step` → `ToolCall`. Her adım risk, bütçe, süre ve sonuç kaydı taşır. Planlayıcıda `delegate_task` özyinelemesi bilerek yasak kalır.

### 4.4 Lane'ler (kaynak şeritleri)
`llm` (düşük eşzamanlılık, bütçeli) · `media` (ffmpeg, eşzamanlı **1**) · `dev` · `system` · `net`. Donanım: i5-9400F, 16 GB RAM, RTX 2060 6 GB; iki ağır render aynı anda çalıştırılmaz. NVENC kullanılabilirliği **[?]** denenecek.

### 4.5 Otonomi seviyeleri
| Seviye | Davranış | Durum |
|---|---|---|
| L0 Danışman | Plan gösterir, araç çalıştırmaz | Seçilebilir |
| **L1 Gözetimli** | `read` otomatik; `write/high/critical` onaylı | **Varsayılan** |
| L2 Görev paketi | Kullanıcı bir mission'ı onaylayınca kapsamındaki `write` çağrıları otomatik. `high/critical` ve dış etkili çağrılar her zaman onaylı | Faz 7 |
| L3 Rutin | Önceden onaylı, sınırlı, geri alınabilir zamanlanmış işler | Faz 8 |

**Grant [Ö]:** hangi araç, hangi klasör kökü, kaç çağrı, ne kadar süre, hangi bütçe. Süre veya mission bitince düşer. `critical` ve dış etkili çağrıları (WhatsApp gönderimi, kalıcı silme, YouTube/sosyal yayın) hiçbir zaman kapsamaz. Taint (güvenilmeyen içerik okundu) oluşursa grant askıya alınır.

---

## 5. HUD V2 (Tk 9.0)

### 5.1 Karar
Renderer Tk'de kalır. `HudViewModel` (Tk'den bağımsız, testli: `tests/test_hud.py`) korunur. Orb ve mevcut sesli arayüz (`ui.py`) korunup Komuta Merkezi ile bütünleştirilir. Referans görseldeki bilgi mimarisi mümkün olduğunca korunur. Görsel yakınlık Tk Canvas ile yaklaşık %60–70 beklenir [Ö, ölçülmedi]; parlama ve ikonlar PIL ile üretilmiş sabit varlıklarla sağlanır.

### 5.2 Panel planı (15 panel)
| # | Panel | Veri kaynağı | Bugün | Faz |
|---|---|---|---|---|
| 1 | Komuta Merkezi (ana ekran) | tüm paneller + orb | kısmen | 4 |
| 2 | Aktif Görevler | `core/jobs`, plan checkpoint | var, sade | 4 |
| 3 | Aktif Ajanlar | rol profilleri + lane durumu | yok | 4 (Faz 3'e bağlı) |
| 4 | Live Intelligence Feed | EventBus olayları (iş bitti, bütçe uyarısı, onay, sistem uyarısı) | yok | 4 (iç), 8 (dış) |
| 5 | Sistem Monitörü | `engines/system/telemetry` | var (metin) | 4 (gösterge) |
| 6 | Hafıza | `core/memory_store` | liste var | 4 |
| 7 | Skill ve Araç Yönetimi | `core/skills`, registry | var (Onayla/Engelle) | 4, 6 |
| 8 | Creator | medya işleri, taslaklar, takvim | yok | 5 |
| 9 | Developer | dev işleri, diff, test sonuçları | yok | 6 |
| 10 | LLM Sağlık Durumu | sağlayıcı sağlık kontrolü | yok | 3 (Gemini), 8+ |
| 11 | API ve Token Bütçesi | `BudgetManager` (+ Live kullanımı) | şerit var | 2 (veri), 4 |
| 12 | Onay Merkezi | `ApprovalBroker` | ayrı pencere | 4 |
| 13 | Güvenlik Durumu | seviye, taint, bayraklar, çalışma alanı kökleri | yok | 4 |
| 14 | Audit Geçmişi | `core/audit` JSONL | yok | 4 |
| 15 | Ayarlar | `app_config`, bayraklar, ses | `ui.py` içinde | 4 |

Taslakta **olmayan** ama zorunlu: Onay Merkezi, Güvenlik Durumu, Bütçe, Audit, ACİL DURDUR (her zaman görünür).

### 5.3 Çift monitör, DPI, önizleme, yerleşim
- **DPI:** Tk başlatılmadan önce süreç DPI farkındalığı belirlenir (per-monitor); ölçek Tk 9.0'da tek yerde okunur; yazı boyutları ölçeğe bağlanır. Cihazda doğrulama zorunlu (Faz 1).
- **Pencere yerleşimi:** mevcut `pick_monitor_geometry` (birincil olmayan ilk monitör) korunur; monitör seçimi kullanıcı ayarı olur ve bellekte tutulur. Çalışma alanı penceresi görünür bir ekran alanı dışına taşmaz (kontrol testli).
- **Ekran seçimi:** `engines/system/monitors` (indeks, çalışma alanı sınırları) tek kaynak.
- **Önizleme performansı:** varsayılan kapalı (gizlilik); açıksa ayrı thread, ≤2 fps, yakalamadan sonra küçültme, Tk'ye yalnızca hazır görüntü iletilir. Hata önizlemeyi kapatır ve HUD'a yazar.
- **Güncelleme:** olay tabanlı + yoklama yedeği; liste seçimi korunur; animasyon döngüsü pencere kapanınca iptal edilir.
- **Erişilebilirlik:** klavye kısayolları (ACİL DURDUR dahil), kontrast kontrolü, tasarım jetonları tek modülde.
- **Tk 9.0 riski:** hiç açılmadı [?]. Faz 1'de duman testi; HUD `control_center` bayrağıyla kapatılabilir (geri alma).

---

## 6. Creator Engine

### 6.1 Mevcut [O/D]
Kesme (`cut_cmd`), dikey (`vertical_cmd`), sessizlik tespiti, SRT tabanlı vurgu, kapak, taslak/takvim, Premiere XML, After Effects JSX, YouTube OAuth ve yayın kapısı (`critical`, içerik özetine bağlı, varsayılan private). Gerçek render testi: kesme, senkron (8 ms), H.264/AAC, 9:16 doğrulandı. Hatalar: 9:20 kaynakta çökme, SAR 404:405.

### 6.2 Hedef boru hattı
ingest → ses ayırma → transkript → vurgu seçimi (metin + ses enerjisi + sahne tespiti) → kesme → dikey/yatay → altyazı yakma → ses normalizasyonu → kapak → taslak → onay → yayın.

### 6.3 İşler
`concat`/`extract_audio`/`frame` gerçek render testleri · altyazı yakma (`subtitles`) · `loudnorm` · sahne tespiti · `media` lane ve ilerleme (`-progress`) HUD'a · NVENC denemesi (CPU'ya düşme ile) · transkript (varsayılan Gemini, yeni bağımlılık yok) · Adobe: Premiere XML ve AE JSX gerçek içe aktarma doğrulaması (kullanıcıda uygulama varsa; DaVinci Resolve FCPXML'i de okur [?]) · YouTube gerçek private deneme (kullanıcı OAuth istemcisiyle, onaylı).

### 6.4 Sosyal platformlar (Instagram, TikTok, X, LinkedIn)
Bugün yalnızca etiket. **Ertelendi**, silinmedi. Gerekçe: her platform ayrı API erişimi/onayı ister (Instagram: işletme hesabı + Graph API; TikTok: Content Posting API onayı; X ve LinkedIn: ücretli/onaylı API katmanları), hesap politikası riski vardır ve YouTube akışı henüz gerçek hesapla doğrulanmadı. Faz 8'de her platform: ayrı OAuth, DPAPI sırlar, aynı `critical` yayın kapısı (içerik özeti + başlık + gizlilik eşleşmesi), varsayılan taslak/özel. Sıra önerisi: YouTube (doğrula) → X → LinkedIn → Instagram → TikTok.

---

## 7. Developer Engine

### 7.1 Mevcut [O]
`dev_patch` (hepsi-ya-hiç, yedekli, kendi kaynağını varsayılan reddeder), `dev_patch_undo`, `git_info`, `git_branch`, `git_commit` (korumalı dallara commit yok, push yok, hook kapalı), `dev_run` (izinli liste, temizlenmiş ortam, zaman aşımı; OS sandbox **değil**, `high` risk), `dev_debug_loop`. `dev_self_modify` kapalı.

### 7.2 Hedef
Test-güdümlü mission: kapsam → plan → yama taslağı → **HUD'da diff onayı** → testler → rapor. Test çalıştırıcı `venv314` kullanır. OS düzeyi izolasyon (Windows Sandbox, Job Object) Faz 6'da **değerlendirilir**, vaat edilmez; mevcut dürüst sınır korunur.

### 7.3 Düzeltme
`gitguard` modül yüklenirken her çalışmada bir `jarvis-nohooks-*` geçici klasörü açıp silmiyor [D: kod okundu, %TEMP%'te 11 klasör]. Tek sefer oluşturma ve çıkışta temizlik.

> Serena, Pyright ve Ruff Claude Code'un geliştirme araçlarıdır; JARVIS'in kendi Dev motoruyla karıştırılmaz.

---

## 8. Memory ve Knowledge

### 8.1 Mevcut [O]
`core/memory_store` (SQLite): kapsam (`global`, `project:*`), güven (`trusted`/`untrusted`; modelin yazdığı kayıt untrusted), TTL, temizlik. Eski `memory/memory_manager.py` JSON hafızası Live sistem istemine enjekte edilir.

### 8.2 Sorunlar [O]
- `format_memory_for_prompt` üst sınırsız: bütün kategoriler ve **tüm WhatsApp kişileri** her bağlantıda sistem istemine gider (token + gizlilik).
- İki hafıza sistemi (JSON + SQLite) birlikte yaşıyor.

### 8.3 Plan
1. Enjeksiyona üst sınır ve öncelik; kişi rehberi istemden çıkar, aramayla alınır (Faz 2, canlı doğrulamadan sonra).
2. Mission sonu "öğrenilenler" untrusted olarak yazılır; kullanıcı HUD'dan onaylar/siler.
3. Hafıza paneli (Faz 4): arama, güven rozeti, silme.
4. **Knowledge Base (Faz 6):** proje belgeleri için kapsamlı yerel indeks (SQLite FTS5 [?], yeni bağımlılık yok), içerik `untrusted`, kaynak yolu ve hash'iyle. Vektör veritabanı şimdilik yok (ölçek ve bağımlılık gerekçesi yok).
5. JSON → SQLite tek kaynağa geçiş, geriye dönük okuma ile (Faz 6, testli, yedekli).

---

## 9. Skill Ecosystem

### 9.1 Mevcut [O]
`core/skills.py`: klasör denetimi (`audit`), durumlar `approved | quarantined | changed | blocked`, hash'li onay, engelleme, istem dizini (`index_text`, en fazla 10), `match`, `load`. Skill içeriği yalnızca yönerge olarak kullanılır, kod çalıştırmaz. `skills/` klasörü bugün yok. HUD'da Onayla/Engelle var.

### 9.2 Eksik
Keşif (güvenilir kaynaklardan listeleme), HUD'da güvenlik analizi raporu, onaylı kurulum akışı, güncelleme algılama (hash değişimi `changed` olarak var).

### 9.3 Plan (Faz 6)
1. **Keşif:** yerel klasör ve (onaylı) uzak kaynak listesi; indirme yalnızca kullanıcı tetiklemesiyle.
2. **Analiz:** statik denetim + risk özeti (hangi araçları çağırmayı öneriyor, yasak kalıplar, boyut) HUD'da gösterilir.
3. **Kurulum:** `skills/` altına kopyalama → otomatik **karantina** → kullanıcı onayı → hash sabitleme.
4. Skill hiçbir zaman kod çalıştıramaz, araç riskini yükseltemez; allowlist rol profilleriyle birleşir.

---

## 10. Model ve API yönetimi

### 10.1 Mevcut [O]
`ModelRouter` (lite/fast/strong; varsayılan gemini-2.5-flash-lite/flash/pro), `BudgetManager` (günlük 1 M, aylık 20 M, görev başına 150 K token; %80 uyarı, %100 durdurma, %80 üstünde otomatik küçük modele geçiş). Live modeli `main.py` içinde sabit: `models/gemini-2.5-flash-native-audio-latest`. Model adlarının güncelliği **[?]** doğrulanmadı.

### 10.2 Sağlayıcı soyutlaması (mimaride şimdi, entegrasyon sonra)
- **`LLMProvider` arayüzü:** `generate(kind, prompt, system)` → metin + giriş/çıkış/düşünme token sayıları; `health()`; `list_models()`; model → katman eşlemesi.
- **Ayrı `LiveProvider`:** sesli oturum soyutlamasının dışında kalır, Gemini Live korunur.
- **Yönlendirici:** katman → (sağlayıcı, model). Yedek zincir ve sağlık durumuna göre geçiş.
- **Bütçe:** sağlayıcı ve model başına kayıt; Live kullanımı dahil (bugün **eksik**: gözlem defteri Sprint 1, bütçe uygulaması Faz 2'de semantik doğrulandıktan sonra).
- **Maliyet takibi:** fiyat koda yazılmaz; token sayıları kaydedilir, fiyat kullanıcı yapılandırmasındandır.
- **Veri çıkışı bildirimi:** harici sağlayıcıya veri gidiyorsa HUD'da gösterilir; hassas kapsamlar (ekran görüntüsü, kişi rehberi) varsayılan olarak yerel/Gemini dışına gitmez.

### 10.3 Sağlayıcı sırası
| Sağlayıcı | Rol | Durum |
|---|---|---|
| Gemini | Live + genel LLM | Mevcut, korunur |
| Anthropic / OpenAI | Güçlü akıl yürütme, kod | Faz 8+, ayrı onay, DPAPI anahtar |
| Groq | Hızlı ve ucuz sınıflandırma | Faz 8+ |
| Ollama (yerel) | Gizlilik, anahtarsız (RTX 2060 6 GB sınırlı model boyutu) | Faz 8+ [?] |

"LLM Sağlık Durumu" paneli baştan tüm sağlayıcıları listeler; yapılandırılmamış olanlar gri "yapılandırılmadı" görünür.

---

## 11. Sistem ve monitör entegrasyonu

- **Var [O]:** monitör/pencere listeleme ve taşıma, telemetri, sandbox dosya işlemleri (Geri Dönüşüm Kutusu, geri alma günlüğü), `analyze_screen(target="monitor_N")`.
- **Doğrulanacak [?]:** DPI, çoklu monitör yakalama, ikinci monitöre HUD yerleşimi (Faz 1).
- **Ekran analizi gizliliği:** ekran içeriği taint üretir; yazma araçları onay ister; önizleme varsayılan kapalı.
- **Pyright:** `engines/system/windows.py` 35 hata (büyük olasılıkla tek `ctypes` kalıbı [?]).

---

## 12. Güvenlik mimarisi

### 12.1 Katmanlar [O]
Gateway tek geçit · fail-closed politika · HUD'dan onay · taint takibi · DPAPI sır saklama · redaksiyon · JSONL denetim · dosya sandbox'ı (gerçek yol çözümleme, kimlik dosyası reddi) · korumalı git/yama/komut · YouTube yayın kapısı · Emergency Stop · özellik bayrakları (modelin değiştiremediği).

### 12.2 Tehditler ve eklemeler
| Tehdit | Mevcut | Eklenecek |
|---|---|---|
| Ekran/web/video içeriğinden prompt injection | Taint → yazmada onay | Taint HUD'da; grant askıya alma |
| Hoparlörden enjekte ses | Sesli onay yok | Taint sıfırlamayı yalnızca yazı/HUD girişine bağlama (doğrula) |
| Maliyet kaçağı | Bütçe | Live dahil; mission/lane bütçesi |
| Tedarik zinciri | | MCP sürüm sabitleme, hash'li `requirements` |
| Kendi kodunu değiştirme | `dev_self_modify` kapalı | Açık kalır; açma ayrı onay |
| Sır sızıntısı | DPAPI, redaksiyon | V1 `.env` riski (kullanıcı kararı), OneDrive'da sır olmaması testi |
| Kaçak ajan döngüsü | ≤8 adım, 1 replan | Mission tavanı, tüm lane'leri kesen kill switch |
| Yetki yükselmesi | | Rol allowlist'i, grant sınırı |

### 12.3 Açık güvenlik maddeleri [D]
- Claude Code kimlik doğrulaması çalışıyor (anahtarla 200, anahtarsız 401). Eski anahtar kopyası bulunmadı. `settings.json.backup-20261110-203127` (maskeli) ve HKCU `ANTHROPIC_AUTH_TOKEN` (13 karakter, yer tutucu) bilerek duruyor.
- V1 `.env` düz metin Gemini anahtarı içerebilir [?]; V1'e dokunulmaz, karar kullanıcıda (bölüm 21).
- MCP sunucuları sürümsüz (bölüm 13).

---

## 13. Token verimliliği ve geliştirme araçları denetimi

### 13.1 Gerçek kullanım telemetrisi [D]
Kaynak: `~/.claude/projects` altındaki 11 oturum kaydı, 784 asistan mesajı (yalnızca sayılar okundu, içerik değil). Tokenlar proxy'nin raporladığı değerlerdir; mevcut oturum tam yansımamış olabilir [?].

| Ölçü | Değer |
|---|---|
| Önbellekten okunan giriş | 130.8 M token |
| Önbellek oluşturma | 4.05 M token |
| Çıktı | 2.01 M token |
| Mesaj başına ortalama bağlam (cache_read ÷ mesaj) | ≈167 K token |

| Araç çağrısı | Sayı | Sonuç boyutu (karakter) |
|---|---|---|
| Bash | 140 | 325,752 |
| Read | 128 | 568,239 |
| Edit / Write | 114 / 87 | 14 K / 14 K |
| Grep (ripgrep) | 73 | 68,843 |
| LSP | 1 | 119 |
| Playwright | 1 | 189 (başarısız) |
| **Serena, Context7, Desktop Commander** | **0** | — |

**Yorum:** Maliyeti en çok belirleyen şey, her turda yeniden okunan bağlamın büyüklüğü (≈167 K). Bir `Read` sonucu bağlama girince sonraki bütün turlarda tekrar okunur. En büyük kaldıraç: tüm dosya okumak yerine hedefli aralık/sembol okuma, kısa oturumlar ve handoff. Kesin tasarruf yüzdesi **ölçülmedi** ve burada uydurulmuyor.

### 13.2 Araç denetimi
Hepsi bu oturumda çalıştırılarak denetlendi, yalnızca yan etkisiz çağrılar yapıldı.

| Araç | Kurulu / sürüm | Çalışıyor mu | Claude Code erişimi | Kullanım (kayıtta) | Ne zaman kullanılmalı | Token etkisi | Risk |
|---|---|---|---|---|---|---|---|
| **RTK** | Evet, 1.2.0 | `rtk gain`: **"No hook installed… No tracking data yet"** | **Hayır.** Hook yok, komutlar RTK'dan geçmiyor | 0 | Büyük çıktı veren komutlar (git, test, ls) | **Ölçülmedi.** `RTK.md` "çıktı sıkıştırılıyor" diyor ama bu doğru değil | Hook (`rtk init -g`) Bash'i yeniden yazar; izin kurallarıyla etkileşimi kurulumdan önce incelenmeli |
| **Serena MCP** | `uvx --from git+…serena`, **sürümsüz** (son etiket v2.1.0) | Evet: `initial_instructions` döndü, oturum kimliği alındı. Sembol araçları yüklenip denenmedi (`activate_project` projede `.serena/` oluşturur) | Evet (ertelenmiş araç) | 0 | Büyük dosyalarda sembol özeti ve referans bulma (`ui.py`, `main.py`) | Potansiyel yüksek, **ölçülmedi**; kılavuz ≈2.5 K token | Proje altına yazma yetkisi; HEAD'den çekiliyor (tedarik zinciri) |
| **Pyright LSP** | CLI 1.1.414; eklenti `pyright-lsp` 1.0.0 etkin | Evet: `documentSymbol` ile `core/policy.py` sembolleri döndü | Evet (`LSP` aracı) | 1 | Tanım/başvuru/hover, sembol listesi; dosyayı baştan okumadan | Düşük çıktı, iyi | Yerel süreç, ağ yok. `pyrightconfig.json` hatalı (Linux yolları, mod `off`) |
| **Ruff** | 0.16.7 | Evet (233 bulgu) | Bash ile | Önceki turlarda | Hedefli lint | Yalnızca `--statistics` ile küçük çıktı | `--fix` toplu kullanılmaz |
| **ripgrep** | 15.2.0 (WinGet); Claude Code'un kendi `Grep` aracı da rg tabanlı | Evet | Evet | 73 çağrı, toplam 69 K karakter | Her keşif işinin ilk adımı | **En verimli araç**: Read'in ~%12'si boyutunda sonuç | Yok |
| **uv / uvx** | 0.13.7 | Evet | Bash ile | — | Serena'yı çalıştırır; sürüm sabitleme | Dolaylı | `git+` kaynaklar sabitlenmeli |
| **Context7 MCP** | `npx @upstash/context7-mcp` (sürümsüz) ve ayrıca `context7` eklentisi 1.0.4 **kurulu ama etkin değil** (mükerrer) | Evet: `resolve-library-id("tkinter")` sonuç döndü | Evet | 0 | Tk 9.0, `google-genai`, `zoneinfo` gibi sürüme duyarlı API'ler | Eğitim verisi varsayımından kaçınır; her sorgu ağ çağrısı | Sorgu metni Upstash'a gider: sır/kod yazılmamalı |
| **Playwright MCP** | `@playwright/mcp@latest` | **Kısmen.** Chrome yok (yalnızca Edge `Program Files (x86)`), `ms-playwright` önbelleği yok. Bu turda tarayıcı **açılmadı** | Evet | 1 (başarısız) | Web otomasyonu, HUD dışı arayüz testleri | Ekran görüntüsü/snapshot'lar pahalı | Tarayıcı kontrolü geniş yetki; `@latest` |
| **Superpowers** | 7.0.2, etkin | Evet; `SessionStart` kancası (`startup\|clear\|compact`) ≈3.2 KB beceri metni enjekte ediyor, 15 beceri | Evet | Bu oturumda tetiklenmedi | Brainstorm/plan/debug gibi süreç becerileri | Küçük ama her `compact`/`clear`'da yeniden enjekte | Düşük |
| **dx** | 0.14.27, etkin | Evet; `handoff` çalıştı (HANDOFF.md) | Evet | — | `handoff`, `half-clone`/`quarter-clone` ile bağlam küçültme | **Doğrudan bağlam tasarrufu** | Düşük |
| **Desktop Commander** | `npx …@latest` | Evet: `get_file_info` çalıştı (önceki denetimdeki zaman aşımı artık yok) | Evet | 0 | Yok: yerleşik Read/Edit/Bash aynı işi yapıyor | **Net olumsuz**: ~25 araç şeması bağlama girer | **En geniş yetki** (terminal + dosya sistemi), sürümsüz → kaldırılmalı |
| **GitHub CLI** | **Kurulu değil** (doğrulandı) | — | — | — | PR/issue sorguları; push yasak olduğundan düşük öncelik | — | — |

Ek: `computer-use` eklentisi (1.0.1) kurulu ama etkin değil.

### 13.3 Önerilen çalışma alışkanlıkları (doğruluk ve test kalitesi düşmeden)
1. Hedefi önce `Grep` (ripgrep) ile bul; büyük dosyada `LSP documentSymbol` veya Serena sembol özeti; sonra yalnızca gerekli satır aralığını oku.
2. `ui.py` (96 KB) ve `main.py` (67 KB) bütün olarak okunmaz.
3. Uzun test çıktısı: önce özet satırları (`Ran N tests`, `FAILED`), hata varsa yalnızca ilgili test bölümü.
4. Aynı dosyayı yeniden okuma; düzenlemeden sonra doğrulama için okuma yerine hedefli test.
5. Görev başında kapsam, dosyalar, bağımlılıklar ve test komutu yazılır; iş küçük doğrulanabilir görevlere bölünür.
6. Her görev sonunda kısa handoff (dx `handoff`); uzun oturumlarda bağlam küçültme.
7. Sürüme duyarlı kütüphane sorularında Context7.
8. **Atlanan test yok.** Hedefli test her görevde, tam paket görev sonunda ve birleştirme öncesi çalışır.

### 13.4 Ölçüm yöntemi (tahmin yerine)
- **Referans:** yukarıdaki oturum kaydı toplamları taban çizgisidir.
- **A/B:** aynı küçük görev (örn. "`policy.py` içinde bir fonksiyonun çağıranlarını bul") iki yolla yapılır: (A) Read + Grep, (B) LSP/Serena. Her turda `usage` toplamı ve araç sonucu karakterleri oturum kaydından okunur.
- **RTK:** hook kurulmadan önce yalnızca `rtk gain` istatistiği ve aynı komutların ham/RTK çıktı boyutu karşılaştırılır; kayıp ayrıntı (hata ayıklamada) ayrıca not edilir.
- **Karar kuralı:** bir araç ancak ölçülmüş kazanç gösterirse varsayılan iş akışına girer; aksi halde kaldırılır veya sabitlenir.
- Ölçümü yapacak sayaç betiği ilk sprintte ayrı bir görevdir (S1-08); bu planlama turunda yazılmadı.

### 13.5 JARVIS çalışma zamanı token bulguları [D/O]
| # | Bulgu | Etki |
|---|---|---|
| TV1 | **Live oturumunun token kullanımı bütçeye yazılmıyor.** `LiveServerMessage.usage_metadata` (`UsageMetadata`) SDK 2.34.0'da var; `main.py`/`runtime.py`/`agent_core.py` hiç okumuyor. Live'daki çıktı alanı `response_token_count`'tur (`candidates_token_count` değil). Kümülatif/artımlı anlamı SDK'da belirtilmiyor [?] | Yüksek. Sprint 1: yalnızca gözlem defteri (S1-06); bütçeye bağlama semantik doğrulanınca S2-03 |
| TV2 | Düşünme token'ları sayılmıyor: planlayıcı yolunda `thoughts_token_count` (`GenerateContentResponseUsageMetadata`) okunmuyor; Live tipinde alan var ama dolu geldiği doğrulanmadı [?] | Orta |
| TV3 | Her bağlantıda sabit bağlam ≈11.4 K token: 71 araç bildirimi 23,849 karakter + sistem istemi 10,233 karakter (3.0 kar/token varsayımı, ±%30; Gemini tokenizer çalıştırılmadı) | Orta |
| TV4 | İstemin %75'i iki bölüm: "ARAÇLAR" 4,088 + "ÖRNEK KONUŞMALAR" 3,611 karakter; araç listesi büyük olasılıkla şema tekrarı | Düşük–orta, canlı doğrulama gerekir |
| TV5 | Hafıza enjeksiyonu sınırsız, tüm WhatsApp kişileri dahil | Orta + gizlilik |
| TV6 | Planlayıcı her planda ~70 araç satırı gönderiyor; `allowed` parametresi var, kullanılmıyor | Orta |
| TV7 | 50 dinamik araç her oturumda bildiriliyor; Live'da araç kümesi bağlantıda sabit | Önce açıklama kısaltma |
| TV8 | Olumlu: kayan pencere sıkıştırma ve oturum sürdürme açık, bütçe ön kontrolü, kademeli model | Korunur |

---

## 14. Teknik borç ve düzeltme görevleri

Önceki T1–T10 korunur; yeni T11–T14 eklendi. Sıralama bağımlılığa göredir.

| ID | Görev | Bağımlılık | Risk | Faz |
|---|---|---|---|---|
| T3 | `pyrightconfig.json` (Windows, `basic`) + `ruff.toml` (E,F,B,S,UP) | — | Düşük | 0 |
| T4 | Başlatıcı `venv314`'e bağlanır; paket kontrolüne `tzdata`; kurulum belgeleri | — | Düşük | 0 |
| T1 | MCP sürüm sabitleme: playwright 0.0.85, context7 4.6.0, serena v2.1.0; Desktop Commander kaldır; Playwright için `--browser msedge`; mükerrer context7 eklentisi karara bağlanır (**repo dışı**) | — | Orta | 0 |
| T12 | RTK: hook kurmadan önce ölçüm (bölüm 13.4); `RTK.md` içindeki yanlış "sıkıştırılıyor" ifadesi düzeltilir (**repo dışı**) | T1 | Düşük | 0 |
| T5 | `gitguard` geçici klasör sızıntısı | — | Düşük | 1 |
| T6 | Creator dikey kırpma: dar kaynak + SAR | — | Düşük | 1 |
| T11 | Live `usage_metadata` gözlem defteri (`live_usage`) ve planlayıcı yolunda düşünme token'ları (TV1, TV2). Bütçeye bağlama: S2-03 | S1-00 PASS, T3 | Orta (`main.py` minimal) | 1 (S2-03: 2) |
| T10a | Tk 9.0 gerçek açılış testi, çift monitör, DPI | T4 | Orta | 2 |
| T10b | Model adı ve Gemini Live doğrulaması (gerçek API çağrısı, **onaylı**) | T4 | Orta | 2 |
| T13 | Hafıza enjeksiyon sınırı (TV5) | T10b | Orta | 3 |
| T14 | İstem ve şema yağ alma, bağlam bütçesi regresyon testi (TV3, TV4) | T10b | Orta | 3 |
| T7 | Ruff 233 bulgu: önce davranış riskli (S606, S608, PLW1510, DTZ) | T3 | Orta | 3 |
| T8 | Pyright 140 hata: önce `ctypes` kalıbı, sonra Optional erişimler | T3 | Orta | 3 |
| T9 | Ölü kod (`actions/health.py`, `actions/tts.py`): karar kullanıcıda, silme yok | — | Düşük | 3 |
| T2 | V1 klasörü ve olası düz metin anahtar: kullanıcı kararı, JARVIS müdahale etmez | — | Yüksek (sır) | Kullanıcıda |

**Kurallar:** Toplu otomatik düzeltme ve gereksiz paket kurulumu yok. Ruff/Pyright düzeltmeleri kural veya dosya bazında küçük commit'lerdir; sayı **artmaz**.

---

## 15. Fazlara ayrılmış yol haritası

Boyutlar bağıl tahmindir (S/M/L); gerçek süre Faz 1 sonuçlarına göre güncellenir.

| Faz | İçerik | Bağımlılık | Boyut | Çıkış kriteri |
|---|---|---|---|---|
| **0 Zemin** | T3, T4, T1, T12, belgeler (`docs/`, `CLAUDE.md`), taban çizgisi | — | S | Temiz kurulum + 235 test + başlatıcıyla açılış |
| **1 Güvenilirlik** | S1-00 güvenli yedek, T5, T6, T11 (gözlem defteri; + sayaç betiği S1-08) | 0 | S–M | Regresyon testleri yeşil; Live kullanımı HUD'da "gözlemleniyor (doğrulanmadı)" |
| **2 Gerçek cihaz tabanı** | T10a, T10b, elle kontrol listesi, `count_tokens` tabanı, **S2-03** (Live kullanım semantiği + bütçeye bağlama) | 0, T11 (+ API onayı) | S–M | Her madde geçti/kaldı kayıtlı; Live kullanımı bütçede, çift sayım yok |
| **3 Çekirdek** | T13, T14, T7, T8, T9; roller, lane'ler, mission/grant altyapısı (UI'sız, L1), LLM sağlayıcı soyutlaması (yalnız Gemini), politika matrisi testleri | 1, 2 | L | L1 davranışı değişmez; matris testleri |
| **4 HUD V2.0** | Onay Merkezi, Güvenlik, Bütçe, Aktif Ajanlar, Feed (iç), Audit, Görevler zaman çizelgesi, Sistem göstergeleri, jetonlar, DPI/erişilebilirlik, HUD hataları | 2, 3 | L | ViewModel testleri + elle HUD listesi |
| **5 Creator V2** | Gerçek render testleri, altyazı, normalizasyon, sahne/ses analizi, medya lane + ilerleme, NVENC, transkript, Adobe/Resolve doğrulaması, YouTube gerçek private deneme | 3 | L | Sentetik medya testleri + elle uçtan uca |
| **6 Developer, Knowledge, Skill** | Diff onayı, `venv314` çalıştırma, test-güdümlü mission; Knowledge Base; Skill keşif/analiz/kurulum; JSON→SQLite hafıza | 3, 4 | L | Örnek mission + skill karantina akışı testleri |
| **7 L2** | Mission grant'leri, HUD onayı, kill switch/bütçe aşımı/iptal testleri | 3, 4 | M–L | Politika matrisi + kapatma testleri |
| **8 L3 ve genişleme** | L3 rutinler, Executive Briefing, Feed (dış kaynak), ek LLM sağlayıcıları, sosyal platformlar | 7 | L | Platform/sağlayıcı başına ayrı kabul ölçütü ve onay |

Paralellik: Faz 2 (kullanıcı elle test) ve Faz 1'in dosya çakışmayan işleri birlikte yürür. Faz 4 ile Faz 5 birbirinden bağımsızdır, ama ikisi de Faz 3'e bağlıdır.

---

## 16. Görev bağımlılık grafiği

```
T3 ──► T7 ──┐
   └─► T8 ──┤
T4 ──► T10a ┼──► T10b ──► T13 ──┐
T1 ──► T12  │                    ├──► Faz 3 çekirdek (roller, lane, grant)
T5 ─────────┤        T14 ◄─ T10b ┘            │
T6 ─────────┤                                  ├──► Faz 4 HUD V2.0 ──┐
T11 ────────┘                                  ├──► Faz 5 Creator V2  ├──► Faz 7 L2 ──► Faz 8
                                               └──► Faz 6 Dev/Knowledge/Skill ┘
```

Aynı dosyaya dokunan görevler **paralel çalışmaz**:
- `main.py`: T11 (S1-06, minimal), S2-03 (dolaylı), T13 (dolaylı), T14 → sırayla.
- Tüm görevler S1-00 PASS'ine bağlıdır; S1-01 yalnızca S1-08'i bloklar, S1-06'yı bloklamaz.
- `engines/creator/media.py`: T6 tek başına.
- `engines/dev/gitguard.py`: T5 tek başına.
- `pyrightconfig.json`, `ruff.toml`: T3 tek başına.
- `BASLAT_JARVIS.bat`, kurulum belgeleri: T4 tek başına.

---

## 17. Test ve kabul kriterleri

### 17.1 Standart komutlar (PowerShell)
```powershell
$env:PYTHONUTF8 = "1"; $env:PYTHONDONTWRITEBYTECODE = "1"
$PY = "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe"
Set-Location "$env:USERPROFILE\OneDrive\Desktop\jarvis"

& $PY -m unittest discover -s tests            # tam paket (235 ve üzeri)
& $PY -m unittest tests.test_creator_engine    # hedefli, ilgili modül
pyright --pythonpath $PY                       # T3'ten sonra; sayı artmaz
ruff check . --exclude backups --no-cache --statistics
git diff --check ; git status --short
```

### 17.2 Katmanlar
| Katman | Araç | Kapı |
|---|---|---|
| Birim/sözleşme | `unittest` | Her commit: hedefli; görev sonu ve birleştirme öncesi: tam paket |
| Politika matrisi | risk × seviye × taint × grant | Faz 3'ten itibaren zorunlu |
| Sentetik medya | ffmpeg/ffprobe (flaş+bip düzeneği) | Creator değişikliklerinde |
| Statik | Pyright `basic`, Ruff | Sayı artmaz; düşen sayı kaydedilir |
| Bağlam bütçesi | araç şeması + istem boyutu üst sınırı testi | T14'ten sonra |
| Tk duman | HUD açılış/kapanış | HUD değişikliklerinde (elle tetiklenir) |
| Gerçek cihaz | elle kontrol listesi | Faz 2 ve her faz sonu |

### 17.3 Her görev için kabul kapısı
1. Önce başarısız test (davranış değiştiren görevlerde), sonra kod.
2. Hedefli test + tam paket yeşil; **test atlanmaz veya zayıflatılmaz**.
3. `git diff --stat` yalnızca görevin dosyalarını gösterir; `git diff --check` temiz.
4. Pyright ve Ruff sayıları ≤ taban çizgisi.
5. Gizli tarama: yeni sır yok.
6. Görev raporu: değişenler, test kanıtı, ölçüm farkı, geri alma yolu, kalan risk.

### 17.4 Elle gerçek cihaz kontrol listesi (Faz 2)
Tk 9.0 açılış ve çift monitör yerleşimi · DPI · Gemini Live bağlantısı ve yeniden bağlanma · mikrofon/hoparlör · çift alkış · Emergency Stop · onay penceresi + Kontrol Merkezi birlikte · `analyze_screen(monitor_N)` · Creator araçları Gemini üzerinden · `PyAutoGUI` zinciri (yalnızca onaylı, gerçek mesaj göndermeden).

---

## 18. Risk tablosu

| Risk | Olasılık / Etki | Önlem | Geri alma |
|---|---|---|---|
| Tk 9.0 HUD sorunları | Orta / Orta | Faz 2'de duman testi; `control_center` bayrağı | Bayrağı kapat; acil durumda Python 3.12 + Tk 8.6 kaçış yolu |
| Model adı geçersiz | Orta / Yüksek | T10b erken; yapılandırma tabanlı + yedek zincir | Yedek model listesi |
| `main.py` değişikliği Live'ı bozar | Orta / Yüksek | T11 (S1-06) yalnızca ekleyici ve minimal; try/except; kuyruk+arka plan iş parçacığı; sahte/gerçek SDK nesnesi/eksik metadata testleri; eksik metadata `unknown`, ses oturumunu durdurmaz | `git revert` dal |
| Grant/otonomi açığı | Düşük / Çok yüksek | L1 varsayılan; matris testleri; `critical` hiç kapsanmaz | `policy_enforce` bayrağı |
| MCP sabitleme servisi bozar | Düşük / Düşük | Eski kayıt not edilir | Önceki kaydı geri ekle |
| Token azaltma davranışı bozar (istem kısaltma) | Orta / Orta | Canlı kontrol sonrası; bağlam bütçesi testi | `prompt.txt` dalı geri |
| Kapsam sürüklenmesi | Yüksek / Orta | Faz sınırı; ek sağlayıcı/sosyal platform ayrı onay | Faz dışı iş reddedilir |
| OneDrive senkron sorunları | Orta / Orta | venv ve yedek proje dışında; sır yok | — |
| Yeni bağımlılık (STT, vb.) | Orta / Orta | Her biri ayrı onay, sürüm sabit | Paketi kaldır |
| Sır sızıntısı (V1 `.env`, oturum kayıtları) | Orta / Yüksek | Yalnızca sayı/yol raporlanır; V1 kararı kullanıcıda | Anahtar iptali (kullanıcı) |
| Regresyon | Orta / Yüksek | Önce test, küçük commit, faz etiketi | Etikete dön |

---

## 19. Git, yedekleme ve rollback planı

### 19.1 Dal modeli
- `main` korunur: doğrudan commit yok, push yok.
- Her görev: `wp/<id>-<kısa-ad>` (örn. `wp/t5-gitguard-cleanup`). Bir dal yalnızca tek görevin dosyalarını içerir.
- Birleştirme: görev kabul kapısını geçince, **kullanıcı onayıyla**, yerel `--no-ff` birleştirme. Birleştirmeden sonra faz etiketi (`v3-phaseN`) kullanıcı onayıyla.
- Commit mesajı: amaç-öncelikli, sonunda `Co-Authored-By` satırı.

### 19.2 Yedek
- **Faz başı:** S1-00'daki sır-güvenli yöntemle (izin listesi + sır taraması + manifest + doğrulanmış ZIP; `.env`, anahtar/token/kimlik dosyaları, `.git`, venv, cache ZIP'e girmez; şüpheliler kullanıcıya raporlanır) `C:/Users/tayla/JARVIS_BACKUPS/jarvis-<faz>-<tarih>.zip`. Yedek doğrulanamazsa faz/sprint başlamaz. Sırlar hiçbir konuma kopyalanmaz.
- **Görev başı:** dal zaten geri alma noktasıdır; yapılandırma/repo dışı değişikliklerde değişen dosyanın kopyası (sır içeriyorsa kopya **alınmaz**, değer yerine anahtar adları not edilir).
- Sırlar içeren dosyalar (`settings.json`, DPAPI) yedeklenmez.

### 19.3 Geri alma
| Durum | Yöntem |
|---|---|
| Görev dalında hata | Dalı bırak veya `git revert`; `main` etkilenmez |
| Birleştirilmiş görev sorunlu | `git revert -m 1 <merge>` (onaylı) |
| Faz sorunlu | Önceki faz etiketine dönüş |
| Bayrakla kapatılabilen özellik | `JARVIS_FEATURE_<AD>=0` |
| Repo dışı yapılandırma | Not edilen önceki değer geri yazılır |

---

## 20. İlk kodlama sprintinin ayrıntılı görev listesi

**Amaç:** Yeni özellik yok; mevcut altyapıyı güvenilir, ölçülebilir ve geri alınabilir hale getirmek.
**Sıra:** `S1-00` (**PASS şart; başarısızsa veya "RAPOR BEKLİYOR" ise hiçbir görev başlamaz**) → [`S1-01`…`S1-05` birbirinden bağımsız, paralel olabilir] → `S1-06` (tek başına, `main.py`; `S1-02`'ye bağlı, `S1-01`'e bağlı değil) → `S1-08` (`S1-01`'e bağlı) → `S1-07` → `S1-09` → sprint incelemesi ve (onaylı) birleştirme.
**Zorunlu kapı (her görev):** hedefli test + tam paket yeşil · `git diff --stat` yalnızca görevin dosyaları · `git diff --check` temiz · Pyright/Ruff sayısı ≤ taban · gizli tarama temiz.

### S1-00 — Taban çizgisi ve güvenli yedek (İLK GÖREV)
- **Açıklama:** Kod değiştirmeden (1) başlangıç durumunu kaydet, (2) **sır içermeyen**, doğrulanmış bir yedek ZIP oluştur. Yedek başarısız olursa **sprint başlamaz**.
- **Dosyalar:** Repoda yok. Repo dışı: `JARVIS_BACKUPS/jarvis-sprint1-<tarih>.zip` ve `…manifest.txt`. Geçici dosyalar `%TEMP%` altında tutulur, görev sonunda silinir. Yedekleme komutları/betiği repoya girmez.
- **Bağımlılık:** yok (diğer tüm görevler bu görevin **PASS** sonucuna bağlıdır) · **Risk:** düşük (salt-okunur; yalnızca yedek klasörüne yazar).
- **Ön koşullar:** kullanıcının "başla" onayı · `JARVIS_BACKUPS` OneDrive dışında [D] · yeterli disk (≈405 GB boş [D]; proje ≈4.3 MB [D]) · hedef ZIP adı mevcut değil (üzerine yazma yok).

**Yedek yöntemi (izin listesi önce, sır filtresi sonra):**
1. **Aday liste:** `git ls-files` + `git ls-files --others --exclude-standard` (izlenen + izlenmeyen ama `.gitignore` dışı). `.gitignore` venv, cache, `reports/`, çalışma verisi ve `*.bak*` dosyalarını zaten dışarıda bırakır.
2. **Zorunlu hariç tutma (yol):** `.git/`, `.vs/`, `__pycache__/`, `venv*/`, `.venv*/`, `node_modules/`, `*.pyc`, `*.log`, `*.tmp`, `reports/`.
3. **Sır adı kalıpları (dosya adına göre hariç):** `.env`, `.env.*` (`.env.example` hariç), `*secret*`, `*credential*`, `*token*`, `api_keys.json` (`*.example.json` hariç), `*.pem`, `*.key`, `*.pfx`, `*.p12`, `*.kdbx`, `id_rsa*`, `id_ed25519*`, `secrets.json`, `*.db`, `*.sqlite*`, `memory/memory.json`, `memory/phone_book.json`.
4. **İçerik taraması (içerik asla yazdırılmaz):** yalnızca metin dosyaları ≤2 MB; çıktı yalnızca **yol + desen sınıfı + eşleşme sayısı**. Sınıflar: Google API anahtarı biçimi, `sk-…`, `ghp_…`/`github_pat_…`, `xox…`, özel anahtar başlığı, `Bearer …`, genel `api_key|secret|token|password` + uzun değer ataması (`BURAYA`, `YOUR`, `example`, `<…>`, `***` yer tutucuları ayıklanır). İkili dosyalar (png, jpg vb.) yalnızca ad kuralıyla denetlenir.
5. **Şüpheli dosya:** ad veya içerik eşleşirse **otomatik dahil edilmez**, ZIP'e girmez ve raporlanır. Şüpheli varsa görev **"RAPOR BEKLİYOR"** durumunda durur; kullanıcı raporu görüp "devam" demeden sprint başlamaz. Sırlar başka bir konuma kopyalanmaz.
6. **Manifest ZIP'ten önce yazılır:** dahil edilenler (yol, boyut, SHA-256) ve hariç/şüpheli olanlar (yol + neden kodu: `GIT_IGNORE | DENY_PATH | DENY_NAME | SECRET_SCAN`; **hash yok**).
7. **ZIP oluşturma:** `C:\Windows\System32\tar.exe -a -cf <zip> -T <liste>` (bsdtar 3.8.9 [D]; Git Bash'teki GNU tar zip yazamaz). Yedek olarak Python `zipfile` (stdlib, UTF-8 adlar). `Compress-Archive` Türkçe karakterli adlar (`örnek hud`) nedeniyle tercih edilmez (bilinen ad-kodlama sorunu, doğrulanmadı [?]).
8. **Doğrulama:** (a) `tar -tf` giriş listesi = manifest dahil listesi (fazla/eksik yok); (b) hiçbir giriş sır adı kalıbına uymuyor; (c) ZIP geçici klasöre açılır, **aynı içerik taraması yeniden** çalışır (0 eşleşme) ve her dosyanın SHA-256'sı kaynakla aynıdır; (d) geçici klasör silinir; (e) boyut/giriş sayısı makul eşik içinde (ör. ≤20 MB).
9. **Başarısızlık:** herhangi bir doğrulama adımı düşerse kısmi ZIP silinir, durum **FAIL**, sprint başlamaz.

**İlk güvenli komutlar (salt-okunur):**
```powershell
Set-Location "$env:USERPROFILE\OneDrive\Desktop\jarvis"
git status --short ; git branch --show-current ; git log --oneline -3
git ls-files ; git ls-files --others --exclude-standard
$env:PYTHONUTF8 = "1"; $env:PYTHONDONTWRITEBYTECODE = "1"
& "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe" -m unittest discover -s tests
ruff check . --exclude backups --no-cache --statistics
```

**Kabul kriterleri (hepsi test edilebilir):**
- **K1** 235/235 test geçti; Pyright (140) ve Ruff (233) taban sayıları kaydedildi; `git status --short` yalnızca bilinen izlenmeyen dosyaları gösteriyor (3 rapor + `örnek hud/`).
- **K2** ZIP ve manifest `JARVIS_BACKUPS` altında; ZIP tam okunduğunda hata yok (açılabilir).
- **K3** ZIP giriş listesi, manifest "dahil" listesiyle birebir aynı.
- **K4** ZIP'te sır adı kalıbıyla eşleşen giriş sayısı **0**; ZIP'ten açılan kopyada içerik taraması eşleşmesi **0**.
- **K5** `.git`, `.vs`, venv, cache, `*.pyc`, `reports/` ZIP'te yok.
- **K6** Her dahil dosya için kaynak SHA-256 == ZIP içindeki SHA-256.
- **K7** Şüpheli dosya sayısı raporlandı. Sayı >0 ise durum "RAPOR BEKLİYOR" ve kullanıcı onayı olmadan S1-01 başlamaz.
- **K8** Terminal ve raporlarda hiçbir sır **değeri** yok (yalnızca yol/sınıf/sayı); geçici klasörler silindi.
- **K9** Herhangi bir adım başarısızsa kısmi ZIP kalmadı ve sprint başlamadı.
- **Geri alma:** ZIP ve manifest silinir (repoya hiçbir şey yazılmadı).

### S1-01 — Belgeler ve çalışma sözleşmesi (yalnızca güvenli kopyalama)
- **Açıklama:** Referans ve rapor dosyalarının **kopyalarını** `docs/` altına koy. **Orijinaller kendi konumunda kalır; taşınmaz, yeniden adlandırılmaz, silinmez.** Kısa `CLAUDE.md` (≤60 satır: değişmezler, kapı komutları, okuma alışkanlıkları, sır kuralı) ekle.
- **Kaynaklar (orijinal konum, değişmez):**
  - `jarvis/DEVELOPMENT_TOOLS_AUDIT.md`, `jarvis/HANDOFF.md`, `jarvis/SECURITY_REMEDIATION_PLAN.md`
  - `jarvis/örnek hud/` (klasör ve içindeki **tüm** görseller/referans dosyaları)
  - `Desktop/Analiz.txt`, `Desktop/JARVIS_V3_FINAL_MASTER_PLAN.md`
- **Hedefler (yeni kopyalar):** `docs/reports/` (3 rapor + `Analiz.txt`) · `docs/reference/hud/` (`örnek hud` kopyaları, **orijinal dosya adlarıyla**) · `docs/plan/JARVIS_V3_FINAL_MASTER_PLAN.md`.
- **Güvenli kopyalama kuralları:**
  1. Başlamadan her orijinalin SHA-256'sı ve boyutu kaydedilir; ayrıca kaynaklara S1-00'daki **içerik taraması** uygulanır. Şüpheli dosya kopyalanmaz, raporlanır.
  2. Kopya önce geçici adla yazılır, SHA-256'sı orijinalle eşleşince son adına yeniden adlandırılır.
  3. Var olan hedef dosyanın üzerine yazılmaz; çakışmada görev durur.
  4. Hata olursa yalnızca bu görevin oluşturduğu kısmi kopyalar silinir; **orijinallere hiç dokunulmaz.**
  5. Bitişte orijinallerin hash/boyut/dosya listesi başlangıçtakiyle karşılaştırılır.
- **Dosyalar:** `docs/**` (yeni kopyalar), `CLAUDE.md` (yeni). Kaynak kod yok; orijinal dosyalar değişmez.
- **Dal:** `wp/s1-01-docs` · **Bağımlılık:** **S1-00 = PASS** (yedek doğrulanmış; şüpheli raporu varsa kullanıcı onayı alınmış) · **Risk:** düşük.
- **Not:** `örnek hud/` PNG'si (~920 KB) kopya olarak git'e girer. Orijinaller izlenmeyen kalır; bunların ileride taşınması/silinmesi ayrı ve kullanıcı onaylı bir karardır, bu planın kapsamı dışındadır.
- **Test:** hash karşılaştırma + tam paket (etkilenmemeli) + `git status`.
- **Kabul kriterleri:**
  - **A1** Orijinaller yerinde: 4 repo yolu + 2 Desktop dosyası mevcut; hash'leri başlangıçla aynı; `örnek hud/` içindeki dosya sayısı ve adları değişmedi.
  - **A2** Her kopyanın SHA-256'sı orijinaliyle aynı.
  - **A3** Hiçbir dosya taşınmadı/silinmedi (`git status`'ta silinen veya yeniden adlandırılan yok).
  - **A4** `git status --short`: yalnızca yeni `docs/**` ve `CLAUDE.md` **ile hâlâ izlenmeyen orijinaller** (3 rapor + `örnek hud/`). Temiz çalışma ağacı **beklenmez**; orijinallerin izlenmemesi bilinçlidir.
  - **A5** Hata senaryosu testi (hedef klasör yazılamaz/dolu yapay koşulu): orijinaller değişmez, kısmi kopya kalmaz.
  - **A6** `CLAUDE.md` ≤60 satır ve içerik taramasında 0 eşleşme; tüm kopyalar da taramadan geçti.
- **Geri alma:** dalı bırak / `git revert`; `docs/` kopyaları silinse bile orijinaller sağlamdır.

### S1-02 — T3: Pyright ve Ruff yapılandırması
- **Açıklama:** `pyrightconfig.json`: `pythonVersion 3.14`, `pythonPlatform Windows`, `typeCheckingMode basic`, `exclude`; `venvPath/venv/extraPaths` ve makineye özgü yol **yok**. `ruff.toml`: açık kural seti (E,F,B,S,UP), `backups` hariç.
- **Dosyalar:** `pyrightconfig.json`, `ruff.toml` · **Dal:** `wp/s1-02-lint-config` · **Bağımlılık:** S1-00 · **Risk:** düşük.
- **Test:** `pyright --pythonpath <venv314 python>` ve `ruff check . --exclude backups --no-cache --statistics`.
- **Kabul:** her iki araç hatasız çalışır; yeni taban sayıları (kural seti değiştiği için eskisinden farklı olabilir) `docs/` içinde kayda geçer; kaynak kodda değişiklik yok.
- **Geri alma:** dosyaları önceki sürüme döndür.

### S1-03 — T4: Başlatıcı ve kurulum belgeleri
- **Açıklama:** `BASLAT_JARVIS.bat` ortam yolunu `%LOCALAPPDATA%\JARVIS\venv314` yapar, otomatik oluşturma bu konuma yönlenir (proje içine `venv` oluşturmaz), paket kontrolüne `tzdata` eklenir, uygulamayı başlatmadan çıkan bir "yalnızca kontrol" kipi (`JARVIS_LAUNCH_CHECK=1`) eklenir. `KURULUM_TR.md` ve `README_BASLAT_TR.md` güncellenir.
- **Dosyalar:** `BASLAT_JARVIS.bat`, `BASLAT_GUNCEL_KAYNAK.bat` (değişmez), `KURULUM_TR.md`, `README_BASLAT_TR.md` · **Dal:** `wp/s1-03-launcher` · **Bağımlılık:** S1-00 · **Risk:** orta (başlatıcı).
- **Ön koşul:** `venv314` mevcut.
- **Test:** `$env:JARVIS_LAUNCH_CHECK="1"; cmd /c BASLAT_JARVIS.bat` → uygulama açılmadan "kontrol tamam", çıkış kodu 0; proje klasöründe `venv` oluşmadığı doğrulanır. (Gerçek açılış Faz 2'de elle.)
- **Kabul:** yukarıdaki kontrol; `.bat` UTF-8/`chcp 65001` davranışı korunur.
- **Geri alma:** dosyaları önceki sürüme döndür.

### S1-04 — T5: `gitguard` geçici klasör sızıntısı
- **Açıklama:** Modül yüklenirken oluşan `jarvis-nohooks-*` klasörü tek sefer oluşturulur ve süreç çıkışında temizlenir.
- **Dosyalar:** `engines/dev/gitguard.py`, `tests/test_dev_engine.py` · **Dal:** `wp/s1-04-gitguard-tmp` · **Bağımlılık:** S1-00 · **Risk:** düşük.
- **Test:** önce başarısız test (yeniden içe aktarma ve çıkış sonrası yeni klasör kalmıyor); `unittest tests.test_dev_engine` + tam paket; tam paketi iki kez çalıştırıp `%TEMP%` içindeki `jarvis-nohooks-*` sayısının **artmadığını** doğrula (mevcut 11 klasörü silme, kullanıcı kararı).
- **Kabul:** git korumaları (hook kapalı, korumalı dal) testleri aynen geçer.
- **Geri alma:** `git revert`.

### S1-05 — T6: Creator dikey kırpma
- **Açıklama:** `vertical_cmd`: kaynak 9:16'dan dar olsa bile geçerli kırpma, çıktı 1080×1920 ve `setsar=1`.
- **Dosyalar:** `engines/creator/media.py`, `tests/test_creator_engine.py` · **Dal:** `wp/s1-05-vertical-crop` · **Bağımlılık:** S1-00 · **Risk:** düşük.
- **Test:** önce başarısız test; komut kurucu birim testi + gerçek ffmpeg testi (geçici klasör, sentetik 1280×720, 720×1280, 720×1600; ffmpeg bulunamazsa test atlanır ve bu açıkça raporlanır). `unittest tests.test_creator_engine` + tam paket.
- **Kabul:** üç kaynak da 1080×1920, SAR 1:1; ses/video senkronu <120 ms; mevcut kesme testleri değişmez.
- **Geri alma:** `git revert`.

### S1-06 — T11: Live token muhasebesi (TV1, TV2) — SDK doğrulamasına göre yeniden tanımlandı
**SDK doğrulaması [D]** (`google-genai` **2.34.0**, kurulu SDK ve mevcut kod üzerinden; gerçek API çağrısı ve anahtar okuması yok):

| İstenen bilgi | Live alanı (`LiveServerMessage.usage_metadata`, tip `UsageMetadata`) | Durum |
|---|---|---|
| prompt/input token | `prompt_token_count` | **Var** (`int \| None`) |
| output token | `response_token_count` (Live'da bu ad; `candidates_token_count` Live tipinde **yok**, yalnızca `generate_content` yanıt tipinde var) | **Var** |
| total token | `total_token_count` (SDK açıklaması: prompt + candidates + tool_use + thoughts toplamı) | **Var** |
| düşünme token | `thoughts_token_count` | **Tipte var.** Live native-audio modelinin gerçekten doldurup doldurmadığı bilinmiyor [?] |
| araç sonucu token | `tool_use_prompt_token_count` | Var |
| önbellek token | `cached_content_token_count` | Var |
| modalite kırılımı | `prompt_tokens_details`, `response_tokens_details`, `tool_use_prompt_tokens_details`, `cache_tokens_details` (`ModalityTokenCount(modality, token_count)`; ses/metin ayrımı) | Var |

- Tüm sayısal alanlar `int | None`. **Eksik değer `None`'dır, 0 değildir** [D: boş `UsageMetadata`'da tüm alanlar `None`; geçersiz tür `ValidationError` verir].
- **Hangi nesne/olay:** `session.receive()`'in ürettiği her `LiveServerMessage`, `usage_metadata` alanını `server_content`, `tool_call`, `go_away`, `session_resumption_update` ile **aynı** bağımsız-opsiyonel alan kümesinde taşır [O/D]. Mesajın tur sonunda mı, periyodik mi geldiği ve değerin **kümülatif mi artımlı mı** olduğu SDK'da belirtilmiyor [?]: çevrimdışı doğrulanamaz.
- **Mevcut kod [O]:** `_receive_audio` (`main.py:1282–1291`) alanları `getattr(response, …)` ile okur; `usage_metadata` hiç okunmaz. Mevcut test fabrikası (`tests/test_live_support.py:46`) `usage_metadata` içermez, bu yüzden `getattr(…, None)` kalıbı geriye dönük uyumludur.
- **Planlayıcı yolu (`generate_content`) [D]:** `GenerateContentResponseUsageMetadata`: `prompt_token_count`, `candidates_token_count`, `thoughts_token_count`, `tool_use_prompt_token_count`, `total_token_count`. Mevcut `_default_backend` yalnızca ilk ikisini okur. Mevcut `record(...)` sayı yoksa **tahmin** yazar (`t_in or estimate-500`); bu davranış korunur ve bilinen sınır olarak belgelenir.

**Tasarım kararları (belirsizliğe göre):**
- **D1 Ayrıştırma:** her alan `int` (bool hariç, ≥0) ya da **unknown**; hiçbir zaman 0'a çevrilmez; bileşenlerden biri unknown iken toplam türetilmez; tüm alanları unknown olan snapshot kaydedilmez.
- **D2 Kayıt yeri:** yeni `live_usage` tablosu (`jarvis.db`, `CREATE TABLE IF NOT EXISTS`, bilinmeyenler `NULL`); mevcut `usage` tablosu ve şeması **değişmez** (şema göçü yok).
- **D3 Anlam belirsizliği:** kümülatif/artımlı bilinmediği için S1-06'da Live kaydı **bütçe limitlerine eklenmez.** Yalnızca gözlem defteri + HUD'da "Live kullanım: gözlemleniyor (doğrulanmadı)". Bütçeye bağlama **S2-03**'te, gerçek oturum gözleminden sonra yapılır.
- **D4 Tekrar:** her `live.connect` için `connection_id` (uuid) + snapshot parmak izi; aynı bağlantıda art arda özdeş snapshot atlanır; başka bağlantıdan taban veya artış **devralınmaz** (çift sayım yapısal olarak engellenir).
- **D5 Eksik/kesilme:** metadata yoksa kayıt ve hata yok; bağlantı kopması, iptal veya `go_away` durumunda son gözlenen snapshot olduğu gibi kalır, **tahmin/ekstrapolasyon yok**; yeni bağlantı yeni `connection_id` alır.
- **D6 Sesi asla durdurmaz:** tüm muhasebe `try/except` içinde; yazma, ses döngüsünü bloklamamak için sınırlı kuyruk + arka plan iş parçacığı (taşmada en eski kayıt atılır ve sayılır); hata bildirimi bağlantı başına en çok bir kez `write_debug`.
- **D7 Bayrak:** `JARVIS_FEATURE_LIVE_USAGE` (varsayılan açık = yalnızca gözlem); `=0` tamamen kapatır.
- **D8 Planlayıcı yolu:** `thoughts_token_count` biliniyorsa çıktı sayısına eklenir; bilinmiyorsa eklenmez (0 varsayımı yok, belge notuyla).

- **Dosyalar:** `main.py` (**yalnızca** bağlantı başında `connection_id` üretimi ve `_receive_audio` başında tek çağrı), `core/live_usage.py` (**yeni**: ayrıştırma + defter + tekrar engelleme + kuyruk), `core/models.py` (planlayıcı yolunda thoughts), `core/features.py` (`live_usage` bayrağı), `hud/viewmodel.py` (Live gözlem alanı; `None` → "bilinmiyor"). Testler: **yeni** `tests/test_live_usage.py`; güncellenen `tests/test_live_support.py` (fabrikaya `usage_metadata=None`), `tests/test_models_memory_skills.py`, `tests/test_hud.py`.
- **Dal:** `wp/s1-06-live-usage` · **Bağımlılık:** S1-00 = PASS ve S1-02 (Pyright/Ruff tabanı). S1-01'e **bağlı değil**. **Bloklar:** S2-03. · **Risk:** orta (`main.py`'a minimal ekleme; defter izole).
- **Ön koşul:** `main.py`'a dokunan başka görev yok (paralel çalıştırılmaz).

**Test planı (ayrı gruplar; önce başarısız test):**
- **G1 Gerçek SDK nesnesi:** `types.LiveServerMessage(usage_metadata=types.UsageMetadata(…))` [D: API çağrısız kurulabiliyor]; tam / kısmi / boş; `response_tokens_details` ile modalite ayrımı.
- **G2 Sahte nesne:** `SimpleNamespace` ile alan eksik / `None` / `str` / negatif / `bool` / `float`; `usage_metadata` özniteliğinin hiç olmaması → unknown, hata yok.
- **G3 Eksik metadata:** `None`, boş `UsageMetadata`, yalnızca `total` → boş = kayıt yok; kısmi = bilinenler dolu, kalanlar `NULL`, **hiçbir 0 yok**.
- **G4 Tekrar:** aynı snapshot art arda → tek satır; farklı snapshot → iki satır; aynı değer farklı `connection_id` → iki bağımsız satır.
- **G5 Bağlantı:** kopma/iptal sırasında kayıt tutarlı; `go_away` sonrası yeni `connection_id`; yarım kalan snapshot ekstrapole edilmez.
- **G6 Dayanıklılık:** DB yazma hatası, kuyruk taşması, bozuk metadata → `_receive_audio` döngüsü sürer, `audio_in_queue` normal akar, bağlantı başına en çok 1 hata günlüğü.
- **G7 Geriye dönük:** mevcut `tests/test_live_support.py` (fabrika dışında) ve mevcut bütçe/yönlendirme testleri değişmeden geçer; `usage` tablosu aynı.
- **G8 Planlayıcı yolu:** gerçek `GenerateContentResponseUsageMetadata` ile thoughts bilinen/bilinmeyen.
- **G9 HUD:** `None` → "bilinmiyor", sayı → sayı; bütçe şeridi Live gözlemini limit hesabına **katmaz**.
- **Komut:** `unittest tests.test_live_usage tests.test_live_support tests.test_models_memory_skills tests.test_hud` + tam paket.

**Kabul kriterleri:**
- **B1** Prompt, response/output, total ve thoughts için "var / yok / bilinmiyor" davranışı G1–G3 ile kanıtlı; kayıtta hiçbir bilinmeyen değer 0 olarak yazılmıyor (`NULL`).
- **B2** Özdeş tekrar iki kez yazılmıyor (G4).
- **B3** Hiçbir metadata hatası `_receive_audio`'u durdurmuyor veya sesi bozmuyor (G6).
- **B4** Live gözlemi bütçe limitlerine **eklenmiyor** (D3); mevcut bütçe/yönlendirme testleri değişmeden geçiyor.
- **B5** Tam paket 235 + yeni testler yeşil; Pyright/Ruff ≤ taban; `git diff --stat` yalnızca yukarıdaki dosyalar.
- **B6** Gerçek Live semantiği (kümülatif/artımlı, thoughts doluluğu) bu görevde **iddia edilmez**; S2-03'te doğrulanır.
- **Geri alma:** `git revert`; ek güvence `JARVIS_FEATURE_LIVE_USAGE=0`; `live_usage` tablosu yok sayılabilir (silmek gerekmez).

### S1-08 — Token sayacı (ölçüm aracı)
- **Açıklama:** `~/.claude/projects/**/*.jsonl` içinden yalnızca sayıları (mesaj sayısı, `usage` toplamları, araç çağrısı sayıları, araç sonucu karakterleri) çıkaran salt-okunur betik. İçerik ve sır **asla** yazdırmaz.
- **Dosyalar:** `scripts/measure_tokens.py` (yeni), `tests/test_measure_tokens.py` (sentetik kayıtla) · **Dal:** `wp/s1-08-token-ledger` · **Bağımlılık:** S1-01 · **Risk:** düşük.
- **Test:** sentetik JSONL ile birim test; gerçek kayıtta çıktı bölüm 13.1 toplamlarıyla ±uyumlu (oturum eklenmişse artar).
- **Kabul:** çıktıda metin içeriği yok (testle doğrulanır); salt-okunur.
- **Geri alma:** `git revert`.

### S1-07 — T1: MCP sürüm sabitleme (repo dışı, onaylı)
- **Açıklama:** playwright 0.0.85, context7 4.6.0, serena v2.1.0 sabitlenir; Desktop Commander kaldırılır; Playwright `--browser msedge` ile Edge'i kullanır; mükerrer `context7` eklentisi için karar alınır.
- **Dosyalar:** `~/.claude.json` (yalnızca MCP girdileri). Repo yok · **Bağımlılık:** yok · **Risk:** orta.
- **Ön koşul:** görev başı tek satırlık "uygula" onayı; değişiklik notları (`npm view <paket> time`, depo etiketi) incelenmiş; **eski kayıtlar** (komut ve argümanlar, `env` değerleri olmadan) not edilmiş.
- **Test:** `claude mcp list` sabit sürümleri ve bağlantıyı gösterir; Context7 `resolve-library-id` ve LSP `documentSymbol` çağrıları çalışır; Playwright bir `data:` sayfasıyla (onaylı) denenir.
- **Kabul:** sunucular bağlanır; `@latest` ve sürümsüz `git+` kalmaz; Desktop Commander yok.
- **Geri alma:** not edilen eski girdileri `claude mcp add` ile geri ekle.

### S1-09 — T12: RTK ölçümü ve karar
- **Açıklama:** Aynı komut kümesi (git, test özeti, ls) ham ve `rtk` ile çalıştırılıp çıktı boyutları kıyaslanır; `rtk gain` istatistiği kaydedilir; hata ayıklamada ayrıntı kaybı not edilir. Karar: hook kurulur / kurulmaz. `~/.claude/RTK.md` içindeki yanlış "çıktı sıkıştırılıyor" ifadesi gerçeğe göre düzeltilir veya CLAUDE.md'den çıkarılır.
- **Dosyalar:** repo dışı (`~/.claude/RTK.md`, olası hook ayarı) · **Bağımlılık:** S1-08 · **Risk:** düşük–orta (hook Bash'i yeniden yazar).
- **Ön koşul:** "uygula" onayı; hook yalnızca ölçüm olumluysa ve izin kuralı etkileşimi incelendikten sonra.
- **Test:** `rtk gain`, A/B boyut tablosu.
- **Kabul:** ölçülmüş karar belgesi. Kazanç yoksa hook **kurulmaz**.
- **Geri alma:** eklenen hook/ayar önceki haline döndürülür.

### S2-03 — Live kullanım semantiğinin doğrulanması ve bütçeye bağlanması (Faz 2'ye devredildi)
- **Açıklama:** S1-06'nın gözlem defteri gerçek bir Live oturumuyla incelenir: değer kümülatif mi artımlı mı, `thoughts_token_count` Live'da dolu mu, hangi olayda geliyor. Sonuca göre `BudgetManager`'a idempotent bir Live kaydı eklenir (kümülatifse bağlantı başına en yüksek değer (high-water mark), artımlıysa parmak izi); bayrak `JARVIS_FEATURE_LIVE_USAGE_BUDGET`.
- **Dosyalar:** `core/models.py`, `core/live_usage.py`, `core/features.py`, `hud/viewmodel.py`, ilgili testler.
- **Bağımlılık:** S1-06, T10b (gerçek API çağrısı için **ayrı kullanıcı onayı**) · **Risk:** orta.
- **Kabul:** gözlem sonucu belgelenmiş; bütçe aynı kullanımı iki kez saymıyor (yeniden bağlanma dahil); Live gözlemi bilinmiyorsa bütçeye **eklenmez**; mevcut testler değişmez.
- **Geri alma:** bayrak kapatılır / `git revert`.

### Sprint 1 sonu
Sprint incelemesi: tam paket, Pyright/Ruff sayıları, token sayaç çıktısı, değişen dosyalar listesi. `main`'e birleştirme ve etiket **kullanıcı onayıyla**. Ardından Faz 2 (gerçek cihaz turu).

---

## 21. Kullanıcıdan karar bekleyen gerçek konular

**Kodlamayı engelleyen çözülmemiş karar: yok.** Sprint 1 yalnızca "başla" onayıyla başlayabilir.

### 21.1 Sprint 1 içinde, ilgili görev öncesi onay gereken adımlar (karar değil, izin)
| Konu | Hangi görev | Not |
|---|---|---|
| Repo dışı yapılandırma değişikliği (MCP, RTK hook) | S1-07, S1-09 | Görev başı "uygula" |
| Bu planın ve izlenmeyen belgelerin `docs/` altına **kopyalanması** (orijinaller yerinde kalır) | S1-01 | Kopyalama; taşıma ve silme yok |
| `main`'e yerel birleştirme ve faz etiketi | Sprint sonu | Push hiç yapılmaz |

### 21.2 Sonraki fazlardan önce gerekecek (varsayılanlarla ilerlenir, itiraz edilene kadar)
| Karar | Gerektiği an | Varsayılan |
|---|---|---|
| Gerçek Gemini API çağrısı (model doğrulama, `count_tokens`, Live bağlantısı) | Faz 2 | Bu çağrılar için ayrı onay istenir |
| Transkript yöntemi | Faz 5 | Gemini üzerinden, yeni bağımlılık yok |
| L2 kapsamı | Faz 7 | Yalnızca `write`; `high/critical` ve dış etkili hep onaylı |
| Dev izolasyonu | Faz 6 | Mevcut dürüst sınır; OS izolasyonu yalnızca araştırılır |
| Ek LLM sağlayıcı sırası ve sosyal platform sırası | Faz 8 | Bölüm 10.3 ve 6.4'teki sıra |

### 21.3 Yalnızca kullanıcının yapabileceği işler (JARVIS müdahale etmez)
- V1 klasöründeki olası düz metin Gemini anahtarının iptali ve V1'in arşivlenmesi.
- `settings.json.backup-20261110-203127` ve HKCU `ANTHROPIC_AUTH_TOKEN` yer tutucusunun ne zaman temizleneceği.
- `actions/health.py` ve `actions/tts.py` için (T9) tutma/silme kararı; silme yalnızca açık onayla.
- `%TEMP%` içindeki mevcut `jarvis-nohooks-*` klasörlerinin silinmesi.

### 21.4 Plan yeterliliği
Plan kodlamaya başlamak için **yeterli**: taban çizgileri ölçüldü (235 test, Pyright 140, Ruff 233, sabit bağlam ≈11.4 K token), geri alma noktaları ve bayraklar var, ilk sprint görevleri dosya çakışması olmadan ayrıştırıldı. Sınır: gerçek cihaz tabanı yok. Bu yüzden Live, HUD veya sistem istemini etkileyen davranış değişiklikleri (T13, T14, HUD V2) Faz 2 doğrulamasına bağlandı. S1-06 yalnızca ekleyicidir ve bu nedenle Faz 2'den önce yapılabilir.

---
*Bu belge tek nihai plandır; alternatif plan dosyası oluşturulmamıştır.*

