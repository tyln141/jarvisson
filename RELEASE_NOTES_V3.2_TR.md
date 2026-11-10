# JARVIS V3.2 — Düzeltme notları

## Uygulanan düzeltmeler

- Gemini Live output transcriptindeki control token'lar, tool çağrısı veya gerçek ses üretimi sırasında yanlışlıkla genel ses çözümleme hatası olarak gösterilmiyor.
- Gerçek `send_tool_response` hataları ayrı loglanıyor ve DEBUG paneline hata türüyle yazılıyor.
- FunctionResponse sonuçları Gemini Live'a gönderilmeden önce düz metin olarak normalize ediliyor.
- YouTube API key ve kanal handle akışı korunuyor; boş Gemini anahtarı API Settings ekranında sessizce yok sayılmıyor.
- Güncel kaynak sürümü HUD üzerinde `VOICE CORE · Windows · V3.1` olarak görünür.
- `BASLAT_GUNCEL_KAYNAK.bat`, eski EXE yerine güncel Python kaynak sürümünü başlatır.
- Paket içindeki legacy EXE ve plaintext Gemini anahtarı teslim paketine alınmamalıdır.
- Wake listener artık ikinci mikrofon akışı açmaz; çift alkış algılama Live ses paketlerinden yapılır.
- Emergency Stop aktif oturumu kontrollü yeniler; ses/kuyruklar temizlenir ve metin komutları yeniden bağlanma sırasında kaybolmaz.
- YouTube eksik anahtar/kanal bilgisi genel ses hatası gibi gösterilmez.
- `hardware_inventory` aracı gerçek Windows donanım envanteri verir.
- Python 3.14 kurulumunda PyAudio kaynak derlemesi yerine `PyAudioWPatch==0.2.12.9` Windows wheel'i kullanılır.

## Doğrulama

- `py_compile`: başarılı.
- `unittest`: 17/17 başarılı.
- Gemini Live, mikrofon, gerçek ses çıkışı ve YouTube canlı API çağrısı bu ortamda çalıştırılmadı.

## Çalıştırma

1. Gereksinimleri `requirements.txt` üzerinden kurun.
2. API anahtarlarını `SYSTEM SETTINGS → SETTINGS → API SETTINGS` ekranından kaydedin veya ortam değişkenlerini kullanın.
3. `BASLAT_JARVIS.bat` dosyasını çalıştırın.
4. API Settings ekranında YouTube API key ile kanal handle'ını birlikte girin.
