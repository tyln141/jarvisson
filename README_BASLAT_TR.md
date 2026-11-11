# JARVIS V3.2 — Doğrudan çalıştırma

1. ZIP'i yeni bir klasöre çıkarın.
2. `BASLAT_JARVIS.bat` dosyasına çift tıklayın.
3. İlk çalıştırmada Python 3.11+ sanal ortamı proje dışında (`%LOCALAPPDATA%\JARVIS\venv314`) oluşturulur ve `requirements.txt` paketleri (`tzdata` dahil) kurulur. Yalnızca denetim için `JARVIS_LAUNCH_CHECK=1` ortam değişkeniyle çalıştırın (uygulamayı başlatmaz). Python 3.14 için PyAudioWPatch hazır Windows wheel kullanır; C++/PortAudio derlemesi yapılmaz. Bu aşamada internet bağlantısı gerekir.
4. JARVIS açıldığında `SYSTEM SETTINGS → SETTINGS → API SETTINGS` ekranını açın.
5. Gemini API anahtarını girin. YouTube için ayrıca YouTube Data API v3 anahtarını ve kanal `@handle` bilgisini girin.

API anahtarları ZIP'e veya proje klasörüne yazılmaz; Windows DPAPI kullanıcı deposunda saklanır. Anahtarları sohbete göndermeyin.

Sesli kullanımda JARVIS'in mikrofonu tek bir akış olarak kullanılır. Çift alkış algılama da aynı akıştan yapılır; ikinci bir mikrofon açılmaz.

Donanım için:

- “JARVIS, bilgisayarımın donanım özelliklerini göster.”
- “İşlemcim, anakartım, ekran kartım ve RAM modüllerim neler?”

Anlık kullanım yüzdeleri için `sys_info`, gerçek donanım modeli ve envanteri için `hardware_inventory` kullanılır.

Eski `JARVIS.exe` bu pakete alınmamıştır. Güncel düzeltmeler için yalnızca `BASLAT_JARVIS.bat` dosyasını kullanın.
