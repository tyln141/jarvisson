# Yol haritası entegrasyon notu (Faz 5 → Faz 8)

Dal zinciri (sırayla birbirinden açıldı, hiçbiri merge/push edilmedi):
`wp/phase-5-desktop-control` → `wp/phase-6-developer-engine` → `wp/knowledge-skills` → `wp/memory-system` → `wp/phase-7-l2-grants` → `wp/phase-8-expansion`

## Yeni özellik bayrakları (`core/features.py`, hepsi varsayılan KAPALI)
- `strict_writes`: yazma işlemleri L2 izni olmadan onay ister
- `routines`: L3 onaylı sınırlı rutinler
- `feed_network`: dış RSS/Atom ağı (`http_fetch` gerçek ağda DOĞRULANMADI)
- Otonomi ayarı: `autonomy` (L0/L1/L2; varsayılan L1)

## Yeni modüller
Masaüstü: `engines/desktop/{apps,control,fileguard,checks,workflows}.py` · Geliştirici: `engines/dev/mission.py` ·
Bilgi: `core/knowledge.py`, `core/skill_install.py` · Bellek: `core/memory_migration.py` ·
İzinler: `core/grants.py` · Faz 8: `core/{briefing,routines,feed,providers}.py`, `engines/creator/platforms.py`

## Gerçek makinede ÇALIŞTIRILMADI (NOT VERIFIED)
Uygulama keşfi ve gerçek masaüstü kontrolü, pyautogui girdisi, yeni Tk panelleri (izin/rutin/bellek/beceri raporu),
gerçek ffmpeg dışa aktarımı, http besleme çekme, sürükle-bırak, gerçek Gemini.
Uygulanmadı: Gemini dışındaki sağlayıcılar, YouTube dışındaki gerçek sosyal bağlayıcılar, işletim sistemi düzeyinde
geliştirici yalıtımı, eski JSON bellek yazıcılarının tek kaynağa yakınsaması, besleme/sağlayıcı onayı için Tk widget'ı.

## Doğrulama (bu dalın ucu)
802 test OK · Pyright 140 (taban) · `git diff --check` temiz · sır deseni taraması: 0 dosya.
Ruff: yeni dosyalarda yalnızca E501; sistem Ruff sürümü tabandakinden (0.16.7) farklı olduğundan toplam sayı
doğrudan karşılaştırılamadı (NOT VERIFIED).

## Geri alma
Her faz ayrı dal ve küçük commit'lerdir: `git revert <sha>` veya dalı silmek yeterli; `main` değişmedi.
