# JARVIS V3 — Geliştirme Günlüğü

Temel: `v3.2-baseline` (git etiketi). Yedek zip: `C:\Users\tayla\JARVIS_BACKUPS\`.

## Faz 0 — Core Foundation ve güvenlik (`v3-phase0`)

### Yeni modüller
- `core/policy.py` — Policy Engine: risk + argüman + taint → allow/confirm. Bilinmeyen risk = `write` (fail-closed).
- `core/approvals.py` — Approval Broker: yalnızca HUD onayı; requester yoksa/zaman aşımı/iptal → **reddet**.
- `core/audit.py` — JSONL denetim günlüğü (`%APPDATA%\JARVIS\audit\`), sır maskeli, yazma hatası araçları bozmaz.
- `core/redaction.py` — iç içe sır/anahtar maskeleme (denetim günlüğü + görev defteri ortak).
- `core/features.py` — rollback bayrakları (`JARVIS_FEATURE_POLICY_ENFORCE=0`, `JARVIS_FEATURE_AUDIT_LOG=0` veya kullanıcı config `features`).

### Değişenler
- `ToolGateway.admit()` (async): kapanış → normalize/doğrula → politika → HUD onayı → görev kaydı → denetim. `main.py` artık yalnızca bunu kullanır.
- `ToolRegistry`: risk tablosu fail-closed, `taints_context`, `coerce_args` ("true"/"5" → bool/sayı, tanımsız alanlar atılır), 8000 karakter sınırı.
- `TaskManager`: terminal durum değişmez (`cancelled` → `completed` olamaz), `cancel_event` + iptal kancaları, çalışan görev budanmaz, derin maskeleme.
- `open_app`: serbest `startfile` yolu kapatıldı; alias tablosu aynen çalışır, alias dışı ad yalnızca yüklü uygulama (PATH dışı-proje / Başlat Menüsü kısayolu).
- `shell_run`: yürütülebilir yalnızca `System32` içinden, mutlak yolla; yol/URI reddi; `route`/`ver` kaldırıldı; tehlikeli argümanlar engelli; token bazlı blok listesi (yanlış pozitif yok).
- `memory_manager`: atomik yazma, kilit, bozuk dosya **karantinaya** alınır (üzerine yazılmaz), `save_user_memory` (kategori allowlist, boyut sınırı), `whatsapp_contacts` korumalı.
- `analyze_screen`: gerçek aktif pencere yakalanır; alınamazsa tüm ekran yakalanır ve bu açıkça etiketlenir.
- `ui.py`: HUD onay penceresi (`request_approval`); varsayılan odak REDDET.
- `prompt.txt` / araç açıklamaları: Apple/macOS kalıntıları ve her zaman başarısız `ls` örneği kaldırıldı; takvim/hatırlatıcı **gerçekte yapabildiklerini** söylüyor.
- `requirements.txt`: sürüm aralıkları, `PyAutoGUI`.
- Testler `reports/` klasörüne yazmıyor.

### Davranış değişiklikleri (bilerek)
- WhatsApp `send_now=true`, `delete_*` (takvim/hafıza dahil) ve **ekran/YouTube içeriği okunduktan sonraki** yazma araçları HUD onayı ister. Sesli "evet" onay sayılmaz.
- `save_memory` yalnızca `identity | preferences | projects | notes` kabul eder.
- Alias dışı `open_app` ve yol/URL içeren girdiler reddedilir.

### Bilinen sınırlar (dürüst liste)
- İptal **işbirlikçi**: görev durumu ve `cancel_event`/kancalar gerçek, fakat `shell_run`/`verify_project` alt süreçleri henüz bu kancalara bağlı değil (Faz 1).
- Onay beklerken Live alım döngüsü bekler (≤60 sn). Bloke etmeyen araç yürütme Faz 2'dedir.
- Taint, kullanıcının yeni konuşma/yazısıyla sıfırlanır; hoparlörden gelen yabancı ses de "kullanıcı turu" sayılabilir.
- `analyze_screen` DPI/çoklu monitör yakalaması **gerçek cihazda elle doğrulanmalı**; birim testi yok.
- Canlı Gemini oturumu, mikrofon ve ses çıkışı bu ortamda test edilmedi.
- `actions/health.py` ve `actions/tts.py` projede hiçbir yerden içe aktarılmıyor (ölü kod); silinmedi, onayınızı bekliyor.

## Faz 1–6 özeti (etiketler: `v3-phase3`, `v3-phase4`, `v3-phase-hud`, `v3-phase5`, `v3-phase6`)
- **F1/F2** `core/{jobs,planner,executor,models,memory_store,skills,orchestrator,runtime}.py`, `live/`: arka plan görevleri (gerçek iptal), planlayıcı/yürütücü, bütçe, kapsamlı hafıza, skill karantinası, Live oturum sürdürme/yeniden bağlanma.
- **F3** `engines/local/`: varsayılan konum Ankara, Open-Meteo hava, yerel saat.
- **F4** `engines/system/`: monitör/pencere listeleme-taşıma, telemetri, çalışma alanı kum havuzu + Geri Dönüşüm Kutusu + geri alma günlüğü; `analyze_screen(target="monitor_N")`.
- **HUD** `hud/`: Kontrol Merkezi penceresi (ikinci monitöre yerleşir), `JARVIS_FEATURE_CONTROL_CENTER=0` ile kapanır. Eski orb penceresi aynen durur.
- **F5** `engines/creator/`: ffmpeg komut kurucuları, vurgu puanlama/SRT, kapak, Premiere XML, After Effects JSX, taslak/takvim, YouTube OAuth(PKCE)+yayın kapısı (`critical`, içerik özetine bağlı, varsayılan `private`).
- **F6** `engines/dev/`: korumalı yama (hepsi-ya-hiç, yedekli, kendi kaynağını varsayılan reddeder), korumalı git (main'e commit yok, push yok, hook yok), izinli komut çalıştırıcı, sınırlı hata ayıklama döngüsü.

### Faz 1–6 için bilinen sınırlar
- ffmpeg bu makinede kurulu değil: kesme/dikey/ses komutları yalnızca komut kurucu seviyesinde test edildi, gerçek render edilmedi.
- YouTube OAuth/yükleme/analitik yalnızca sahte HTTP ile test edildi; gerçek hesap kullanılmadı. Kullanıcı kendi OAuth istemcisini oluşturmalı.
- Premiere XML içe aktarma ve After Effects JSX/aerender gerçek Adobe uygulamalarıyla doğrulanmadı.
- `dev_run` bir işletim sistemi kum havuzu değildir (izinli komut listesi + temizlenmiş ortam + zaman aşımı); bu yüzden `high` risk ve HUD onaylıdır.
- Sürükle-bırak (tkinterdnd2 yok) yapılmadı; "Proje bağla" klasör seçici kullanılır.
- Canlı Gemini sesi, mikrofon ve gerçek kullanıcı hesapları bu ortamda test edilmedi.

## Geri alma
```powershell
git tag                              # v3.2-baseline, v3-phase0 ...
git checkout v3.2-baseline           # tüm kodu V3.2'ye döndürür (çalışma klasöründe)
git checkout main                    # geri dön
# Sadece bir bayrağı kapatmak için (kod geri alınmadan):
$env:JARVIS_FEATURE_POLICY_ENFORCE = "0"   # critical hariç onayları kapatır
```
Git deposu OneDrive dışındadır: `C:\Users\tayla\.jarvis-git\jarvis.git` (çalışma klasöründeki `.git` bir yönlendirme dosyasıdır).
