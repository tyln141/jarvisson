# Lint ve tip denetimi tabanı

Komutlar (Python yolu makineye özgü değildir; kendi venv'inizi verin):

```powershell
pyright --pythonpath <venv-python.exe>
ruff check . --no-cache --statistics
```

Araçlar: Pyright 1.1.414 (`pyrightconfig.json`, basic, Python 3.14, Windows),
Ruff 0.16.7 (`ruff.toml`: E, F, B, S, UP; `backups`, `reports`, `data`, `örnek hud` dışarıda).

## Sayılar

| Ölçüm noktası | Ruff | Pyright | Not |
|---|---|---|---|
| S1-02 (2026-11-11) | 1182 | 140 | ESKİ; o günkü kapsam (testler dahil değildi). Karşılaştırmada kullanma |
| P0 öncesi (`0291aa1`) | **2041** | **140** | CLAUDE.md'deki geçerli taban; aşılmamalı |
| P2 sonu (2026-11-14) | **2033** | **140** | Gerçek güncel ölçüm; 1808 'E501' satır uzunluğu |

Kural: sayılar **P0 öncesi tabanı (2041 / 140)** aşmamalı. Yeni dosyalar temiz yazılır;
toplu `ruff --fix` yapılmaz. Eski 1182 sayısı, ölçüm kapsamı değiştiği (testler dahil)
için artık geçerli değildir.

## Güncel Ruff dağılımı (P2 sonu)

E501 1808 · E402 33 · S311 33 · S110 26 · S603 22 · UP035 20 · S607 17 · F401 12 ·
diğerleri < 8 her biri. (Tam liste: `ruff check . --no-cache --statistics`.)

## Notlar
- Eski yapılandırma `typeCheckingMode: off` idi ve "0 errors" gösteriyordu; geçerli taban değildir.
- Pyright 140 hatanın dağılımı (P2 sonu): `engines/system/windows.py` 35, `tests/test_live_support.py` 32, `main.py` 28, `tests/test_jobs_cancel.py` 6, `engines/system/monitors.py` 5, `tests/test_creator_engine.py` 5, kalan 29 çeşitli dosyalarda. P0–P2 sayıyı artırmadı.
