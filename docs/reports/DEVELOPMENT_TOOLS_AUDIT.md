# JARVIS — Geliştirme Araçları Denetim Raporu

Tarih: 2026-11-11 · Claude Code 2.1.322 · Yalnızca denetim yapıldı.

**Dokunulmayanlar:** JARVIS kaynak kodu, KMYAI API bağlantısı, Claude Code ayarları (`settings.json`, `~/.claude.json`). Hiçbir şey kurulmadı, silinmedi, yayınlanmadı, hesap veya sistem ayarı değiştirilmedi. Bu denetim sırasında oluşturulan tek yeni dosya bu rapordur (`HANDOFF.md` önceki adımdan kalmadır). Ruff `--no-cache` ile ve `--fix` olmadan çalıştırıldı; `git status` doğrulaması yapıldı.

## Özet Tablosu

| # | Araç | Kurulu | Çalışıyor | Not |
|---|------|--------|-----------|-----|
| 1 | Serena | Hayır | — | `serena`, `uv`, `uvx` yok; MCP kaydı da yok |
| 2a | Pyright (LSP eklentisi) | Eklenti evet, binary hayır | Hayır | `pyright-langserver` PATH'te yok |
| 2b | Ruff | Evet (0.16.7) | Evet | 233 bulgu, 84 dosya biçimlendirme farkı |
| 3 | RTK | Hayır | — | `rtk` komutu yok; hook/ayar izi bulunmadı |
| 4 | Desktop Commander | Yapılandırılmış | Hayır | MCP bağlantısı `CONNECT_TIMEOUT` (30 sn) |
| 5 | Computer Use | Eklenti evet (v1.0.1) | Doğrulanamadı | Bu oturumda araçları görünmedi |
| 6 | Playwright MCP | Evet | Kısmen | Sunucu ayakta, Chrome yok → tarayıcı açılamadı |
| 7 | Context7 | Evet | Hayır | OAuth gerekiyor, başlatılmadı |
| 8 | Superpowers | Evet (7.0.2) | Evet | 16 skill + SessionStart hook |
| 9 | dx | Evet (0.14.27) | Evet | 9 skill; handoff kullanıldı ve çalıştı |

---

## 1. Serena
- **Kurulum:** Yok. `serena`, `uv`, `uvx` PATH'te bulunamadı; `~/.claude.json` içinde yalnızca `desktop-commander` ve `playwright` MCP sunucuları var.
- **Çalışma:** Test edilemedi.
- **Yerel işlemler (kurulursa):** Dil sunucusu üzerinden sembol/bağımlılık indeksi çıkarır, proje altında `.serena/` önbelleği ve hafıza dosyaları yazar.
- **Token etkisi:** Tam dosya okumak yerine sembol düzeyinde okuma yaptığı için büyük kod tabanında azaltır. Ancak MCP araç şemaları her oturumda bağlama eklenir (yaklaşık onlarca araç).
- **Güvenlik/izin:** Proje dizininde dosya yazma yetkisi; düzenleme araçları kapatılabilir (salt-okunur mod). Sürüm sabitlenmeli.
- **JARVIS önerisi:** 105 Python dosyası ve `core/`, `engines/`, `actions/` ayrımı için faydalı. Kurulumdan önce salt-okunur modda ve sürüm sabitleyerek değerlendirin. Şu an Pyright LSP'nin çalışması daha düşük maliyetli bir ilk adımdır.

## 2. Pyright ve Ruff

### Pyright
- **Kurulum:** `pyright-lsp@claude-plugins-official` eklentisi etkin ama `pyright-langserver` yok. LSP çağrısı şu hatayı verdi: `Command 'pyright-langserver' not found`.
- **Çalışma:** Hayır.
- **Mevcut yapılandırma:** `pyrightconfig.json` içinde `typeCheckingMode: "off"` ve `venv/lib/python3.14` yolu var. Sistem Python'u 3.12; `venv` klasörü bu denetimde incelenmedi. Yani kurulsa bile mevcut ayarla tip denetimi yapmaz, yalnızca temel diagnostik/gezinme verir.
- **Token etkisi:** LSP sorguları kısa sonuç döner; `grep` + dosya okumaya göre genelde tasarruf sağlar.
- **Güvenlik:** Yerel süreç, ağ gerekmez. Kurulum `npm i -g pyright` ile yapılır (sistem düzeyi değişiklik, yapılmadı).
- **Öneri:** Kurun, ardından `typeCheckingMode`'u önce `basic` yapıp bulguları ayrı bir görevde ele alın. Yapılandırmadaki `python3.14` yolu doğrulanmalı.

