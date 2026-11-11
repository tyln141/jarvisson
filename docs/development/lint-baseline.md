# Lint ve tip denetimi tabanı (S1-02, 2026-11-11)

Komutlar (Python yolu makineye özgü değildir; kendi venv'inizi verin):

```powershell
pyright --pythonpath <venv-python.exe>
ruff check . --no-cache --statistics
```

| Araç | Yapılandırma | Taban |
|---|---|---|
| Pyright 1.1.414 | `pyrightconfig.json` (basic, Python 3.14, Windows) | **140 hata** |
| Ruff 0.16.7 | `ruff.toml` (E, F, B, S, UP; `backups` dışarıda) | **1182 bulgu** (983 'E501' satır uzunluğu) |

Notlar:
- Önceki Ruff tabanı (233) varsayılan kural setiyle ölçülmüştü; kural seti genişletildiği için sayılar karşılaştırılamaz.
- Eski yapılandırma `typeCheckingMode: off` ve bulunmayan `venv` yoluna baktığı için "0 errors" gösteriyordu; geçerli taban değildir.
- Kaynak kod bu görevde değiştirilmedi; toplu otomatik düzeltme yapılmadı.
