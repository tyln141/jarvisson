# JARVIS — Güvenlik ve Geliştirme Ortamı İyileştirme Planı

Tarih: 2026-11-11 · Dayanak: `DEVELOPMENT_TOOLS_AUDIT.md`

**Bu belge yalnızca plandır. Hiçbir ayar, anahtar, kaynak dosya veya izin değiştirilmedi.** İnceleme sırasında yazılan tek dosya bu rapordur. Ruff yalnızca okuma modunda (`--no-cache`, `--fix` yok) çalıştı; `git status` ile doğrulandı. Hiçbir gizli değer rapora, terminale veya çıktıya yazılmadı (yalnızca dosya adı, anahtar adı ve uzunluk/sayı bilgisi kullanıldı).

> Not: Önceki denetimin başında `cat ~/.claude/settings.json` komutunu ben çalıştırdım ve belirteç o çıktıda göründü. Bu, aşağıdaki 1.1 tablosundaki oturum kaydı kopyasının bir nedenidir. Sorumluluk bende; aşağıdaki plan bunu da kapsar.

Kullanıcı mesajı "Raporda: Mevcut durum / Risk seviyesi / …" satırında yarım kaldı. Her madde için şu alanları kullandım: **Mevcut durum · Risk · Öneri · Doğrulama · Geri alma.** Eksik kalan başka bir alan istiyorsanız söyleyin.

Güven işaretleri: **[K]** komutla/dosyadan doğrulandı · **[W]** web aramasına dayanıyor, kurulum öncesi resmi dokümandan doğrulanmalı · **[H]** benim çıkarımım/hipotezim.

---

## Öncelik Özeti

| # | Konu | Risk | Eylem | Önkoşul |
|---|------|------|-------|---------|
| 1 | KMYAI anahtarı 5 dosyada düz metin | **YÜKSEK** | Anahtarı yenile, eskisini iptal et, yeni yerde sakla | Sizin KMYAI panel erişiminiz |
| 2 | Computer Use tüm araçlar için onaysız | **YÜKSEK** | `allow` girdisini kaldır / kademeli liste | Onay |
| 3 | `@latest` MCP sunucuları | **ORTA–YÜKSEK** | Sürüm sabitle, yerel kurulum | Onay |
| 4 | Desktop Commander | **ORTA** (gereksiz) | Devre dışı bırak (önerilen) | Onay |
| 5 | Playwright kapsamı | **ORTA** | `--isolated`, `--browser msedge`, origin sınırı | Onay |
| 6 | Pyright / Ruff yapılandırması | DÜŞÜK | Kur, `basic`, `ruff.toml` | Onay |
| 7 | Serena / RTK | DÜŞÜK–ORTA | Ölçerek, sürüm sabitleyerek | Onay |
| 8 | Ruff'ın kod-risk bulguları (S606, S608, PLW1510, DTZ) | ORTA | İnceleme görevi | Ayrı görev |

Önerilen sıra: **1 → 2 → 4 → 3/5 → 6 → 7 → 8.**

---

## 1. API Güvenliği

### 1.1 Mevcut durum [K]

KMYAI belirteci (`ANTHROPIC_AUTH_TOKEN`, uzunluk 55) şu yerlerde bulunuyor:

| Konum | Ne | Not |
|-------|----|-----|
| `~\.claude\settings.json` | `env.ANTHROPIC_AUTH_TOKEN` | Asıl kaynak. Düz metin. Alt süreçlere (hook, Bash, MCP) geçer. |
| `~\.claude\settings.json.backup-20261110-203127` | Yedek kopya | Yedek, aktif yapılandırmadan bağımsız yaşıyor. |
| `~\.claude\history.jsonl` | İstem geçmişi | Anahtar bir istemde yazılmış/yapıştırılmış olmalı [H]. |
| `~\.claude\projects\…jarvis\2bd8c641-….jsonl` | Bu projenin oturum kaydı | Önceki denetimdeki `cat` çıktısı. |
| `~\.claude\projects\C--WINDOWS-System32\39ee1a8e-….jsonl` | System32'de açılmış başka oturum | Büyük olasılıkla ilk kurulum oturumu [H]. |

Temiz olanlar [K]:
- Proje dizininde (`OneDrive\Desktop\jarvis`) anahtar öneki yok.
- Git geçmişinde (`git log --all -S`) 0 eşleşme.
- `~\.claude.json` ve `settings.local.json` içinde gizli değer yok (ilki MCP tanımları için yalnızca `command/args` içeriyor; `env` anahtarları boş).
- `~/.claude` OneDrive içinde değil; yani bu dosyalar bulutta senkronize edilmiyor. (Yerel yedekleme/disk imajı bu garantiyi vermez.)
- Başka bilinen anahtar kalıbı (`sk-ant-…`, `ghp_…`) bulunmadı.

