# Faz 2B Aşama A — kullanıcı için sıralı komutlar (anahtarsız, yalıtılmış)

Kapsam: A1 (Tk 9.0 açılış/kapanış) ve A2 (çift monitör + DPI). Ayrıntı ve beklenen sonuçlar: `phase2b-test-procedure.md`.
Aşama B (gerçek Gemini Live, anahtar, mikrofon akışı, kota) **onaylanmadı** ve bu belgede yoktur.

## Neden güvenli (doğrulananlar, 2026-11-11)

| İddia | Kanıt |
|---|---|
| Geçici `APPDATA` / `JARVIS_DATA_DIR` kullanır | yalıtılmış ortamda `app_config.USER_CONFIG_DIR` geçici klasörün altında çıktı |
| Anahtar olmadan çalışır | yalıtılmış ortamda yapılandırmada anahtar yok (`False`); kullanıcı/makine düzeyinde `JARVIS_GEMINI_API_KEY` tanımlı değil. Anahtar değeri okunmadı |
| Gerçek API bağlantısı açmaz | `main.py` önce `ui.wait_for_api_key()` bekler, `JarvisLive` ve `genai.Client` ancak anahtar girilince oluşur. `import main` sırasında 0 soket bağlantısı ölçüldü |
| Ses kaydı/akışı yok | mikrofon akışı yalnızca `JarvisLive` oturumu içinde açılır (`pya.open`, `main.py` 1258/1425); anahtarsız bu kod hiç çalışmaz. Aşama A hiçbir ses dosyası yazmaz |
| Kullanıcı ayarlarını değiştirmez | ayar yolları geçici klasöre yönlenir; içe aktarma sonrası geçici klasör boştu, repoda izlenen dosya değişmedi |

Sınırlar (dürüstçe): bu kanıtlar kod incelemesi ve `import main` ölçümüdür; pencereyi açıp kapatmayı ben çalıştırmadım — onu sen yapacaksın (A1/A2).
Pencereyi açtığında **anahtar girme**, ayar ekranında **Kaydet'e basma** ve alttaki sosyal medya bağlantılarına **tıklama** (tarayıcı açar).

## Adımlar (PowerShell, tek oturum)

```powershell
# 0) Ön kontrol (hiçbir şey kurmaz/başlatmaz)
cd "$env:USERPROFILE\OneDrive\Desktop\jarvis"        # kendi klon yolun: <path-to-repo>
$env:JARVIS_LAUNCH_CHECK = "1"; .\BASLAT_JARVIS.bat; "çıkış kodu: $LASTEXITCODE"   # beklenen: KONTROL TAMAM, 0
Remove-Item Env:JARVIS_LAUNCH_CHECK

# 1) Yalıtılmış ortam (yalnızca bu pencere)
$tmp = Join-Path $env:TEMP "jarvis-stageA"; New-Item -ItemType Directory $tmp -Force | Out-Null
$env:APPDATA = $tmp; $env:JARVIS_DATA_DIR = "$tmp\data"
Remove-Item Env:JARVIS_GEMINI_API_KEY -ErrorAction SilentlyContinue
$py = "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\python.exe"    # LOCALAPPDATA değiştirilmedi

# 2) Anahtarsızlığı kendin doğrula (değeri yazdırmaz; beklenen: False)
& $py -c "import app_config; print('anahtar var mı:', bool(app_config.get_app_config_value('gemini_api_key','')))"

# 3) JARVIS'i başlat (A1/A2 için pencereyi incele, sonra pencere kapatma düğmesiyle kapat)
& $py main.py

# 4) Kapanış kontrolü ve temizlik
Get-Process python -ErrorAction SilentlyContinue | Select-Object Id, StartTime   # JARVIS'e ait artık süreç var mı?
Get-ChildItem $tmp -Recurse | Select-Object -First 20 FullName                   # geçici klasörde ne oluştu
Remove-Item -Recurse -Force $tmp
Remove-Item Env:APPDATA, Env:JARVIS_DATA_DIR      # bu pencereyi kapatman da yeterli
```

Not: `APPDATA` bu pencerede silinirse oturum bozulabilir; en temizi adım 4'ten sonra pencereyi kapatmaktır.

## Bana iletmen gerekenler
- Adım 0 çıkış kodu; adım 2 çıktısı (`False` olmalı).
- A1: pencere açıldı mı / kapanınca terminalde `Traceback` var mı / artık python süreci kaldı mı.
- A2: iki monitörde görünüm (kesilme, bulanıklık, taşma), Windows ölçek değerleri.
- Terminalde `[JARVIS] 🔌 Bağlanıyor` veya `Bağlandı` görürsen **hemen kapat ve bildir** (beklenmez).
- Sonuçlar `PASS/FAIL` olarak; yapmadığın madde `NOT_VERIFIED` kalır.

## Geri alma
Pencereyi kapat; takılırsa yalnızca JARVIS'in `python.exe` PID'ini `Stop-Process -Id <PID>` ile sonlandır; `$tmp` klasörünü sil. Kalıcı hiçbir ayar değişmedi.
