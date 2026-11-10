# JARVIS Windows V3 — C Planı çalışma kopyası

Bu arşiv, GitHub `v3.0.0-windows` kaynak kodu temel alınarak hazırlanmış bir çalışma kopyasıdır. Orijinal yazarın kodu ve lisans bilgileri korunmalıdır.

## Bu pakette yapılan değişiklikler

- Day 1 güvenlik paketi: API anahtarları proje dosyasından çıkarıldı; ortam değişkeni veya Windows DPAPI kullanıcı deposu kullanılıyor.
- `shell_run`, kabuk zinciri/yönlendirme reddi, salt-okunur allowlist, `shell=False` ve zaman aşımı sınırı ile daraltıldı.
- Medya, WhatsApp ve uygulama açma akışlarındaki `shell=True` çağrıları kaldırıldı.
- Tkinter'e gelen arka plan güncellemeleri tek bir UI kuyruğundan ana iş parçacığına taşındı.
- Emergency Stop ses/görev akışını kesiyor; SHUTDOWN callback'i Gemini Live, wake listener ve ses kaynaklarının kontrollü kapanışını başlatıyor.
- `core/tool_registry.py`, `core/tool_gateway.py`, `core/task_manager.py` ve `core/agent_core.py` ile ilk çalışan araç/görev geçidi eklendi.
- 8 yeni güvenlik/çekirdek testi ile toplam test sayısı 13'e çıkarıldı.
- `actions/project_tools.py` eklendi.
- `list_project_files` aracı, JARVIS proje klasöründeki incelenebilir kaynak dosyalarını listeler.
- `analyze_project` artık Python AST sözdizimi kontrolü, dosya/satır/sütun konumlu bulgular, öneriler ve Markdown raporu üretir.
- `verify_project` eklendi; yalnızca güvenli `tests/test*.py` dosyalarını sabit `unittest discover` komutuyla, shell kullanmadan ve en fazla 120 saniye çalıştırır.
- Test sonuçları gerçek dönüş koduna göre `BAŞARILI`, `BAŞARISIZ`, `ZAMAN AŞIMI`, `ATLANDI` veya `HATA` olarak raporlanır.
- Araçlar `main.py` içindeki Gemini araç tanımlarına ve yürütme akışına bağlandı; `analyze_project` açıkça istenirse `run_tests=true` kabul eder.
- Gizli dosyalar (`.env`, API anahtarları/kimlik bilgileri), üretilmiş klasörler ve büyük dosyalar inceleme dışında tutulur.
- Raporlar `reports/` klasörüne yazılır; test çıktısı ve rapor metni yaygın anahtar/token biçimleri için redakte edilir.
- Beş regresyon testi `tests/test_project_tools.py` içinde bulunur.
- V3.1 düzeltmesi: Gemini Live transcriptindeki control token'ları tool çağrısı veya üretilmiş ses yokken yanlışlıkla genel ses çözümleme hatası olarak gösterilmiyor.
- V3.1 düzeltmesi: `send_tool_response` hataları transcript hatalarından ayrıştırılıp DEBUG paneline yazılıyor; FunctionResponse sonuçları düz metin olarak güvenli biçimde gönderiliyor.
- V3.1 düzeltmesi: YouTube API Settings kaydetme ekranında boş Gemini anahtarı sessizce yutulmuyor ve güncel kaynak sürümü `VOICE CORE · Windows · V3.1` rozetiyle ayırt ediliyor.
- V3.2 düzeltmesi: Wake listener için ikinci mikrofon akışı kaldırıldı; çift alkış algılama Live mikrofon paketlerinden yapılır.
- V3.2 düzeltmesi: Emergency Stop aktif Live oturumunu kontrollü biçimde yeniler, ses/kuyrukları temizler ve metin gönderim hatalarını görünür kılar.
- V3.2 düzeltmesi: YouTube eksik yapılandırması genel ERROR durumuna çevrilmeden kullanıcıya aktarılır; YouTube ayarı Gemini anahtarı olmadan da kaydedilebilir.
- V3.2 özelliği: `hardware_inventory` aracı CPU modeli, anakart/BIOS, GPU/VRAM, RAM modülleri, diskler, monitörler ve Windows sürümünü okur.
- Kurulum düzeltmesi: Python 3.14'te kaynak derlemesine düşen `pyaudio` yerine CPython 3.14 Windows wheel'i bulunan `PyAudioWPatch==0.2.12.9` kullanılır.

## Yeni araçların kullanımı

JARVIS'e şu tür komutlar verilebilir:
- “JARVIS proje dosyalarını listele.”
- “JARVIS kendi kaynak kodunu satır konumlarıyla statik olarak incele ve rapor oluştur.”
- “JARVIS testleri kontrollü çalıştır ve sonucu doğrula.”
- “JARVIS proje mimarisini inceleme raporu hazırla.”

Statik analiz uygulama kaynak kodunu çalıştırmaz veya değiştirmez. Test doğrulaması yalnızca açıkça istendiğinde proje testlerini ayrı bir süreçte çalıştırır; rapor tek başına kapsamlı bir güvenlik denetimi değildir.

## Test

Proje kökünde:

```powershell
python -m unittest discover -s tests -v
```

JARVIS içinden doğrulama için `verify_project` aracı kullanılabilir. Bu çalışma ortamında ayrıca Python kaynakları `py_compile` ile, testler ise gerçek `unittest` komutuyla kontrol edilmiştir; Gemini Live, mikrofon, ses çıkışı ve Windows entegrasyonu uçtan uca test edilmemiştir.

## Güvenlik

`config/api_keys.json` artık yalnızca şablondur; kişisel anahtarları arşive eklemeyin. API anahtarları ortam değişkeninden veya Windows DPAPI kullanıcı deposundan okunur. `shell_run` yalnızca sınırlı salt-okunur komutları `shell=False` ile çalıştırır; cmd/PowerShell ve kabuk zincirleri reddedilir.

## Kurulum notu

Eski Gemini anahtarını iptal edip yenileyin; yeni anahtarı sohbete veya kaynak ağacına koymayın. İsterseniz PowerShell oturumunda `$env:JARVIS_GEMINI_API_KEY = "..."` tanımlayın veya uygulamanın API ayar ekranından kaydedin. Güncel Python kaynaklarını çalıştırmak için `setup.bat` sonrasında `venv\\Scripts\\activate.bat` ve `python main.py` kullanın. Mevcut `JARVIS.exe` bu çalışmada yeniden paketlenmedi; güvenlik paketi kaynak sürümünde geçerlidir.
