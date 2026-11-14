# core/providers.py — durum (P1-5)

**Sonuç: çalışma zamanına bağlı DEĞİL; kullanılabilir bir özellik olarak sunulmaz.**

## İnceleme
- `core/providers.py` (`ProviderRouter`, `CallableProvider`, `KNOWN_PROVIDERS`) yalnızca
  `tests/test_providers.py` tarafından kullanılır. `main.py`, `core/runtime.py`, HUD ve
  araçlar bu modülü içe aktarmaz.
- Çalışma zamanı `LLMClient`'ı (`core/runtime.py`) varsayılan Gemini arka ucuyla kurar;
  tek gerçekten uygulanmış sağlayıcı Gemini'dir ve zaten bu yoldan çalışır.
- Anthropic / OpenAI / Groq / Ollama yalnızca katalogdadır (`implemented=False`); ayrı
  kullanıcı kararı ve DPAPI anahtarı olmadan etkinleştirilemez.

## Karar
Bütünleştirme eklenmedi: yönlendirici bugün yeni bir yetenek katmaz (tek uygulanmış
sağlayıcı zaten kullanılıyor), bütçe/kayıt yolunu değiştirme riski taşır ve gerçek
harici API çağrısı ayrı onay gerektirir. Gemini Live ses akışı bu modülden bağımsızdır.

## Gelecekte bağlamak için
1. Kullanıcı ek sağlayıcıyı onaylar, anahtar DPAPI ile saklanır.
2. Sağlayıcı `LLMProvider` protokolünü uygular (`implemented=True`).
3. `ProviderRouter.as_backend(...)` `LLMClient(backend=...)`'e `core/runtime.py` içinde verilir.
4. Gerçek çağrı testi: NOT VERIFIED (bu aşamada çalıştırılmadı).

Ajan bu özelliği kullanılabilir olarak sunmamalıdır; `core/prompt.txt` içinde de yer almaz.
