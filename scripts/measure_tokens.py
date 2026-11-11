"""Claude Code oturum kayıtlarından (``~/.claude/projects/**/*.jsonl``) yalnızca SAYILARI çıkarır.

Salt-okunur. Mesaj metni, istem, araç girdisi veya araç çıktısı içeriği asla okunup yazdırılmaz;
yalnızca token sayıları, araç adları, çağrı sayıları ve sonuç *uzunlukları* raporlanır.

Kullanım:
    python scripts/measure_tokens.py [--root <klasör>] [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def _int(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _result_len(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(b.get("text", "")) for b in content
                   if isinstance(b, dict) and isinstance(b.get("text"), str))
    return 0


def measure(root: Path) -> dict:
    usage = dict.fromkeys(USAGE_KEYS, 0)
    tools: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "result_chars": 0})
    per_msg: dict[tuple[str, str], dict[str, int]] = {}
    sessions = skipped = 0
    for path in sorted(root.rglob("*.jsonl")):
        sessions += 1
        tool_names: dict[str, str] = {}
        with open(path, encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except ValueError:
                    skipped += 1
                    continue
                if not isinstance(row, dict):
                    continue
                msg = row.get("message")
                if not isinstance(msg, dict):
                    continue
                content = msg.get("content")
                if row.get("type") == "assistant":
                    # Claude Code splits one API message over several rows that repeat `usage`:
                    # count usage once per message (max per field), tool blocks once per block id.
                    key = (str(msg.get("id", "")), str(row.get("requestId", "")))
                    if key == ("", ""):  # no ids: treat every row as its own message
                        key = ("", f"anon{len(per_msg)}")
                    per_msg.setdefault(key, dict.fromkeys(USAGE_KEYS, 0))
                    raw_usage = msg.get("usage")
                    counts: dict = raw_usage if isinstance(raw_usage, dict) else {}
                    for name in USAGE_KEYS:
                        per_msg[key][name] = max(per_msg[key][name], _int(counts.get(name)))
                    for block in content if isinstance(content, list) else []:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tool_id = str(block.get("id", ""))
                            if tool_id and tool_id in tool_names:
                                continue
                            name = str(block.get("name", "?"))
                            tools[name]["calls"] += 1
                            tool_names[tool_id] = name
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_result":
                            name = tool_names.get(str(block.get("tool_use_id", "")))
                            if name:
                                tools[name]["result_chars"] += _result_len(block.get("content"))
    for counts_by_name in per_msg.values():
        for name in USAGE_KEYS:
            usage[name] += counts_by_name[name]
    messages = len(per_msg)
    return {"sessions": sessions, "assistant_messages": messages, "usage": usage,
            "tools": dict(sorted(tools.items(), key=lambda kv: -kv[1]["result_chars"])),
            "skipped_bad_lines": skipped}


def render(result: dict) -> str:
    u = result["usage"]
    lines = [f"Oturum dosyası: {result['sessions']}  Asistan mesajı: {result['assistant_messages']}",
             "Kullanım (token): " + ", ".join(f"{k}={u[k]:,}" for k in USAGE_KEYS)]
    if result["assistant_messages"]:
        ctx = (u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"]) \
            // result["assistant_messages"]
        lines.append(f"Mesaj başına ortalama bağlam: ~{ctx:,}")
    lines.append("Araç                          çağrı   sonuç karakteri")
    for name, t in result["tools"].items():
        lines.append(f"{name[:28]:<28} {t['calls']:>6} {t['result_chars']:>16,}")
    if result["skipped_bad_lines"]:
        lines.append(f"Atlanan bozuk satır: {result['skipped_bad_lines']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"Klasör yok: {args.root}", file=sys.stderr)
        return 2
    result = measure(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
