# S1-07 / S1-09 — MCP ve RTK incelemesi (yalnızca ölçüm; hiçbir ayar değişmedi)

Tarih: 2026-11-11. Repo dışı hiçbir yapılandırma, MCP kaydı veya hook değiştirilmedi.

## S1-09 RTK ölçümü (rtk 1.2.0, aynı komut ham ve `rtk` ile)

| Komut | Ham (bayt) | RTK (bayt) | Not |
|---|---:|---:|---|
| `git status` | 283 | 123 | kayıpsız görünüyor |
| `ls -la` | 2161 | 754 | ayrıntı (boyut/tarih) azalıyor |
| `unittest` (hepsi geçti) | 1987 | 301 | başarıda yeterli |
| `git log --stat -n 8` | 5389 | 5467 | kazanç yok |
| `git diff HEAD~3` | 197435 | 33289 | **kayıplı**: 20 hunk'tan yalnızca 9 başlık/hunk satırı kaldı |
| `ruff check .` (1255 bulgu) | 652774 | 69070 | **kayıplı**: kural kodu ve mesaj çoğu bulguda görünmüyor |

Sonuç:
- Büyük çıktıda ciddi küçülme var, ama `diff` ve `ruff` gibi hata ayıklamada gereken komutlarda bilgi **kayboluyor**.
- `rtk gain` yalnızca bu ölçümdeki 4 komutu gösteriyor; gerçek oturum kazancı **ölçülmedi** (hook kurulu değil).
- **Öneri:** global hook kurma. Gerekirse yalnızca `git status`, `ls`, başarılı test özeti gibi güvenli komutlarda elle `rtk` kullan.
  Hook kararı ve `~/.claude/RTK.md` düzeltmesi **kullanıcı onayı** bekliyor (repo dışı).

## S1-07 MCP incelemesi (salt-okunur: `npm view`, `git ls-remote`, `claude mcp list`)

| Sunucu | Şu anki kayıt | Sabitleme önerisi | Mevcut en yeni |
|---|---|---|---|
| playwright | `npx -y @playwright/mcp@latest` | `@playwright/mcp@0.0.85` (+ `--browser msedge`) | 0.0.85 (2026-11-09) |
| context7 | `npx -y @upstash/context7-mcp` (sürümsüz) | `@upstash/context7-mcp@4.6.0` | 4.6.0 (2026-11-09) |
| serena | `uvx --from git+https://github.com/oraios/serena …` (sürümsüz) | `git+https://github.com/oraios/serena@v2.1.0` | v2.1.0 |
| desktop-commander | `npx -y @wonderwhy-er/desktop-commander@latest` | kaldırma önerisi (geniş yetki, yedek işlev) | 0.3.2 |

- Dört sunucu bağlanıyor (✔ Connected). Sabitlenecek sürümler hâlâ en yeni; plan geçerli.
- **Uygulanmadı:** sürüm sabitleme, Desktop Commander kaldırma, Edge ayarı ve mükerrer `context7` eklentisi kararı — hepsi repo dışı ve kullanıcı onayı bekliyor.
- Geri alma notu: eski kayıtlar yukarıdaki tabloda ("Şu anki kayıt") saklıdır.
