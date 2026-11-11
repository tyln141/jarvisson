# Faz 2B — Gerçek cihaz test prosedürü (kullanıcı tarafından uygulanır)

Durum: **HAZIR, ÇALIŞTIRILMADI.** Bu belge yalnızca prosedürdür; hiçbir madde `PASS` değildir (hepsi `NOT_VERIFIED`).
Kullanıcı fiziksel olarak yapıp sonucu bildirmedikçe `PASS` yazılmaz.

## 0. Önemli: normal başlatma gerçek Gemini Live bağlantısı açar

`main.py` bir API anahtarı bulursa **hemen** Gemini Live'a bağlanır ve mikrofonu Google'a akıtır (kota kullanır).
Bu yüzden prosedür iki aşamadır:

| Aşama | API / anahtar | Mikrofon akışı | Onay durumu |
|---|---|---|---|
| **A — Anahtarsız** (bölüm 2) | yok (yalıtılmış ortam, anahtar bulunamaz) | yok | onay gerekmez |
| **B — Canlı** (bölüm 3) | **gerçek anahtar, gerçek bağlantı, kota** | var (yalnızca canlı akış; kayıt/saklama yok) | **AWAITING_APPROVAL** — ayrı açık onay olmadan yapılmaz |

Genel kurallar: ses kaydı veya ses dosyası saklanmaz; ayar ekranında anahtar girilmez (A'da); kalıcı ayar değiştirilmez;
hata olursa pencereyi kapat (bölüm 5), başka bir şey yapma.

## 1. Başlatma ve ön kontrol (her iki aşama)

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\jarvis"          # kendi klon yolunuz: <path-to-repo>
$env:JARVIS_LAUNCH_CHECK = "1"; .\BASLAT_JARVIS.bat     # beklenen: "KONTROL TAMAM: ...\JARVIS\venv314", çıkış kodu 0
Remove-Item Env:JARVIS_LAUNCH_CHECK
& "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe" scripts\device_check.py   # algılama (akış açmaz)
```

Doğrulandı (2026-11-11, bu makinede): kontrol kipi çıkış kodu 0; `device_check` 2 monitör, 11 giriş/14 çıkış ses aygıtı, Tk 9.0 algıladı.
Başarısızlık: "Sanal ortam yok" (çıkış 2) veya "Eksik paket" (çıkış 3) → `KURULUM_TR.md`'ye bak; JARVIS'i başlatma.

**Aşama A başlatma komutu (yalıtılmış, anahtarsız; kalıcı ayarlara dokunmaz):**
```powershell
$tmp = Join-Path $env:TEMP "jarvis-stageA"; New-Item -ItemType Directory $tmp -Force | Out-Null
$env:APPDATA = $tmp; $env:JARVIS_DATA_DIR = "$tmp\data"
Remove-Item Env:JARVIS_GEMINI_API_KEY -ErrorAction SilentlyContinue
& "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe" main.py
```
Ortam değişkenleri yalnızca bu PowerShell oturumunu etkiler; yeni bir pencerede normal ortam geri gelir. Yalıtım doğrulandı:
bu ortamda yapılandırmada anahtar yok (`False`) ve kullanıcı/makine düzeyinde `JARVIS_GEMINI_API_KEY` tanımlı değil.
Beklenen: API ayar ekranı açılır, bağlantı denenmez. **Anahtar girme.**

**Aşama B başlatma komutu (yalnızca onaydan sonra, yeni normal PowerShell penceresinde):**
```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\jarvis"; .\BASLAT_JARVIS.bat
```

## 2. Aşama A — anahtarsız testler

### A1. Tk 9.0 açılış ve kapanış
- Adım: Aşama A komutuyla başlat; pencerenin açılmasını bekle; pencereyi pencere kapatma düğmesiyle kapat.
- Beklenen: pencere açılır, ana ekran ve API ayar ekranı görünür; kapatınca süreç biter, terminalde `Traceback` yok.
- Başarısızlık: pencere hiç açılmaz, `TclError`, takılma, kapatınca süreç kalır (`Get-Process python`).
- Geri alma: terminalde `Ctrl+C`; kalırsa `Stop-Process -Id <JARVIS python PID>` (yalnızca o PID).

### A2. Çift monitör ve DPI
- Adım: pencereyi sırayla monitör 1 ve 2'ye sürükle; Windows Ayarlar'da ölçek farklıysa her iki monitörde bak.
- Beklenen: yazılar kesilmez/bulanıklaşmaz, pencere iki monitörde de tamamen görünür. Not et: monitör boyutları ve ölçek (`device_check` çıktısıyla aynı).
- Başarısızlık: yazı kesilmesi, pencerenin ekran dışında kalması, bulanıklık.
- Geri alma: pencereyi birincil monitöre sürükle; kapat.

### A3. HUD görünümü (Kontrol Merkezi)
- Not: Kontrol Merkezi yalnızca anahtar varken açılır; **A'da görünmesi beklenmez** (`NOT_VERIFIED` kalır, B3'te bakılır).

## 3. Aşama B — canlı testler (**onay gerekir**)

Ön koşul: kullanıcı "Gemini Live gerçek bağlantı testine onay veriyorum" demiş olmalı. Süre sınırı: toplam ≤ 5 dakika; mümkünse tek oturum.
Oturum sonunda bölüm 4'teki kayıtları al. Ses kaydedilmez; yalnızca sayı ve durum bilgisi yazılır.

### B1. Bağlantı
- Adım: Aşama B komutuyla başlat.
- Beklenen: terminalde `[JARVIS] ✅ Bağlandı.`, HUD'da `SYS: JARVIS hazır. Dinliyorum...`, durum LISTENING.
- Başarısızlık: `⚠️`, `ERR:` satırları, durum ERROR; anahtar hatası → `ERR: Gemini API anahtarı geçersiz`.
- Geri alma: pencereyi kapat.

### B2. Mikrofon ve hoparlör
- Adım: "JARVIS, merhaba" de; yanıtı dinle.
- Beklenen: HUD'da konuşman yazıya dökülür, JARVIS sesli yanıt verir, hoparlörden duyulur; Orb animasyonu çalışır.
- Başarısızlık: yazıya dökülme yok (mikrofon yanlış aygıt), ses yok (çıkış aygıtı), yarım/bozuk ses.
- Geri alma: Windows Ses ayarlarında varsayılan aygıtı kendin değiştir (JARVIS ayar değiştirmez); veya HUD'da Sustur.

### B3. HUD / Kontrol Merkezi görünümü
- Adım: Kontrol Merkezi penceresini incele; ACİL DURDUR, Sustur, Duraklat düğmelerini ve bütçe şeridini (ve "Live kullanım: gözlemleniyor (doğrulanmadı)" alanını) gör.
- Beklenen: paneller okunur, "Live kullanım" bütçe şeridini **değiştirmez**; çift monitörde pencere yerleşimi mantıklı.
- Başarısızlık: boş/kesik panel, çökme, düğme yanıtsız.
- Geri alma: Kontrol Merkezi'ni kapat (ana pencere etkilenmez).

### B4. Çift alkış
- Adım: JARVIS arka plandayken veya pencere küçükken mikrofona yakın iki kez, ≤2 sn aralıkla alkışla.
- Beklenen: terminalde `[Wake] Clap #1`, `[Wake] Clap #2`, `[Wake] Double clap - bringing JARVIS forward`; pencere öne gelir.
- Başarısızlık: `Clap` satırı yok (eşik/aygıt), tek alkışta tetiklenme, normal konuşmada yanlış tetiklenme.
- Geri alma: yok gerekmez; yanlış tetiklenmeler not edilir (eşik `CLAP_THRESHOLD=1800` koda dokunulmaz).

### B5. Monitör araçları (sesle)
- Adım: "Bağlı monitörleri listele" de (`list_monitors`, salt-okunur).
- Beklenen: iki monitörün çözünürlük, konum ve ölçeği `device_check` ile aynı.
- Başarısızlık: yanlış sayı/ölçek, araç hatası.
- Not: `analyze_screen` Gemini'ye ekran görüntüsü gönderir → **ayrı onay**; bu prosedürde yapılmaz.

### B6. Onay penceresi (reddet yolu)
- Adım: "Çalışma alanına `C:\Users\<sen>\Desktop` klasörünü ekle" de (`workspace_add`, risk `high` → onay ister). Gelen pencerede **Reddet**'e bas.
- Beklenen: onay penceresi başlık/ayrıntıyla açılır; Reddet sonrası eylem yapılmaz; JARVIS reddi bildirir; Kontrol Merkezi onay sayacı güncellenir.
- Başarısızlık: pencere çıkmaz, onay vermeden eylem gerçekleşir (**kritik hata**: hemen kapat ve bildir), pencere donar.
- Geri alma: Reddet; olduysa `workspace_list` ile kontrol et ve JARVIS'ten klasörü kaldırmasını iste.

### B7. Emergency Stop
- Adım: JARVIS uzun bir yanıt verirken (ör. "bir dakika boyunca bir hikâye anlat") **ACİL DURDUR**'a bas.
- Beklenen: ses hemen kesilir; HUD'da `SYS: Emergency Stop — aktif ses ve görev akışı kesildi.`; sonraki konuşmayla JARVIS normal devam eder (bağlantı kopmaz).
- Başarısızlık: ses sürer, görevler iptal olmaz, JARVIS yanıt vermez hale gelir.
- Geri alma: pencereyi kapatıp yeniden başlat.

### B8. Yeniden bağlanma
- Adım (güvenli, yalnızca kendi ağın): Wi‑Fi'yi 10–15 sn kapat, sonra aç.
- Beklenen: `⚠️`/`ERR: JARVIS bağlantısı kesildi (ağ); N sn sonra yeniden denenecek`, ardından `✅ Bağlandı.` ve LISTENING; sonra tekrar "merhaba" çalışır.
- Başarısızlık: sonsuz hata döngüsü, yeniden bağlanmama (>1 dk), ses/HUD takılması.
- Geri alma: ağı aç; olmazsa pencereyi kapat ve yeniden başlat.

### B9. Kapanış (shutdown)
- Adım: pencereyi kapat.
- Beklenen: süreç biter (terminalde `Kapatılıyor` yazısı yalnızca Ctrl+C yolunda garanti), `Traceback` yok, mikrofon göstergesi söner; `Get-Process python` ile artık süreç yok.
- Başarısızlık: süreç kalır, mikrofon açık kalır.
- Geri alma: `Stop-Process -Id <PID>`.

## 4. İncelenecek kayıtlar

| Kayıt | Yer | Ne aranır |
|---|---|---|
| Terminal çıktısı | JARVIS'i başlattığın PowerShell penceresi | `[JARVIS]`, `[Wake]`, `[Audit]`, `[TaskManager]`; `Traceback` |
| HUD günlüğü | pencere içi `SYS:` / `ERR:` satırları | bağlantı, Emergency Stop, onay |
| Audit | `%APPDATA%\JARVIS\audit\audit-<tarih>.jsonl` (A'da geçici `$tmp\audit`) | araç çağrıları ve onay sonuçları (`workspace_add` reddedildi mi) |
| Canlı kullanım defteri (B) | `%APPDATA%\JARVIS\jarvis.db` → `live_usage` | **yalnızca sayılar** (aşağıdaki sorgu) |

Defter sayısını (içerik değil) okuma:
```powershell
& "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe" -c "import sqlite3,os;d=sqlite3.connect(os.path.expandvars(r'%APPDATA%\JARVIS\jarvis.db'));print(d.execute('select count(*), count(distinct connection_id), min(total_tokens), max(total_tokens) from live_usage').fetchone())"
```
Yorum: bu sayılar S2-03 için **gözlemdir**; kümülatif mi artımlı mı sonucu ayrıca incelenir, bu prosedürde bütçeye bağlanmaz.

## 5. Güvenli geri alma (genel)
1. Pencereyi kapat. 2. Kalan süreç varsa yalnızca JARVIS'in `python.exe` PID'ini sonlandır. 3. Aşama A'da `Remove-Item -Recurse $env:TEMP\jarvis-stageA`.
4. Hiçbir kalıcı ayar değiştirilmedi (anahtar, `config.json`); B'de de ayar ekranına girilmez. 5. Şüpheli bir durumda API anahtarını yenilemek kullanıcının kararıdır.

## 6. Sonuç tablosu (kullanıcı doldurur)

| Test | Sonuç (PASS/FAIL/NOT_VERIFIED) | Not |
|---|---|---|
| A1 Tk açılış/kapanış | | |
| A2 Çift monitör + DPI | | |
| B1 Bağlantı | AWAITING_APPROVAL | |
| B2 Mikrofon/hoparlör | AWAITING_APPROVAL | |
| B3 HUD görünümü | AWAITING_APPROVAL | |
| B4 Çift alkış | AWAITING_APPROVAL | |
| B5 Monitör araçları | AWAITING_APPROVAL | |
| B6 Onay penceresi | AWAITING_APPROVAL | |
| B7 Emergency Stop | AWAITING_APPROVAL | |
| B8 Yeniden bağlanma | AWAITING_APPROVAL | |
| B9 Kapanış | AWAITING_APPROVAL | |
| S2-03 Live kullanım semantiği | BLOCKED | B1–B2 gözleminden sonra |