### Ruff 0.16.7
- **Çalışma:** Evet. `ruff check . --exclude backups --no-cache --statistics`: **233 bulgu**, 76'sı `--fix` ile otomatik düzeltilebilir (23 daha "unsafe fix"). `ruff format --check`: **84 dosya yeniden biçimlendirilir, 25 dosya zaten uyumlu.**
- **En sık bulgular:** F401 kullanılmayan import (14), RUF046 gereksiz int cast (10), PIE807 (7), DTZ005 `datetime.now()` saat dilimsiz (5), PLW1510 `subprocess.run` `check=` yok (4), F841 kullanılmayan değişken (4).
- **Dikkat:** Projede `ruff.toml`/`pyproject.toml` yok; varsayılandan geniş bir kural seti çalışıyor gibi görünüyor (DTZ, PLW, FURB, PYI gibi kurallar çıktı). Büyük kısmı üslup bulgusudur; kural seti tanımlanmadan sayılar karşılaştırılamaz.
- **Güvenlik açısından ilgili:** `PLW1510` (subprocess `check` yok) ve `DTZ005/007/011` JARVIS'in shell/hatırlatıcı/takvim kodunda davranış hatası saklayabilir. Bunlar önce incelenmeli.
- **Token etkisi:** Sıfır (yerel çalışır); yalnızca çıktı bağlama girerse maliyet oluşur. `--statistics` veya `--output-format concise` kullanın.
- **Öneri:** Ayrı bir görevde `ruff.toml` ile açık kural seti belirleyin (ör. `E,F,B,S,UP`), `backups/` dizinini hariç tutun, biçimlendirmeyi tek bir ayrı commit'te uygulayın.

## 3. RTK
- **Kurulum:** Yok. `rtk` komutu bulunamadı; `settings.json` içinde RTK hook'u görünmüyor (yalnızca `env`, `enabledPlugins`, `permissions` var).
- **Çalışma:** Terminal komutlarını optimize edip etmediği **doğrulanamadı**; çünkü kurulu değil. Bu bir "çalışmıyor" değil, "yok" sonucudur.
- **Beklenen işlev:** Bash komut çıktılarını sıkıştırıp bağlama daha az token girmesini sağlayan bir proxy/hook.
- **Token etkisi:** Kurulursa çıktı ağırlıklı komutlarda (git, test, ls) azaltma beklenir; ancak sıkıştırılmış çıktı hata ayıklamada ayrıntı kaybettirebilir.
- **Güvenlik:** Bash çağrılarını araya girip yeniden yazan bir PreToolUse hook'u olacağından, izin kurallarıyla etkileşimi kurulum öncesi incelenmeli.
- **Öneri:** Önce ölçün: kurulumdan önce/sonra aynı komutlarla token farkına bakın. Kanıtlanmadan eklemeyin.

## 4. Desktop Commander
- **Kurulum:** `~/.claude.json` içinde `npx -y @wonderwhy-er/desktop-commander@latest` olarak yapılandırılmış.
- **Çalışma:** **Hayır.** Oturum başında bağlantı `CONNECT_TIMEOUT` (30 sn) ile zaman aşımına uğradı. Araçları yüklenmediği için izinli klasörde dosya/terminal testi **yapılamadı**. Olası neden `npx -y ...@latest` ilk çalıştırmadaki paket indirmesidir; bu bir tahmindir, doğrulanmadı.
- **Yerel işlemler (normalde):** Dosya okuma/yazma/arama, terminal süreci başlatma, süreç listeleme.
- **Token etkisi:** Çok sayıda araç şeması bağlama eklenir; Claude Code'un yerleşik Read/Edit/Bash araçlarıyla büyük ölçüde çakışır.
- **Güvenlik:** En geniş yetkili araç: terminal + dosya sistemi. `@latest` sürümü sabitlenmemiş (tedarik zinciri riski). `allowedDirectories` kısıtı ve `blockedCommands` listesi yapılandırılmalı.
- **Öneri:** Yerleşik araçlar aynı işi yapıyor; JARVIS için **gerekli değil**. Kullanılacaksa sürümü sabitleyip yalnızca proje klasörüne izin verin. Yeniden denemek için `claude mcp` ile durumuna bakın veya paketi elle bir kez önceden indirin.