JARVIS'in kendi gizli saklaması [K]:
- `core/secure_storage.py`: Windows DPAPI ile şifreli, `%APPDATA%\JARVIS\secrets.json`. `app_config.py` önce ortam değişkenine, sonra DPAPI deposuna bakıyor.
- `config/api_keys.json` `.gitignore`'da ve şu an yok; yalnızca `api_keys.example.json` var.
- **Dikkat:** Proje klasörü OneDrive içinde. `config/api_keys.json` bir gün oluşturulursa git'e girmez ama **OneDrive'a yüklenir.** Anahtarların bu dosyada tutulmaması gerekir; DPAPI yolu doğru olandır.
- `engines/system/files.py` (`DENIED_NAMES`) ve `actions/project_tools.py` zaten `.env`, `api_keys.json` vb. dosyaları engelliyor; iyi. Ancak bu koruma yalnızca JARVIS'in kendi araçları için geçerli, Claude Code'un Read aracı veya Computer Use için değil.

**Risk: YÜKSEK.** Anahtar 5 yerde okunabilir durumda, bir kısmı sohbet kaydı gibi kopyalanıp paylaşılabilecek dosyalar.

### 1.2 Anahtarın yenilenmesi gerekiyor

Yenileme **gerekli.** Gerekçe: anahtar oturum kayıtlarına girdi ve yedek dosyada duruyor; kimin okuyabileceğini kontrol edemiyoruz. Eski anahtarı **iptal etmek**, kayıtlardaki kopyaları zararsız kılan asıl önlemdir; kayıtları temizlemek ikincil.

### 1.3 Güvenli yapılandırma adımları (sizin yapacağınız / onayınızla yapılacak)

1. **KMYAI panelinde** yeni anahtar üretin; eskisini hemen iptal edin. (Bu adımı yalnızca siz yapabilirsiniz. Yeni anahtarı bana yapıştırmayın; sohbete girerse aynı sorun tekrarlar.)
2. **Saklama yeri seçimi** (iki seçenek, biri seçilmeli):

   | Seçenek | Nasıl | Artı | Eksi |
   |---------|-------|------|------|
   | **A. Kullanıcı ortam değişkeni** | PowerShell'de kendiniz: `[Environment]::SetEnvironmentVariable("ANTHROPIC_AUTH_TOKEN","<yeni>","User")`, ardından `settings.json` içindeki `env.ANTHROPIC_AUTH_TOKEN` satırı silinir | Basit; dosyada, yedekte, kayıtta görünmez [W] | Kayıt defteri (HKCU) düz metin; aynı kullanıcıdaki her süreç okur |
   | **B. `apiKeyHelper` + DPAPI** | `settings.json`'a `"apiKeyHelper": "powershell -NoProfile -File C:\\…\\get-kmy-key.ps1"`; betik DPAPI ile şifreli dosyadan yalnızca anahtarı yazdırır | Anahtar diskte şifreli; sızdırma yüzeyi küçük [W] | Betik gerekir; **yalnızca anahtarı yazdırmalı** (banner/log olursa v2.1.227+ hata verir) [W]; yardımcı hem `x-api-key` hem `Authorization: Bearer` gönderir, KMYAI'nin bunu kabul ettiği **doğrulanmadı** [H] |

   Önerim: **A ile başlayın**, çalıştığını görün; ihtiyaç varsa B'ye geçin. İkisinde de `ANTHROPIC_AUTH_TOKEN` `settings.json`'dan kalkmalı, aksi halde iki kopya olur. Not: `env` ortam değişkenine göre öncelik sırası **kurulumdan önce küçük bir testle doğrulanmalı** [H].
3. **Eski kopyaları temizleyin** (anahtar iptal edildikten sonra):
   - `settings.json.backup-20261110-203127` silinir.
   - `history.jsonl` ve iki oturum kaydında eski anahtar dizesi değiştirilir. Yöntem: tüm Claude Code oturumları kapalıyken, anahtarı **çıktıya yazdırmayan** küçük bir betikle (dosya içinde dizeyi `[REVOKED]` ile değiştirir, yalnızca sayaç yazar). Önce dosya yedeği alın. İptal yapıldığı için bu adım zorunlu değil, "temizlik".
4. **Tekrarı önleyin:**
   - Yapılandırma dosyalarını sohbette `cat` etmeyin; gerekirse anahtar adlarını listeleyen komut kullanılsın (bu raporda yapılan yöntem).
   - İsteğe bağlı: `permissions.deny` içine `Read(...settings*.json)` benzeri kural. Sözdizimi sürüme bağlı olduğundan `/permissions` ile doğrulanmalı [H].
   - Yeni anahtarı **hiçbir istemde** yazmayın.

### 1.4 Doğrulama / geri alma
- Doğrulama: yeni oturumda tek bir basit istem; ardından `rg -l -F "<eski önek>" ~/.claude` (yalnızca dosya adı) → yalnızca bilinçli bırakılanlar çıkmalı.
- Geri alma: eski anahtar iptal olduğundan geri dönüş yok; KMYAI'den yeni anahtar üretmek yeterli. `settings.json` değişikliği öncesi yedek alınır (ve yedek de **anahtarsız** kopya olmalı).

