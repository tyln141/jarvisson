# HUD V2.1 — Aşama 0: denetim, bileşen haritası, çelişkiler (2026-11-14)

Kaynak: `Desktop\JARVIS.pdf` (HUD V2.1 brief, 13 sayfa) + `örnek hud/` PNG + mevcut `hud/`.
Önceki analiz: `hud-gap-and-plan.md` (PNG odaklı). Bu belge brief'e göre günceldir.
Değişmezler: Tk 9.0, tek pencere, Voice Core arka planda, ToolGateway/policy/approval/audit
atlanmaz, **sahte veri yok**, gerçek makine doğrulanmadan PASS yok.

## 1. Bileşen haritası (brief → mevcut)

Durum: ✅ var · 🟡 kısmen · ❌ yok. "Veri" = ViewModel/servis katmanında gerçek kaynak.

### Ortak chrome (brief §2)
| Bileşen | Durum | Veri | Not |
|---|---|---|---|
| A Sol navigation (11 menü, sürüm, bağlantı, profil) | ❌ | Menü modeli yeni; sürüm/bağlantı var | Aşama A |
| B Üst status bar (JARVIS/Gemini/model/mic/hoparlör/proje/saat/bildirim/ayar) | 🟡 düz metin şerit | `status()` | Aşama A; mic/hoparlör "Not verified" |
| C Sayfa içeriği (pencere yeniden oluşturulmadan) | ❌ tek sabit sayfa | — | Aşama A (sayfa kabı) |
| D Sağ bilgi paneli (aç/kapat) | 🟡 sağ sütun (görev/araç/log + onay) | var | Aşama B: global panele taşı |
| E Alt kontrol çubuğu (voice, mute, pause, emergency stop, aktif görev) | ✅ (komut kutusu + düğmeler) | var | Aktif görev sayısı + yanlış tıklama koruması eksik |

### Sayfalar (brief §3–12)
| Sayfa | Durum | Gerçek veri kaynağı | Eksik |
|---|---|---|---|
| Command Center | 🟡 orb + çalışma alanı + sütunlar | `status`, `resources`, görev/olay | AI Core Overview, Mission Timeline, Quick Actions, Recent Activity kartları |
| AI Core | ❌ | `budget`, `live_usage`, `has_gemini_api_key`, `features` | Model/API/Usage sayfası; yalnızca Gemini gerçek |
| Agents | ❌ | **Ajan kavramı yok**; yalnızca job lane'leri | "Not configured" + gerçek lane/görevler |
| Tasks (Queue/Running/History) | 🟡 sağ sekmede | `active/queued/previous_tasks`, `task_detail`, pause/resume/cancel | Ayrı sayfa, öncelik değiştirme, tekrarla |
| Tools (99) | 🟡 yalnızca ad listesi | `registry` (risk, taint), `discover()` | Kategori, durum, risk, test kanıtı |
| Workspace | 🟡 sol panel | `projects`, `connect/disconnect`, attachments | Dosya gezgini, okuma geçmişi, risk nedeni gösterimi |
| Knowledge Base | ❌ | `core/knowledge.py` (`status`, `search`) | Sayfa, yeniden indeksleme |
| Memory | 🟡 sol panel | `memory_items/pending/approve/delete` | Arama/kapsam gösterimi sayfası |
| Routines | 🟡 sol panel | `routines()`, `features.routines` | "Scheduler unavailable" gösterimi, geçmiş |
| Activity Logs | 🟡 log sekmesi | `logs()`, audit JSONL | Filtre (tarih/tür/araç/risk), approval `outcome` görünümü |
| Settings (9 alt bölüm) | ❌ | `app_config`, `features`, `secure_storage`, `engines.local.profile`, monitörler | Tamamı |

### Settings (brief §13) — gerçek karşılık ve kısıt
| Alt bölüm | Kullanılabilir gerçek altyapı | Kısıt / onay gerektiren |
|---|---|---|
| General | `app_config` | **Windows başlangıcı = repo dışı ayar → ayrı onay**, yapılmayacak |
| Appearance | tema jetonları (yeni) | Light tema Aşama E |
| AI & API | `secure_storage` (DPAPI), `has_gemini_api_key`, bütçe | **Bağlantı testi gerçek API çağrısı → ayrı onay**; anahtar asla gösterilmez/loglanmaz |
| Voice | — | Cihaz listeleme/test gerçek mikrofon-hoparlöre dokunur → bu oturumda çalıştırılmaz, **NOT VERIFIED**; wake word yalnızca destekleniyorsa |
| Location | `engines.local.profile` (manuel şehir) | Geocode ağ kullanır (zaten ayrı araç) |
| Devices & Monitors | `monitors`, `pick_monitor_geometry`, preview | Ekran yakalama izni/önizleme gizliliği korunur |
| Security & Permissions | policy, bekleyen onaylar, grants | **Varsayılanlar gevşetilmez**; yalnızca görüntüleme + mevcut güvenli kontroller |
| Integrations | WhatsApp/YouTube/takvim araçları, `features` | Uygulanmamışlar "Not Implemented" |
| Diagnostics & About | sürüm, git, test sayısı | Rapor hassas veri içermez; ayarları sıfırla = onaylı eylem |

