# Kullanılmayan / kapalı özellikler (P2-3, 2026-11-14)

Durum, kodda doğrulanmış gerçeklerdir; "çalışıyor" iddiası yoktur.

| Özellik | Durum | Nasıl açılır | Not |
|---|---|---|---|
| `core/providers.py` (ProviderRouter) | Çalışma zamanına BAĞLI DEĞİL | Yok (kütüphane + test) | Yalnızca Gemini uygulanmış ve `LLMClient` ile zaten kullanılıyor. Ayrıntı: `providers-status.md` |
| Rutin zamanlayıcı (`routines`) | Varsayılan KAPALI | `JARVIS_FEATURE_ROUTINES=1` veya config `features` | Kapalıyken rutin önerilir/onaylanır ama çalışmaz; ajan `feature_status` ile bilgilendirilir |
| Dış besleme ağı (`feed_network`) | Varsayılan KAPALI | `JARVIS_FEATURE_FEED_NETWORK=1` | Ağ yolu NOT VERIFIED (gerçek çağrı yapılmadı) |
| Kendi kodunu yamalama (`dev_self_modify`) | Varsayılan KAPALI | `JARVIS_FEATURE_DEV_SELF_MODIFY=1` | Kapalıyken `dev_patch` yalnızca çalışma alanı dosyalarını değiştirir |
| `strict_writes` | Varsayılan KAPALI | `JARVIS_FEATURE_STRICT_WRITES=1` | Açılırsa her `write` onay ister (L2 izni hariç) |
| PDF okuma (`pypdf`) | Paket kurulu değil | Kullanıcı onayıyla `pip install pypdf` | Eklenti okuyucu bu durumda PDF için açıklayıcı mesaj verir |
| Diğer LLM sağlayıcıları (Anthropic/OpenAI/Groq/Ollama) | Yalnızca katalog | Ayrı karar + DPAPI anahtarı + uygulama | `implemented=False` |

## P2'de temizlenenler
- `ToolGateway.begin` / `AgentCore.begin_tool`: ilkeyi (policy) atlayan eski giriş; yalnızca bir test çağırıyordu. Kaldırıldı, test `admit` kullanıyor.
- `backups/core-foundation-20261110/`: iki eski kopya (eski `tool_registry.py`, eski test); hiçbir yerden içe aktarılmıyordu. Kaldırıldı; `c8a6b2b` commit'inden geri alınabilir.

## Flaky `test_shutdown_rejects_new_tool_calls`
Kök neden **NOT VERIFIED**. Tek başına 330 koşu (en kötü süre 0,25 s), modül olarak 6 koşu, 12 CPU yükü altında 12 koşu ve tam suite'in birkaç koşusu başarılı. Tek gözlenen hata tam suite sırasındaydı. Test artık başarısızlıkta gerçek job kaydını yazdırır (`tests/test_phase3_integration.py`); tekrar görülürse o çıktı kök nedeni verir.