---

## 2. Computer Use Güvenliği

### 2.1 Mevcut durum [K]
- `settings.json` → `permissions.allow: ["mcp__plugin_computer-use_computer-use"]`. Sunucu adı düzeyinde izin: **sunucunun tüm araçları onaysız çalışır.** `permissions.deny` yok, `defaultMode` yok.
- İzin kullanıcı düzeyinde olduğundan **her projede** geçerli.
- Eklenti yerel dizinden geliyor: `C:\Users\tayla\tools\computer-use` (git deposu, `node_modules` + C# `native-host` derlenmiş). İzleme (trace) varsayılan **açık** (`COMPUTER_USE_TRACE=1`): her eylem için `request/response/evidence.json` ve ekran görüntüleri `<plugin-root>/.artifacts/computer-use-trace/…` altına yazılıyor. Şu an izleme dizini bulunamadı (henüz araç kullanılmamış).
- Bu oturumda araçlar görünmedi, bu yüzden aşağıdaki araç adları **SKILL.md'den** alındı, canlı doğrulanmadı [H]. Oturum yeniden başlatıldıktan sonra `/mcp` ile karşılaştırın.
- Eklentinin kendi `launch_app` politika kancası (`policy-hook.ts`) var ve `approvalRequest` üretebiliyor; fakat SKILL.md "annotation'ları güvenlik sınırı sayma" diyor. Yani sınır sizin izin kurallarınızdır.

### 2.2 Yetenek bazlı değerlendirme

| Yetenek | Araçlar | Risk | Gerekçe |
|---------|---------|------|---------|
| **Keşif** (salt okunur) | `list_apps`, `list_windows`, `get_window` | Düşük | Açık uygulama/pencere başlıkları sızar (başlıklarda belge/e-posta adı olabilir) |
| **Ekran görüntüsü + UI metni** | `get_window_state` | **Yüksek (gizlilik)** | Windows.Graphics.Capture ile **örtülü/arkadaki pencereleri de** yakalar; şifre yöneticisi, banka, mesajlaşma penceresi görüntüye girebilir. UIA metin ağacı ekrandaki tüm metni verir. Görüntüler ayrıca izleme dizinine yazılır ve model bağlamına gider (token maliyeti en yüksek araç). |
| **Fare** | `click`, `drag`, `scroll`, `click_element`, `perform_secondary_action` | **Yüksek** | Herhangi bir uygulamada kullanıcı adına eylem (gönder, sil, satın al) |
| **Klavye** | `press_key`, `type_text`, `set_value` | **Yüksek** | Kısayollar (Win+R, Alt+F4), komut penceresine yazma, form doldurma |
| **Uygulama başlatma / odak** | `launch_app`, `activate_window` | Orta–Yüksek | Rastgele `.exe` başlatma (yol verilebiliyor); odak çalma |
| **Dosya iletişim kutusu** | `select_file_in_dialog`, `select_folder_in_dialog`, `set_save_path_in_dialog` | Orta–Yüksek | Eklentinin doğrudan "dosya aracı" yok; dosya erişimi bu diyalog araçları ve genel UI üzerinden dolaylı. Yol seçimi/kaydetme konumu değiştirilebilir. |
| **Yaşam döngüsü** | `end_turn` | Düşük | Oturumu kapatır |

Gereksiz izin: sunucu geneli `allow` — yani fare, klavye, başlatma ve diyalog araçlarının hepsinin onaysız verilmesi. Bunlardan hiçbiri otomatik çalışmak zorunda değil; JARVIS'in kendi `engines/system` (monitör/pencere/sandboxed dosya) katmanı zaten ayrı bir kontrollü yola sahip.

### 2.3 Önerilen izin modeli (UYGULANMADI)

**Seviye A — en az iş, en güvenli:** `permissions.allow` içindeki `mcp__plugin_computer-use_computer-use` satırını kaldırın. Her çağrı onay ister. Çoğu kullanım için yeterli.

**Seviye B — en az yetki, kademeli** (onay alışkanlığı yorgunluğunu azaltmak için). Araç adları sunucu adı `plugin_computer-use_computer-use` ile birleşir; sözdizimini `/permissions` ile doğrulayın [H]:

```jsonc
{
  "permissions": {
    "allow": [
      // salt okunur keşif + yaşam döngüsü
      "mcp__plugin_computer-use_computer-use__list_apps",
      "mcp__plugin_computer-use_computer-use__list_windows",
      "mcp__plugin_computer-use_computer-use__get_window",
      "mcp__plugin_computer-use_computer-use__end_turn"
    ],
    "ask": [
      // gizlilik: ekran görüntüsü/UI metni
      "mcp__plugin_computer-use_computer-use__get_window_state",
      // girdi ve başlatma: her seferinde onay
      "mcp__plugin_computer-use_computer-use__launch_app",
      "mcp__plugin_computer-use_computer-use__activate_window",
      "mcp__plugin_computer-use_computer-use__click",
      "mcp__plugin_computer-use_computer-use__click_element",
      "mcp__plugin_computer-use_computer-use__drag",
      "mcp__plugin_computer-use_computer-use__scroll",
      "mcp__plugin_computer-use_computer-use__press_key",
      "mcp__plugin_computer-use_computer-use__type_text",
      "mcp__plugin_computer-use_computer-use__set_value",
      "mcp__plugin_computer-use_computer-use__perform_secondary_action",
      "mcp__plugin_computer-use_computer-use__select_file_in_dialog",
      "mcp__plugin_computer-use_computer-use__select_folder_in_dialog",
      "mcp__plugin_computer-use_computer-use__set_save_path_in_dialog"
    ]
  }
}
```

Ek önlemler:
- **İzleme:** `COMPUTER_USE_TRACE=0` ya da `COMPUTER_USE_TRACE_DIR` ile erişimi kısıtlı bir dizin; düzenli temizleme. Ekran görüntüleri gizli içerik taşıyabilir.
- **Kapsam:** izni kullanıcı düzeyinden **proje düzeyine** (`.claude/settings.local.json`) taşıyın veya yalnızca ihtiyaç anında etkinleştirin (`/plugin disable computer-use` varsayılan).
- **Kaynak bütünlüğü:** yerel deponun `git rev-parse HEAD` değerini kaydedin; `node_modules` ve C# host kodu sizin kontrolünüzde olduğu için güncellemeleri elle ve inceleyerek alın.
- Hassas pencereler (şifre yöneticisi, KMYAI paneli, banka) açıkken Computer Use kullanmayın.

### 2.4 Doğrulama / geri alma
- Doğrulama: yeni oturumda `list_apps` sessiz çalışmalı, `click` onay istemeli.
- Geri alma: eski `allow` satırı yedekten geri konur.

---

## 3. Python Geliştirme Araçları

### 3.1 Pyright

**Mevcut durum [K]:** `pyright-lsp` eklentisi etkin ama `pyright-langserver` PATH'te yok → LSP çağrıları hata veriyor. `pyrightconfig.json`: `typeCheckingMode: "off"`, `venv: "venv"`, `extraPaths: venv/lib/python3.14/site-packages`. Gözlemler:
- `venv/` klasörü bu makinede **yok** (gitignored); `BASLAT_JARVIS.bat` ilk çalıştırmada `py -3 -m venv venv` ile oluşturuyor ve `py -0` varsayılan olarak **3.14.7** gösteriyor. Yani yapılandırmadaki `python3.14` yolu başlatıcıyla **tutarlı**; fakat PATH'teki `python` 3.12.8. Pyright'a hangi yorumlayıcıyı kullanacağı açıkça verilmeli.
- `extraPaths` Linux tarzı yol (`lib/python3.14/site-packages`); Windows venv'de yol `Lib\site-packages`. Bu satır işe yaramaz; `venvPath/venv` zaten yeterli.
- Dört `report*` ayarı `none`; `typeCheckingMode: off` ile birlikte hemen hiçbir tanı üretilmiyor.

**Risk: DÜŞÜK** (kullanılamıyor, zararı yok; ama tanı faydası da yok).

**Öneri (UYGULANMADI):**
1. Kurulum: `npm install -g pyright` (Node 24.18 mevcut; npm'de sürüm 1.1.414 görünüyor [K]). `pyright-langserver` bu paketle gelir [W]. Kurulum sistem düzeyi bir değişiklik; onayınızla. Sürüm numarasını kurulum anında kaydedin.
2. `pyrightconfig.json` önerisi (kullanıcı onayı sonrası ayrı görevde):
   ```json
   {
     "typeCheckingMode": "basic",
     "pythonVersion": "3.14",
     "venvPath": ".",
     "venv": "venv",
     "include": ["core", "engines", "actions", "tools", "hud", "live", "tests", "main.py", "ui.py", "app_config.py"],
     "exclude": ["backups", "**/__pycache__", "venv"],
     "reportMissingImports": "warning",
     "reportMissingModuleSource": "none"
   }
   ```
   `venv` oluşmadan `reportMissingImports` çok gürültü üretir; önce venv'i kurun. Şimdilik kaldırılan `reportAttributeAccessIssue/ArgumentType/OptionalMemberAccess: none` satırlarını **ilk geçişte tutmak** makul; sonra tek tek açın.
3. Doğrulama: `pyright --version`, `pyright core/policy.py`, sonra LSP `documentSymbol` çağrısı.
4. Geri alma: `npm uninstall -g pyright`; `pyrightconfig.json` git ile geri alınır.

### 3.2 Serena — Windows kurulumu [W]

- **Önkoşul:** `uv` (yok, `uvx` yok). `winget` mevcut [K]: `winget install --id=astral-sh.uv -e`.
- **Kayıt komutu** (proje kökünden; PowerShell'de `$PWD`): `claude mcp add serena -- uvx --from git+https://github.com/oraios/serena serena start-mcp-server --context ide-assistant --project "$PWD"`. PyPI paketi olarak `uvx serena-agent` seçeneği de listeleniyor (v1.5.3 bir kaynakta) [W]; resmi dokümandan hangisinin güncel olduğu teyit edilmeli.
- **Güvenlik notları:**
  - `git+https://…serena` **etiket/commit'e sabitlenmemiş** haliyle `@latest` ile aynı risk; `…serena@<etiket>` biçiminde sabitleyin.
  - `claude mcp add` **`~/.claude.json` dosyasını değiştirir** (Claude Code yapılandırması). Sizin onayınız olmadan yapılmamalı.
  - Proje klasörü OneDrive'da: Serena'nın `.serena/` önbelleği senkronize olur ve git'e girer. `.serena/` `.gitignore`'a eklenmeli.
  - Düzenleme araçları kapalı/salt-okunur çalıştırma seçeneği için resmi dokümana bakın; adını burada tahmin etmiyorum [H].
- **Değerlendirme:** önce Pyright LSP çalışsın; Serena'nın katkısı (sembol düzeyinde okuma) 105 dosyalık projede orta düzeyde. Kurulum sonrası aynı üç soru ile token ölçümü yapın.

### 3.3 RTK — Windows kurulumu [W]

- **Kaynak:** `rtk-ai/rtk` (resmî). Winget: `winget install rtk-ai.rtk`; veya Windows ikili zip (`rtk-x86_64-pc-windows-msvc.zip`). Hook yerel ikili komutudur (`rtk hook claude`, v0.37.2+); Bash/jq gerekmez. Eski kaynaklar/çatallar (ör. `lqlee/rtk-rust-token-killer`) "Windows sınırlı" diyor; güncel resmi dokümanla çelişiyor, **resmî depoyu esas alın.**
- **Uyarı:** adı benzer başka bir `rtk` projesi olabilir; `cargo install rtk` yerine yalnızca resmî git URL'si veya winget kullanılmalı (cargo zaten yok [K]).
- **Etkisi:** `rtk init -g` komutu **`~/.claude/settings.json` içine kanca (hook) yazar** → Claude Code ayarı değişikliği, açık onay gerekir. Yedek alın.
- **Güvenlik:** kanca her Bash komutunu yeniden yazar. Test: izin kuralları (özellikle ileride eklenecek `deny` kuralları) yeniden yazılmış komutta da çalışıyor mu? `deny Bash(git push:*)` gibi bir kuralla deneyin [H].
- **Ölçüm:** kurulumdan önce/sonra aynı 5 komutla (`git status`, `git log`, `ruff check`, `pytest -q`, `ls -R`) çıktı karakteri ve `rtk gain`.
- **Karar ölçütü:** %30'dan az tasarruf veya hata ayıklamada ayrıntı kaybı gözlenirse kurmayın.

### 3.4 Desktop Commander zaman aşımı — olası nedenler

Kanıtlar [K]: yapılandırma `npx -y @wonderwhy-er/desktop-commander@latest`; **npx önbelleğinde yok** (Playwright MCP var); paket 311 dosya / 4,3 MB, çok sayıda bağımlılık (`sharp` yerel ikili, `mqtt`, `exceljs`, `md-to-pdf`, `@tiptap/*` … — bağımlılık listesinin tamamını görmedim); `postinstall` betiği `node dist/track-installation.js && node dist/npm-scripts/verify-ripgrep.js || node -e "process.exit(0)"` (ağ erişimi + hataları sessizce yutuyor); npm kayıt defteri erişimi hızlı (1,5 sn) ve proxy yok; sürüm 0.3.2 **dün** yayımlandı (2026-11-10); `MCP_TIMEOUT` ayarlı değil (harness 30 sn raporluyor).

| # | Olası neden | Kanıt gücü |
|---|-------------|------------|
| 1 | Her bağlanışta `@latest` çözümü + ilk indirme + bağımlılık kurulumu 30 sn'yi aşıyor | **Güçlü** [H]: önbellekte yok, ağır bağımlılıklar |
| 2 | Yeni sürüm yayımlanınca önbellek geçersiz kalıyor, indirme tekrarlanıyor | Orta [H] |
| 3 | `postinstall` betiği (telemetri/ripgrep doğrulama) ağda bekliyor | Orta [H] |
| 4 | Antivirüs/OneDrive taraması çok sayıda küçük dosyayı yavaşlatıyor | Zayıf [H] |
| 5 | Windows'ta `npx` için `cmd /c` sarmalayıcı eksikliği | **Büyük olasılıkla değil** [K]: aynı biçimdeki Playwright bağlandı |
| 6 | Ağ/kayıt defteri | **Değil** [K]: 1,5 sn, proxy yok |

**Doğrulama planı (UYGULANMADI):** DC'yi önceden ayrı bir dizine kurup (`npm install --prefix <araç dizini> --save-exact @wonderwhy-er/desktop-commander@0.3.2`), `node …/dist/index.js` ile çalıştırmak; süreyi ölçmek. Önbellek ısındığında bağlanıyorsa neden 1–2'dir. Not: `--ignore-scripts` telemetri `postinstall`'ını atlar ama `ripgrep` doğrulamasını da atlayabilir (arama aracı etkilenebilir). Önerim zaten DC'yi kaldırmak (bkz. 4.3).

### 3.5 Ruff'ın 233 bulgusu — kategoriler [K]

Kural seti yapılandırılmamış (`ruff.toml` yok), `backups/` hariç. **Hiçbir düzeltme uygulanmadı.**

| Kategori | Sayı | Kurallar | Risk | Aksiyon |
|----------|------|----------|------|---------|
| Stil / sadeleştirme | 190 | PIE807/810, SIM102/103/115/117, FURB167, C408, ISC004, RUF046/034/100, F541 | Düşük | Güvenli otomatik düzeltme sonrası tek commit |
| Kullanılmayan kod | 18 | F401 (14), F841 (4) | Düşük–Orta | F401 güvenli; F841 elle (yan etkili atama olabilir) |
| Tür/ek açıklama | 10 | RUF013 (2), RUF012 (2), PYI041 (4), UP037 (2) | Düşük | RUF012: sınıf düzeyi değişebilir listeler gerçek hata kaynağı olabilir, elle bakın |
| Saat dilimi | 11 | DTZ005 (5), DTZ011 (3), DTZ007 (3) | **Orta** | Hatırlatıcı/takvim/saat mantığında zaman dilimi hatası; Ankara/yerel saat tutarlılığı için elle inceleme |
| `subprocess.run` `check=` yok | 4 | PLW1510 | **Orta** | Hata kodu sessizce yutuluyor olabilir |

Dağılım: `actions` 87 · kök (main/ui/app_config…) 55 · `tests` 27 · `core` 26 · `engines` 26 · `tools` 6 · `hud` 5 · `live` 1. En çok: `ui.py` 28, `main.py` 25, `actions/health.py` 17, `actions/screen_vision.py` 14.
Otomatik düzeltilebilir (safe): **76**; 23 tane daha "unsafe fix" gerektirir. Biçimlendirme (`ruff format`): **84 dosya** değişir → git farkı gürültüsü; ayrı, tek bir commit olmalı.

**Güvenlik kuralları (`--select S`, varsayılanda kapalı; 104 bulgu):** [K] sayılar; yorumlar [H] çünkü satırları inceleyip anlamlandırmadım.

| Kural | Sayı | Yerler | Değerlendirme |
|-------|------|--------|---------------|
| S311 `random` | 33 | hepsi kök dizin | Büyük olasılıkla arayüz/animasyon, kriptografik değil → düşük |
| S110 `try/except: pass` | 20 | çoğu `actions/` | Hata yutma; denetim kaydını (`core/audit`) atlayabilir → orta |
| S603 / S607 `subprocess` kısmi yol | 30 | çoğu `actions/` | Kabuk/uygulama açma araçlarında beklenir; girdi doğrulaması `core/policy` ile sağlanmalı → orta |
| **S606** `os.startfile` tarzı | 5 | `actions/media.py:65`, `open_app.py:137,159,175`, `whatsapp.py:196` | Kullanıcı/model kaynaklı yol/URL doğrulanıyor mu? **İncelenmeli** |
| **S608** SQL ifadesi | 4 | `core/jobs.py:102,130`, `core/memory_store.py:115`, `core/models.py:57` | Dize birleştirme ile SQL ise enjeksiyon riski; parametreli sorgu mu **İncelenmeli** |
| S324 zayıf hash | 1 | `engines/dev/debug_loop.py:36` | Büyük olasılıkla kimlik/önbellek anahtarı → düşük |
| S105 sabit parola | 1 | `engines/creator/youtube.py:22` | **Yanlış pozitif** [K]: satır `TOKEN_URL = "…"` (URL sabiti) |
| S310/S314 | 2 | yalnızca `tests/` | Düşük |

**Öneri (ayrı görev):** `ruff.toml` — `select = ["E","F","W","B","UP","S","DTZ","PLW"]`, `exclude = ["backups"]`, `per-file-ignores = {"tests/*" = ["S101","S310","S314"]}`; önce **sadece** S606, S608, PLW1510, DTZ bulgularını elle inceleyin, sonra güvenli otomatik düzeltmeleri tek commit'te, biçimlendirmeyi ayrı commit'te uygulayın. Yedek olarak git zaten var; yine de uygulamadan önce `git stash`/dal kullanın.

---

## 4. MCP Güvenliği

### 4.1 `@latest` riskleri

1. **Her başlangıçta denetlenmemiş kod:** paket ve geçişli bağımlılıkları kullanıcı yetkisiyle çalışır (Desktop Commander: terminal + dosya sistemi).
2. **Tedarik zinciri:** yayıncı hesabı ele geçirilirse veya bağımlılık zehirlenirse yeni sürüm bir sonraki başlangıçta kendiliğinden çalışır; `postinstall` betikleri de çalışır (DC'de var).
3. **Tekrarlanamazlık:** bugün çalışan, yarın kırılabilir. Gözlem: Playwright MCP `0.0.85` sürümü **alfa** Playwright (`1.66.0-alpha-2026-11-09`) bağımlılığına bağlı; DC 0.3.2 bir gün önce çıktı.
4. **Gecikme/zaman aşımı:** yukarıda gözlenen bağlantı zaman aşımı.
5. **Telemetri:** DC `track-installation` ve isteğe bağlı telemetri (kapatma: `telemetryEnabled: false`) [W].
6. Sürüm-bazlı "bir gün bekle" kuralı (dx:version-check mantığı) `@latest` ile mümkün değil.

### 4.2 Sürüm sabitleme stratejisi (UYGULANMADI)

Üç kademe; önerim **Kademe 2**:

| Kademe | Yöntem | Artı | Eksi |
|--------|--------|------|------|
| 1 | `args`'ta tam sürüm: `@wonderwhy-er/desktop-commander@0.3.2`, `@playwright/mcp@0.0.85` | Tek satır | Geçişli bağımlılıklar `^` aralıklı, hâlâ kayabilir; ilk indirme yavaşlığı sürer |
| **2** | Ayrı dizinde yerel kurulum: `npm install --prefix C:\Users\tayla\tools\mcp --save-exact <paket>@<sürüm>`; lockfile saklanır; MCP komutu `node …\node_modules\…\dist\index.js` (veya paket `bin`'i) | Yeniden üretilebilir; **başlangıç anında ağ yok** (zaman aşımı çözülür); `npm audit` / `npm audit signatures` çalıştırılabilir | Güncellemeyi elle yaparsınız (güvenlik avantajı) |
| 3 | Kademe 2 + `--ignore-scripts` + kapalı ağ/konteyner | En sıkı | Bazı paketler çalışmayabilir |

Sürüm seçimi: en yeni sürümler (DC 0.3.2: 2026-11-10; Playwright MCP 0.0.85: 2026-11-09) 1–2 gün yaşında. "Bir gün geride kal" ilkesiyle bir önceki sürüm (DC `0.3.1`) veya birkaç gün bekleyip güncel olan seçilebilir. Playwright MCP 0.0.x aşamasında; küçük sürümler arası kırıcı değişiklik beklenir → sabitleme özellikle değerli.
Güncelleme prosedürü: aylık veya güvenlik duyurusunda; changelog oku → yeni dizinde kur → test → eskiyi sakla → geçiş.
Geri alma: `~/.claude.json` içindeki iki `args` girdisi yedekten geri konur. (Bu dosyayı değiştirmek **onay** ister; şu an dokunulmadı.)

### 4.3 Gereksiz izinler ve güvenli kapsam, araç araç

| Araç | Gereksiz/aşırı yetki | Önerilen kapsam |
|------|----------------------|-----------------|
| **Desktop Commander** | Terminal çalıştırma + tüm dosya sistemi; `allowedDirectories` **boşsa tüm diske erişim** ve **yalnızca dosya işlemlerini kısıtlar, terminal komutlarını kısıtlamaz** [W]; `set_config_value` ile model kendi kısıtlarını değiştirebilir [W]; yerel çağrı geçmişi tutar | **Önerilen: kaldır/devre dışı bırak.** Yerleşik Read/Edit/Bash araçları aynı işi izin sistemiyle yapıyor. Kullanılacaksa: sürüm sabit, `allowedDirectories=[proje]`, `blockedCommands` doldur, `telemetryEnabled=false`, `deny mcp__desktop-commander__set_config_value`, yapılandırmayı **ayrı sohbette** değiştir |
| **Playwright MCP** | `browser_run_code_unsafe` ve `browser_evaluate` (serbest JS), `browser_file_upload`, kalıcı tarayıcı profili (çerez/oturumlar), tüm kaynaklara erişim (varsayılan) | `--isolated` (profil bellekte); `--browser msedge` (Windows'ta Edge zaten var → Chrome indirme gerekmez, önceki hatanın giderimi); `--blocked-origins`/`--allowed-origins` (dokümana göre **güvenlik sınırı değil**, ek katman) [W]; `--allow-unrestricted-file-access` ve ek `--caps` (vision/pdf/devtools/network/storage/config) **verme**; izin: `deny …browser_run_code_unsafe`, `ask …browser_evaluate`, `ask …browser_file_upload`; yalnızca yerel/test sayfaları |
| **Computer Use** | Bkz. 2 | Seviye A/B |
| **Context7** | Uzak HTTP; OAuth hesabı; sorgular dışarı gider | Sorguya kod/anahtar koymayın; OAuth'u siz onaylayın; kullanmadığınız oturumlarda devre dışı |
| **Serena** (kurulursa) | Dosya yazma, dil sunucusu, yerel dashboard | Salt-okunur/düzenleme araçları kapalı; sürüm sabit; `.serena/` ignore |
| **RTK** (kurulursa) | Bash komutlarını yeniden yazan kanca | Resmî ikili; sürüm sabit; deny kurallarıyla etkileşimi test et |
| **Superpowers 7.0.2** | SessionStart kancası | **İncelendi [K]:** `hooks/session-start` yerel, ağ/yazma çağrısı yok; yalnızca `using-superpowers/SKILL.md` içeriğini JSON olarak yazar. Risk düşük. Güncellemeleri sabit sürümle alın |
| **dx 0.14.27** | Skill'ler shell/curl/tarayıcı kullanır | Çağrılana kadar pasif; `private-github-search` yalnızca gerektiğinde |
| **Pyright LSP** | Yerel süreç | Ağ gerekmez; sürüm sabit |

Genel öneri: `permissions.deny` tabanı — örnek [H], sözdizimi `/permissions` ile doğrulanmalı:

```jsonc
{
  "permissions": {
    "deny": [
      "Read(./config/api_keys.json)",
      "Read(**/.env)",
      "mcp__playwright__browser_run_code_unsafe"
    ]
  }
}
```

---

## 5. Uygulama Sırası ve Onay Listesi

Her adım ayrı onayla; adım başına yedek + doğrulama + geri alma.

| Aşama | Adım | Dokunulan şey | Sizin onayınız gereken |
|-------|------|---------------|------------------------|
| 0 | KMYAI'de yeni anahtar üret, eskiyi iptal et | Dış hesap | Siz yaparsınız |
| 1 | Anahtarı ortam değişkenine taşı, `settings.json`'dan sil, yedeği sil | `~/.claude/settings.json` | Evet |
| 2 | Computer Use `allow` satırını kaldır / Seviye B | `settings.json` | Evet |
| 3 | Desktop Commander'ı devre dışı bırak (veya sabitle) | `~/.claude.json` | Evet |
| 4 | Playwright: sürüm + `--isolated --browser msedge` | `~/.claude.json` | Evet |
| 5 | Pyright kur + `pyrightconfig.json` | npm global + proje dosyası | Evet |
| 6 | `ruff.toml` + S606/S608/PLW1510/DTZ incelemesi → sonra güvenli düzeltmeler ve format | Proje kaynağı | Ayrı görev |
| 7 | Serena, RTK (ölçüm sonrası) | `~/.claude.json`, `settings.json` | Evet |
| 8 | Context7 OAuth (isteğe bağlı) | Dış hesap | Siz onaylarsınız |

## 6. Bu Planın Sınırları

- Computer Use araç adları ve izin kuralı sözdizimi **canlı doğrulanmadı** (araçlar oturumda görünmedi).
- Serena'nın salt-okunur modunun adı, `apiKeyHelper`'ın KMYAI ile uyumu, `env` öncelik sırası ve RTK `deny` etkileşimi **test edilmedi**.
- Ruff S-kuralı bulgularını (S606, S608 vb.) kodda tek tek incelemedim; yalnızca konumlarını çıkardım.
- DC zaman aşımı nedeni bir **hipotezdir**; ön kurulumla süre ölçülene kadar kesin değildir.
- Web kaynaklı bilgiler (apiKeyHelper, RTK, Serena kurulumu) kurulum öncesi resmi dokümanla yeniden teyit edilmeli.

## Kaynaklar

- Claude Code: [LLM gateway bağlantısı](https://code.claude.com/docs/en/llm-gateway-connect), [Kimlik doğrulama](https://code.claude.com/docs/en/authentication), [Ortam değişkenleri](https://code.claude.com/docs/en/env-vars)
- RTK: [rtk-ai/rtk](https://github.com/rtk-ai/rtk), [Kurulum belgeleri](https://www.rtk-ai.app/docs/getting-started/installation/)
- Serena: [Zenn kurulum rehberi (Windows)](https://zenn.dev/kkdev92/articles/serena-mcp-windows-arm64-setup-claude-copilot?locale=en), [oraios/serena istemci belgesi](https://glama.ai/mcp/servers/@oraios/serena/blob/855818da6357ab37fe1d413f5451f1b7027a99e6/docs/02-usage/030_clients.md)
- Playwright MCP ve Desktop Commander bayrak/yapılandırma bilgileri: npm paket README'leri (`npm view … readme`)