### Ek özellikler
| Özellik | Durum | Not |
|---|---|---|
| Approvals banner/modal/geri sayım | ✅ (P0) | Modal alanları (geri alınabilirlik, rollback) eksik; bildirim tepsisi yok |
| Approval `outcome` görünümü | ❌ | Veri hazır (P1-6 audit); Activity Logs'ta gösterilecek |
| Global search / Ctrl+K | ❌ | Riskli action → onay akışı; sır indekslenmez |
| Customizable dashboard | ❌ | Onay/güvenlik bileşenleri gizlenemez (kural) |
| Component-level status | ❌ | Aşama A'da saf mantık + üst çubuk |

## 2. Brief ile gerçek arasındaki çelişkiler / karar gerektirenler
1. **Sayım:** §19 "14 ana bölüm" diyor; §2 menüsü 11 öğe. 11 esas alındı.
2. **Agents:** kodda ajan yok. Sayfa yalnızca gerçek job lane/görevleri gösterir; ajan kartı çizilmez → "Not configured".
3. **Provider:** yalnızca Gemini uygulanmış (`providers-status.md`). Diğerleri seçilebilir gösterilmez.
4. **Gerçek API / cihaz / repo dışı ayar** gerektiren Settings eylemleri (bağlantı testi, ses cihazı testi, Windows başlangıcı) CLAUDE.md gereği ayrı onay ister; arayüzde "Test için onay gerekli / Not verified" olarak durur.
5. **Tools durumu:** brief "son kullanım/son hata/test durumu" ister; çalışma zamanında test durumu yok. Registry sayıları ve risk sınıfı gerçektir; test kanıtı yoksa "Data unavailable".
6. **§6'daki dry-run cümlesi** bozuk ifade; P1-2 davranışı esas (yalnızca literal `False` gerçek girdidir).
7. **Sıcaklık:** sampler yalnızca CPU/RAM/GPU/VRAM verir; sıcaklık güvenilir kaynak yok → gösterilmez.
8. **Acil durdur yanlış tıklama koruması** ile hız çelişir. Öneri (Aşama D): tek tıkla "armed" (2 sn) + ikinci tıkla; klavye kestirmesi tek basış kalır. Karar kullanıcıda.
9. **Marka dili:** brief İngilizce etiket ("Not verified") + Türkçe metin karışık; arayüzde Türkçe metin + brief'in standart durum etiketleri (İngilizce) birlikte kullanılacak.
10. **Mevcut sol/sağ panellerdeki tüm eylemler** (onay, ek, proje, skill, hafıza, rutin) korunur; yeniden konumlandırılır, silinmez.

## 3. Uygulama sırası (brief §19) ve bu dalın kapsamı
| Aşama | İçerik | Durum |
|---|---|---|
| 0 | Denetim (bu belge) | ✅ |
| A | Tema jetonları, component-level status mantığı, nav modeli + sol navigation, üst status bar, sayfa kabı, alt çubuk | bu dalda |
| B | Sayfalar (11) gerçek veriye | planlı |
| C | Settings (9) | planlı |
| D | Safety UX (modal alanları, bildirim tepsisi, acil durdur koruması, outcome görünümü) | planlı |
| E | Search/palette, dashboard, light tema | planlı |
| F | Gerçek makine doğrulaması (resize, çift monitör, DPI, cihaz), performans, sahte-veri taraması | **kullanıcı makinesi gerekir** |

