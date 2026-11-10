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

## Geri alma
```powershell
git tag                              # v3.2-baseline, v3-phase0 ...
git checkout v3.2-baseline           # tüm kodu V3.2'ye döndürür (çalışma klasöründe)
git checkout main                    # geri dön
# Sadece bir bayrağı kapatmak için (kod geri alınmadan):
$env:JARVIS_FEATURE_POLICY_ENFORCE = "0"   # critical hariç onayları kapatır
```
Git deposu OneDrive dışındadır: `C:\Users\tayla\.jarvis-git\jarvis.git` (çalışma klasöründeki `.git` bir yönlendirme dosyasıdır).
