# JARVIS C Planı — Kurulum ve doğrulama

1. Arşivi yeni bir klasöre çıkarın.
2. Eski Gemini anahtarını iptal edip Google AI Studio hesabınızdan yeni anahtar oluşturun. Anahtarı sohbete, rapora veya proje klasörüne koymayın.
3. İsterseniz PowerShell oturumunda geçici olarak tanımlayın:

```powershell
$env:JARVIS_GEMINI_API_KEY = "YENI_ANAHTARINIZ"
```

Uygulamanın API ayar ekranından kaydettiğiniz anahtar Windows DPAPI ile proje klasörü dışındaki kullanıcı alanında saklanır. `config/api_keys.json` yalnızca şablondur.

4. ZIP içindeki `BASLAT_JARVIS.bat` dosyasını çift tıklayın. İlk çalıştırmada Python sanal ortamını proje klasörünün **dışında** (`%LOCALAPPDATA%\JARVIS\venv314`) ve gerekli paketleri (`tzdata` dahil) hazırlar; sonraki çalıştırmalarda doğrudan JARVIS'i açar. Python 3.11+ ve ilk kurulum için internet bağlantısı gerekir. Python 3.14'te PyAudioWPatch hazır wheel kullanılır.

Uygulamayı başlatmadan yalnızca ortamı denetlemek için (hiçbir şey oluşturmaz/kurmaz; çıkış kodu 0 = tamam):

```powershell
$env:JARVIS_LAUNCH_CHECK = "1"; .\BASLAT_JARVIS.bat
```

Elle çalıştırmak isterseniz:

```powershell
& "$env:LOCALAPPDATA\JARVIS\venv314\Scripts\Activate.ps1"
python -m unittest discover -s tests -p "test*.py" -t . -v
python main.py
```

5. JARVIS içinde “kendi kaynak kodunu satır konumlarıyla incele” dediğinizde `analyze_project` kullanılır.
6. Test keşfi ve çalıştırması için “testleri kontrollü çalıştır ve sonucu doğrula” deyin; `verify_project` gerçek sonucu raporlar.

Notlar:

- `config/api_keys.json` ve `config/api_keys.example.json` içinde gerçek sır bulunmamalıdır.
- API anahtarları ortam değişkeninden veya Windows DPAPI kullanıcı deposundan okunur; kaynak dosyaya geri yazılmaz.
- Statik analiz uygulama kaynak kodunu çalıştırmaz; yalnızca Python AST parse ve dosya/satır bulgusu üretir.
- Shell aracı yalnızca sınırlı, salt-okunur komut allowlist'ini `shell=False` ile çalıştırır; kabuk zincirleri ve PowerShell/cmd yönlendirmeleri reddedilir.
- Live ses akışı artık tek bir mikrofon sahibine sahiptir; çift alkış algılama aynı mikrofon paketlerinden yapılır ve ikinci PyAudio input stream açılmaz.
- Emergency Stop aktif Live oturumunu güvenli biçimde yeniler; ses/kuyruklar temizlenir ve bekleyen metin komutları yeni oturum hazır olduğunda gönderilir.
- Kontrollü test çalıştırma yalnızca `tests/test*.py` dosyalarını, shell kullanmadan ve en fazla 120 saniye çalıştırır.
- Eski `JARVIS.exe` bu ZIP'e alınmadı; güncel düzeltmeler yalnızca Python kaynak sürümündedir.

## V3.1 notu

Bu sürümde ses transcripti ile Gemini Live tool yanıtı hataları ayrıştırılmış, çift mikrofon çakışması giderilmiş, stop/resume yaşam döngüsü yenilenmiş ve `hardware_inventory` aracı eklenmiştir. Güncel kaynak sürümünü doğrulamak için HUD üstündeki rozetin `VOICE CORE · Windows · V3.2` olduğunu kontrol edin.

Güncel kaynak sürümünü kolayca başlatmak için `BASLAT_JARVIS.bat` dosyasını kullanın. `BASLAT_GUNCEL_KAYNAK.bat` aynı başlatıcıya yönlendirir.

## Donanım komutları

- “JARVIS, bilgisayarımın donanım özelliklerini göster.”
- “İşlemcim, anakartım, ekran kartım ve RAM modüllerim neler?”

Bu komutlar anlık kullanım yüzdelerini değil, Windows CIM/WMI üzerinden donanım envanterini okur. Seri numaraları varsayılan olarak raporlanmaz.
