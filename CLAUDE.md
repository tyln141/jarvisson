# JARVIS V3.2 — çalışma sözleşmesi

Python/Tk 9.0/Gemini Live kişisel asistan. Plan: `docs/plan/JARVIS_V3_FINAL_MASTER_PLAN.md`.

## Değişmezler
- Mevcut Python mimarisi korunur; HUD Tkinter/Tk 9.0 (Qt/web yok); Gemini Live ses mimarisi korunur.
- Tüm araç çağrıları `ToolGateway` üzerinden geçer; politika, audit, onay ve DPAPI korunur.
- Varsayılan otonomi L1. Kritik ve dış etkili işlemler her zaman kullanıcı onayı ister.
- Binance Trading Engine kapsam dışı. Eski V1 klasörüne (`C:\Users\<kullanıcı>\JARVIS`) dokunulmaz.
- `main`'e doğrudan commit yok; görev başına `wp/<id>-<ad>` dalı; push yok; merge/tag kullanıcı onaylı.
- Gerçek API çağrısı, OAuth, mesaj gönderme, yayınlama, paket kurma, repo dışı ayar: ayrı onay.
- Testler atlanmaz veya zayıflatılmaz; doğrulanamayan şey `NOT VERIFIED` yazılır.

## Kapı komutları (venv: `%LOCALAPPDATA%\JARVIS\venv314`)
```powershell
python -m unittest discover -s tests
ruff check . --no-cache --statistics
pyright --pythonpath <venv-python.exe>
git diff --check
```
Taban sayıları: `docs/development/lint-baseline.md`. Sayılar tabanı aşmamalı. Toplu `ruff --fix` yok.

## Okuma alışkanlıkları
- Önce Grep/ripgrep ile hedefi bul; yalnızca gerekli satır aralığını oku.
- Büyük dosyada sembol/LSP kullan; aynı dosyayı gereksiz tekrar okuma.
- Uzun test çıktısını özetle; hata varsa ilgili bölümü incele.
- Kütüphane API'si için sürüme uygun dokümanı kontrol et (kurulu SDK tipleri öncelikli).

## Sır kuralı
- API anahtarı, token, `.env` değerleri terminale, rapora, commit'e veya yedeğe yazılmaz.
- Tarama yalnızca yol + sınıf + sayı raporlar. Sır içeren dosyalar yedeklenmez/kopyalanmaz.

## Dosya koruma
- `örnek hud/`, `Analiz.txt` ve raporların orijinalleri taşınmaz, silinmez, yeniden adlandırılmaz.
- `docs/` altındakiler kopyadır; çakışmada üzerine yazılmaz.

## Her görev sonunda
Hedefli + tam test, Ruff/Pyright sayıları, sır taraması, `git diff` incelemesi, geri alma yolu.
