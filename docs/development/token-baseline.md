# Claude Code token kullanım tabanı (S1-08, 2026-11-11)

Araç: `python scripts/measure_tokens.py` (salt-okunur; yalnızca sayılar, içerik yok).
Kaynak: `~/.claude/projects/**/*.jsonl`. Sayılar o anki oturumları da içerir, zamanla büyür.

Yöntem notu: Claude Code bir API mesajını birden çok satıra böler ve `usage`'ı tekrarlar.
Araç kullanımı mesaj başına (alan başına en büyük değer), araç çağrılarını blok kimliği başına sayar.
Ham satır sayımı (1127 asistan satırı) tekil mesajlardan (~400) kabaca üç kat fazladır; önceki
elle yapılan sayımlar (784 mesaj, 130,8 M cache_read) bu tekrar nedeniyle şişkindi ve **bu tabanla değiştirildi**.

```text
Oturum dosyası: 11  Asistan mesajı: 405
Kullanım (token): input_tokens=848, output_tokens=755,618, cache_read_input_tokens=65,327,567, cache_creation_input_tokens=1,519,799
Mesaj başına ortalama bağlam: ~165,057
Araç                          çağrı   sonuç karakteri
Read                            100          454,843
Bash                            217          417,683
Grep                             58           64,075
Edit                            177           22,757
mcp__serena__initial_instruc      1           17,970
Write                           100           16,136
WebSearch                         3           10,202
mcp__context7__resolve-libra      1            3,472
LSP                               2            1,383
ToolSearch                        4              486
```

Bunlar yalnızca Claude Code oturumlarına aittir; JARVIS çalışma zamanı (Gemini Live) kullanımıyla ilgisi yoktur.