## 4. Aşama A durumu (wp/hud-v21-shell)
Yapıldı: `hud/theme.py` (brief jetonları, birebir), `hud/nav.py` (11 menü, `implemented` gerçeği),
`hud/components.py` (7 bileşen + "en kötü bileşen" birleştirmesi; asla "Optimal" üretmez),
`HudViewModel.component_status()` (gerçek okumalar; okunamayan `None`), ControlCenter kabuğu
(üst bar + sağlık etiketi + sol navigation + sayfa kabı; tek pencere, sayfa değişiminde pencere açılmaz;
onay bandı ve alt çubuk her sayfada). Yalnızca Command Center sayfası yapılı; diğer 10 sayfa
"Not implemented" yer tutucusu (sahte veri yok).

Bilinçli olarak yapılmadı (sonraki aşamalar): sağ bilgi panelinin global chrome'a taşınması,
alt çubukta aktif görev sayacı, acil durdur yanlış tıklama koruması, bildirim tepsisi,
sayfaların gerçek veriye bağlanması, Settings, arama/dashboard.

**Doğrulanmadı (NOT VERIFIED):** gerçek ekranda görünüm/hizalama, yeniden boyutlandırma, çift monitör,
DPI. Testler yalnızca Tk widget durumunu ve mantığı doğrular.