## 5. Computer Use
- **Kurulum:** `computer-use@computer-use-local` v1.0.1 etkin; kaynak `C:\Users\tayla\tools\computer-use` (yerel dizin marketplace'i). `dotnet` mevcut, `dist/`, `native-host/`, `node_modules/` derlenmiş görünüyor.
- **Çalışma:** **Doğrulanamadı.** `permissions.allow` içinde `mcp__plugin_computer-use_computer-use` izni var, ancak bu oturumda araçları görünür değildi (ToolSearch sonuç vermedi). Oturum yeniden başlatılmadan eklenti yüklenmiş olabilir. Pencere listesi/UI Automation testi yapılmadı; ekran görüntüsü ve girdi tetikleyen bir çağrı bilinçli olarak denenmedi.
- **Yerel işlemler (README'ye göre):** Pencere keşfi, ekran görüntüsü, UI Automation metin ağacı, fare/klavye girdisi, uygulama başlatma. İz kayıtları varsayılan olarak **açık** (`COMPUTER_USE_TRACE=1`) ve `<plugin-root>/.artifacts/computer-use-trace/` altına ekran görüntüleri yazıyor.
- **Token etkisi:** Ekran görüntüleri ve UI ağaçları yüksek; en pahalı araç sınıfı.
- **Güvenlik:** Fare/klavye kontrolü olduğundan en riskli araçlardan biri. İzin listesine araç adı genel olarak eklenmiş, yani **eylemler onaysız çalışabilir.** İz klasöründe ekranda görünen hassas içerik (şifre, token) kalıcı kalabilir.
- **Öneri:** `permissions.allow` girdisini kaldırıp her eylemde onay isteyin; iz kayıtlarını kapatın veya düzenli temizleyin. JARVIS'in kendi `engines/` System Engine'i (pencere/monitör) ile işlev çakışması var; ikisini ayrı tutun.

## 6. Playwright MCP
- **Kurulum:** `npx -y @playwright/mcp@latest` olarak yapılandırılmış; MCP sunucusu bağlandı, araçlar yüklendi. Ayrıca Python `playwright` komutu mevcut.
- **Çalışma:** **Kısmen.** `browser_navigate` (yerel `data:` sayfasına) şu hatayla başarısız oldu: `Chromium distribution 'chrome' is not found at C:\Users\tayla\AppData\Local\Google\Chrome\Application\chrome.exe`. Yani sunucu çalışıyor, tarayıcı yok; sayfa otomasyonu doğrulanamadı.
- **Gerekli düzeltme:** `npx playwright install chrome` (sistem düzeyi kurulum, yapılmadı) ya da yapılandırmada mevcut bir tarayıcıyı belirtmek (yapılandırma değişikliği, yapılmadı).
- **Token etkisi:** Erişilebilirlik anlık görüntüleri sayfa boyutuna göre büyür; ekran görüntüsünden ucuzdur.
- **Güvenlik:** Rastgele URL'lere gidebilir, JS çalıştırabilir (`browser_evaluate`, `browser_run_code_unsafe`). Güvenilmeyen sayfalarda istem enjeksiyonu riski. `@latest` sabitlenmemiş.
- **Öneri:** Yalnızca JARVIS'in `hud/`/UI testlerinde yerel sayfalar için kullanın; harici URL'leri izin listesine bağlayın.

## 7. Context7
- **Kurulum:** `context7@context7-marketplace` etkin; uzak HTTP MCP `https://mcp.context7.com/mcp`.
- **Çalışma:** **Hayır, kimlik doğrulama bekliyor.** Yalnızca `authenticate` / `complete_authentication` araçları görünür. OAuth akışını başlatmak bir hesap bağlama işlemi olduğundan ve kapsam dışı olduğundan **başlatmadım**; dokümantasyon getirme testi yapılmadı.
- **Yerel işlemler:** Yok; sorgular uzak sunucuya gider (aranan kütüphane adı ve soru metni dışarı çıkar).
- **Token etkisi:** Döndürülen doküman parçaları bağlama girer; genelde 1–5k token arası, sorguya bağlı. Eski bilgiyle yanlış API yazmayı azaltır.
- **Güvenlik:** Üçüncü taraf hizmete oturum açma; sorgulara kod, anahtar veya kişisel veri koymayın.
- **Öneri:** Faydalı (özellikle PySide/Qt, Open-Meteo, Google API gibi sık değişen kütüphaneler için). Kullanmak isterseniz OAuth'u kendiniz onaylayın; ardından aynı testi yeniden koşturabilirim.

## 8. Superpowers 7.0.2
- **Kurulum/çalışma:** Evet. Oturumda 16 skill listelendi: brainstorming, writing-plans, executing-plans, subagent-driven-development, test-driven-development, systematic-debugging, verification-before-completion, requesting/receiving-code-review, using-git-worktrees, finishing-a-development-branch, dispatching-parallel-agents, writing-skills, using-superpowers, diagnosing-superpowers. Eklenti yüklemesi sonrası `/reload-plugins` çıktısında "1 hook" belirdi.
- **Yerel işlemler:** `SessionStart` hook'u (`startup|clear|compact`) her başlangıç/temizleme/sıkıştırmada çalışıp bağlama `using-superpowers` talimatını enjekte eder (skill dosyası ~3,2 KB). Hook senkron (`async: false`).
- **Token etkisi:** Sabit ek maliyet: her oturumda + her `/compact` sonrası enjeksiyon, skill açıklamaları listesi. Ayrıca `using-superpowers`, "her yanıttan önce skill çağır" der; bu davranış basit sorularda ek tur ve token üretir. `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=40` ile birleşince hook daha sık tetiklenir.
- **Güvenlik:** Hook kod çalıştırır (`run-hook.cmd`). Kaynağı GitHub'dan çekildi; sürüm sabit (7.0.2) ama ileride güncellenebilir.
- **Öneri:** Büyük geliştirme fazlarında (Phase 7+) planlama/doğrulama skill'leri değerli. Basit işlerde yük getirirse proje düzeyinde devre dışı bırakmayı düşünün.

## 9. dx 0.14.27
- **Kurulum/çalışma:** Evet. 9 skill: `gha`, `half-clone`, `handoff`, `hn-summarize`, `private-github-search`, `quarter-clone`, `reddit-fetch`, `review-claudemd`, `version-check`.
- **Doğrulama:** `version-check` bu oturumda çalıştırıldı (`gh` eksikliği nedeniyle GitHub kısmı atlandı). `handoff` çalıştırıldı ve proje köküne `HANDOFF.md` yazdı. İkisi de beklendiği gibi çalıştı.
- **Yerel işlemler:** Dosya yazma (`HANDOFF.md`), shell komutları (npm, curl), bazılarında tarayıcı/Reddit.
- **Token etkisi:** Skill'ler çağrılana kadar yalnızca kısa açıklama bağlamda. `half-clone`/`quarter-clone` bağlamı küçülterek uzun oturumlarda tasarruf sağlar.
- **Güvenlik:** `private-github-search` özel depoları yerel olarak aynalar; `reddit-fetch` tarayıcı oturumu kullanır. İkisi de ancak gerektiğinde çağrılmalı.
- **Öneri:** `handoff` ve `*-clone` JARVIS'in uzun faz çalışmaları için doğrudan faydalı. `gh` kurulumu `version-check` ve `gha` için gerekli.

---

## Önemli Bulgular (öncelik sırasıyla)

1. **`settings.json` içinde KMYAI API belirteci düz metin olarak duruyor** (`ANTHROPIC_AUTH_TOKEN`). Dosyayı bu denetimde okuduğumda değer konsol çıktısına düştü; bu rapora **yazmadım**. Oturum kayıtlarında kalmış olabileceğinden belirteci KMYAI panelinden yenilemenizi öneririm. Ayarlara dokunmadım.
2. **Computer Use için genel izin verilmiş** (`permissions.allow`): fare/klavye eylemleri onaysız çalışabilir. Gözden geçirin.
3. **Desktop Commander ve Playwright `@latest` ile sabitlenmemiş**; her başlangıçta ağdan kod çekiyorlar. Zaman aşımının olası nedeni budur (doğrulanmadı).
4. **Pyright etkin ama çalışmıyor**; yapılandırması da tip denetimini kapatıyor (`typeCheckingMode: off`).
5. Ruff: 233 bulgu; kural seti tanımsız. `subprocess.run` `check=` yok (4) ve saat dilimsiz `datetime` (11) davranış açısından incelenmeli.

## Denetlenemeyen Maddeler (kurulum/onay gerektirir)

| Madde | Engel | Gerekli adım (yapılmadı) |
|-------|-------|--------------------------|
| Serena sembol analizi | Kurulu değil | `uv` + Serena kurulumu |
| Pyright LSP | Binary yok | `npm i -g pyright` |
| RTK doğrulaması | Kurulu değil | RTK kurulumu |
| Desktop Commander testi | Bağlantı zaman aşımı | Yeniden bağlanma / önceden indirme |
| Computer Use testi | Araçlar oturumda yok | Oturumu yeniden başlatma |
| Playwright sayfa testi | Chrome yok | `npx playwright install chrome` |
| Context7 doküman testi | OAuth gerekiyor | Sizin onayınız |

## JARVIS Entegrasyon Önerisi (kısa)

- **Hemen değerli, düşük risk:** Ruff (kural seti tanımlayarak), Pyright (kurulup `basic` modda), dx handoff/clone, Superpowers planlama/doğrulama skill'leri.
- **Ölçülerek eklenecek:** RTK, Serena (token tasarrufu iddiaları ölçülmeli).
- **Gerekmiyor / riskli:** Desktop Commander (yerleşik araçlarla çakışıyor), Computer Use genel izniyle.
- **Koşullu:** Playwright (yalnızca yerel HUD testleri), Context7 (OAuth sonrası).
