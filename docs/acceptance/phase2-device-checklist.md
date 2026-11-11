# Faz 2 — Gerçek cihaz ve Live doğrulama kontrol listesi

Durum sözlüğü: `PASS` · `FAIL` · `NOT_VERIFIED` · `AWAITING_APPROVAL`. Kullanıcı fiziksel olarak yapmadığı hiçbir madde `PASS` olmaz.

## Faz 2A — Hazırlık (kod/mock; 2026-11-11)

| Madde | Durum | Kanıt |
|---|---|---|
| Cihaz algılama aracı (`scripts/device_check.py`, salt-okunur) | PASS | `tests/test_device_check.py`; bu makinede algılama: 2 monitör, 11 giriş / 14 çıkış ses aygıtı, Tk 9.0 |
| Live yeniden bağlanma mantığı (sahte istemci) | PASS (yalnız mock) | `tests/test_live_reconnect.py`: ağ hatası, kota, desteklenmeyen ayar, `go_away`, kapanış |
| HUD / ViewModel testleri | PASS | `tests/test_hud.py` (+ Live gözlem alanı) |
| Live kullanım gözlem defteri | PASS (yalnız mock/SDK tipleri) | `tests/test_live_usage.py` |

## Faz 2B — Gerçek cihaz / API (kullanıcı katılımı ve onay gerekir)

Komutlar: `python scripts/device_check.py --json` (algılama), `python scripts/device_check.py --tk-smoke` (gizli pencere açılış/kapanış).

| Madde | Durum | Gerekli |
|---|---|---|
| Tk 9.0 görünür HUD açılış/kapanış | NOT_VERIFIED | kullanıcı JARVIS'i açar |
| Çift monitör yerleşimi, DPI | NOT_VERIFIED | kullanıcı gözlemi |
| Gerçek mikrofon ve hoparlör | NOT_VERIFIED | kullanıcı konuşur/dinler |
| Çift alkış, Emergency Stop, onay penceresi | NOT_VERIFIED | kullanıcı |
| `analyze_screen(monitor_N)` | NOT_VERIFIED | kullanıcı + (Gemini çağrısı için) onay |
| Gerçek Gemini Live bağlantısı, model adı doğrulama | AWAITING_APPROVAL | ayrı API onayı |
| Gerçek `usage_metadata` örnekleri | AWAITING_APPROVAL | Live bağlantısı |
| Kümülatif/artımlı semantik, `thoughts_token_count` doluluğu | NOT_VERIFIED | gerçek gözlem |
| BudgetManager'a Live bağlama (S2-03) | BLOCKED | yukarıdaki gözlem; belirsizlikte **bağlanmaz** |

## Güvenlik ve geri alma

- Algılama aracı akış açmaz, kayıt/ekran görüntüsü almaz, ağ kullanmaz; testle doğrulanır (`pa.open` çağrılmaz).
- Live kullanım gözlemi `JARVIS_FEATURE_LIVE_USAGE=0` ile kapanır; bütçe limitlerine dahil değildir.
- Geri alma: ilgili `wp/s2a-*` dalı `git revert`.

- Faz 2B kullanıcı prosedürü: `docs/acceptance/phase2b-test-procedure.md` (HAZIR, ÇALIŞTIRILMADI).