Not: `tests/test_hud_phase4.py::test_close_stops_sampler_preview_and_timers_and_is_idempotent`
belirli modül kombinasyonlarında (`test_single_window test_p0_approval test_hud test_hud_phase4
test_p0_startup` birlikte) başka testlerin sızdırdığı `hud-resources` thread'i yüzünden düşer;
bu aşamadan bağımsız (değişiklik stash'lenince de düşüyor). Tam suite sırasında geçer.

## 5. Aşama B durumu (wp/hud-v21-shell)
Yapıldı: `hud/page_data.py` (Tk'siz, gerçek kaynak), `hud/pages.py` (Tk renderer + sayfa kontrolleri),
`core/audit.read_events` (güvenli alanlı denetim okuyucu; argümanlar gösterilmez).

| Sayfa | Gerçek veri kaynağı | Sayfadaki kontroller |
|---|---|---|
| Tasks | `JobStore` + `Orchestrator` (`active/queued/recoverable/previous_tasks`, `task_detail`) | Duraklat/Devam, İptal (mevcut VM eylemleri) |
| Tools | `ToolRegistry` (risk, taint) + `discover()` modül haritası + `PolicyEngine` (onay) + `TaskHistory` (son kullanım/hata) | yok (çalıştırma yok) |
| Activity Logs | `AuditLog` JSONL (son 2 gün) | olay/risk/araç filtresi |
| AI Core | `KNOWN_PROVIDERS` kataloğu, `has_gemini_api_key` (yalnızca var/yok), `ModelRouter`, `BudgetManager`, Live kullanım gözlemi | yok (anahtar yönetimi Settings'te) |
| Workspace | `Workspace.roots/list_dir`, `AttachmentStore` | Proje bağla, etkinleştir, bağlantıyı kaldır |
| Knowledge Base | `knowledge.db` (`KnowledgeBase.status`; DB yoksa oluşturulmaz) | yok |
| Memory | `MemoryStore` (global + aktif proje) | Ara, Onayla, Sil (onaylı) |
| Routines | `RoutineStore` + `features.routines` | Onayla, Durdur, Sil |
| Agents | `JobRunner.limits` + iş deposu (lane'ler); `runtime.agents` varsa listelenir | yok |

Acil durdur: tek tıkla ve F12 ile anında; gecikme/modal/ek onay yok; kırmızı dolgulu, en büyük
kontrol, en sağda, bölücü + boşlukla diğer kontrollerden ayrı. (Önceki kodda klavye kestirmesi yoktu
-- F12 bu aşamada eklendi; ui.py'deki Esc eski pencerede kapatmadır, dokunulmadı.)

Kalanlar: Settings (Aşama C); Tasks öncelik değiştirme/tekrarla; KB yeniden indeksleme düğmesi;
Activity Logs tarih filtresi; Routines takvim/geçmiş; AI Core bağlantı testi (ayrı onay).
Gerçek makinede doğrulanmadı: görsel hizalama, tablo okunabilirliği, DPI/çift monitör, F12'nin
gerçek klavyede/odak durumlarında davranışı, gerçek `_on_stop_command` zincirinin HUD'dan tetiklenmesi.

## 6. Aşama C durumu (Settings)

Tk'siz model `hud/settings_model.py` (şema + kalıcılık), form `hud/settings_page.py`, gerçek-cihaz
yardımcıları `hud/device_tools.py`. Sol: 9 bölüm; sağ: seçilen bölümün kartları (açıklama + durum
rozeti: Working / Restart required / Not implemented / Unavailable). Kaydet / Varsayılana Dön / İptal;
kaydedilmemiş değişiklik `●` ile işaretlenir.

| Bölüm | Gerçek kaynak | Notlar |
|---|---|---|
| General | `config.json` (`preferred_editors`, `hud_prefer_secondary`), `features` | dil: Not implemented |
| Appearance | tema belirteçleri (salt okunur) | açık tema / yazı boyutu: Not implemented (Aşama E) |
| AI & API | DPAPI (`gemini_api_key`, `youtube_api_key`), `youtube_channel_handle` | anahtar yazma-yalnız; bağlantı testi onaylı gerçek çağrı |
| Voice | `voice`, `audio_mode`, `features.mic_release_on_pause` | cihaz seçimi: Not implemented; mikrofon/hoparlör testi onaylı |
| Location | `engines.local.profile` (`location`) | OS konum erişimi yok; elle giriş; silme onaylı |
| Devices & Monitors | `engines.system.monitors.list_monitors`, PyAudio listeleme (akış açmaz) | pencereyi monitöre taşı |
| Security | `autonomy` (yalnız L0/L1), `features.strict_writes`; salt okunur policy/audit | Windows başlangıç: Not implemented (okuma-yalnız kayıt durumu) |
| Integrations | `youtube_oauth_client_id`, DPAPI `youtube_oauth_client_secret`, `features.feed_network` | OAuth akışı bu aşamada yok |
| Diagnostics & About | VM bileşen durumu, feature kaynakları, yollar | salt okunur |

Değişmezler: sır değeri hiçbir widget'a/loga/audit'e yazılmaz (audit yalnız anahtar adları);
geçersiz toplu kayıt hiçbir şey yazmaz; UI otonomiyi L2+ yapamaz; policy/audit kapatılamaz;
sayfa ilk gösterimde okur (UI-only modda depo okunmaz).
Gerçek makinede doğrulanmadı: mikrofon/hoparlör testleri, Gemini bağlantı testi, ses cihazı listesi,
çift monitörde taşıma, DPI/pencere küçültme görünümü, yeniden başlatmada geri yükleme (gerçek DPAPI).

## 7. Aşama D/E/F durumu

**D (etkileşim):** bildirim tepsisi (`hud/notifications.py`, `hud/overlays.py`; kaynak: audit
`approval` / `tool_rejected` / `tool_finish failed` / `policy deny` + HUD'un kendi olayları: acil durdurma,
ayar kaydı, yeni onay) üst çubuktaki zil + okunmamış sayacı; onay bandına DETAY (tam ayrıntı, karar yine
yalnız bandda); acil durdurma tüm sayfalarda tek tık/F12 + sonuç bildirimi (başarısızlık dahil).
`audit.read_events` artık `status` alanını da döndürür (değer güvenli: completed/failed).
**E (deneyim):** Ctrl+K arama (`hud/search.py`: sayfalar + Settings alanları + kayıtlı araçlar; Settings
sonucu ilgili bölümü açar); Command Center sol/sağ panel açma-kapama (Settings > Appearance, kalıcı);
açık tema (`hud_theme`, açılışta seçilir → yeniden başlatma; WCAG kontrast testli); sayfa geçişinde başlık
renk geçişi; üst çubukta arama/zil/ayar. Referans PNG (`docs/reference/hud/…234337.png`) gerçekten
incelendi: bu bir maket — gerçek olmayan içerik (4 bağlı LLM, "OPTIMAL", sahte ajanlar, hava/ağ
göstergeleri, takvim/Conversations/Workflows menüleri, Executive Briefing) bilinçli olarak KOPYALANMADI;
yalnızca düzen dili (üstte arama/zil/ayar, kart yüzeyleri, sol menü, alt komut çubuğu) uyarlandı.
**F (kök neden):** `hud-resources`: `test_close_stops_sampler…` küresel thread listesine bakıyordu; başka bir
testin yavaş sağlayıcıda takılı daemon örnekleyicisi (stop() en çok 1 sn bekler) aynı adı taşıdığı için
sıraya bağlı düşüyordu → test kendi thread'ine bakacak şekilde düzeltildi. `test_shutdown_rejects_new_tool_calls`:
mesaj deterministik "fatal" sınıfında (yeniden deneme/replan yok); kalan tek makul aday yük altında
`run_coroutine_threadsafe(...).result(5)` zaman aşımı — YENİDEN ÜRETİLEMEDİ, NOT VERIFIED (tanı çıktısı testte durur).
