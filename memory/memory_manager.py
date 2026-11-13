"""
Kalıcı bellek — JSON dosyasına kaydedilir.
Alp Ünlü tarafından yapılmıştır — @alppunlu
"""

import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

BASE_DIR    = Path(__file__).resolve().parent.parent
MEMORY_FILE = BASE_DIR / "memory" / "memory.json"

# Model-writable categories. Sensitive buckets (e.g. whatsapp_contacts) are
# written only by dedicated code, never through save_memory.
USER_MEMORY_CATEGORIES = frozenset({"identity", "preferences", "projects", "notes"})
PROTECTED_CATEGORIES = frozenset({"whatsapp_contacts"})
MAX_KEY_LENGTH = 64
MAX_VALUE_LENGTH = 500

_memory_lock = threading.RLock()


def _read_memory_file():
    """Return (data, state): state is 'ok' | 'missing' | 'corrupt'."""
    try:
        text = MEMORY_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, "missing"
    except OSError:
        return {}, "corrupt"
    try:
        data = json.loads(text)
    except ValueError:
        return {}, "corrupt"
    if not isinstance(data, dict):
        return {}, "corrupt"
    return data, "ok"


def load_memory() -> dict:
    with _memory_lock:
        data, _state = _read_memory_file()
        return data


def _load_for_update() -> dict:
    """Load memory for a read-modify-write. A corrupt file is quarantined
    (kept on disk) instead of being silently overwritten with `{}`."""
    data, state = _read_memory_file()
    if state == "corrupt":
        quarantine = MEMORY_FILE.with_name(
            f"{MEMORY_FILE.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        )
        try:
            os.replace(MEMORY_FILE, quarantine)
            print(f"[Memory] Bozuk hafıza dosyası korundu: {quarantine.name}")
        except OSError as exc:
            raise RuntimeError(
                f"Hafıza dosyası bozuk ve yedeklenemedi ({type(exc).__name__}); yazma iptal edildi."
            ) from exc
        return {}
    return data


def update_memory(data: dict):
    with _memory_lock:
        mem = _load_for_update()
        _deep_merge(mem, data)
        _write_memory(mem)


def _clean_text(value, limit: int) -> str:
    text = "".join(ch for ch in str(value or "") if ch in "\n\t" or ord(ch) >= 32)
    return " ".join(text.split())[:limit]


def save_user_memory(category: str, key: str, value: str) -> str:
    """Validated entry point for the model-facing save_memory tool."""
    category = str(category or "notes").strip().lower()
    if category in PROTECTED_CATEGORIES:
        return "Hata: Bu hafıza kategorisi yalnızca özel araçla değiştirilebilir."
    if category not in USER_MEMORY_CATEGORIES:
        return f"Hata: Geçersiz hafıza kategorisi. İzin verilenler: {', '.join(sorted(USER_MEMORY_CATEGORIES))}."
    clean_key = _clean_text(key, MAX_KEY_LENGTH)
    clean_value = _clean_text(value, MAX_VALUE_LENGTH)
    if not clean_key or not clean_value:
        return "Hata: Hafıza anahtarı ve değeri boş olamaz."
    update_memory({category: {clean_key: {"value": clean_value}}})
    return "ok"


def _write_memory(mem: dict):
    """Atomic write: temp file + os.replace, so a crash never truncates memory."""
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = MEMORY_FILE.with_name(MEMORY_FILE.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(mem, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, MEMORY_FILE)


def _deep_merge(base: dict, update: dict):
    for k, v in update.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v


def _normalize_text(text: str) -> str:
    text = (text or "").strip().casefold()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("ı", "i")
    return " ".join(text.split())


def _entry_value_text(value) -> str:
    if isinstance(value, dict):
        base = value.get("value")
        if base is not None:
            return str(base)
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _tokenize_text(text: str) -> list[str]:
    normalized = _normalize_text(text)
    return [token for token in re.split(r"[^a-z0-9]+", normalized) if token]


def _entry_matches(needle: str, category: str, item_key: str, item_value) -> bool:
    haystacks = [
        _normalize_text(category),
        _normalize_text(item_key),
        _normalize_text(_entry_value_text(item_value)),
    ]
    if any(needle in hay for hay in haystacks):
        return True

    tokens = [tok for tok in _tokenize_text(needle) if len(tok) >= 3]
    if not tokens:
        return False

    entry_tokens: list[str] = []
    for hay in haystacks:
        entry_tokens.extend(_tokenize_text(hay))

    matched = 0
    for token in tokens:
        if any(token in entry_token or entry_token in token for entry_token in entry_tokens):
            matched += 1

    if len(tokens) == 1:
        return matched == 1
    return matched >= min(2, len(tokens))


def delete_memory(category: str = "", key: str = "", match_text: str = "") -> str:
    with _memory_lock:
        return _delete_memory_locked(category, key, match_text)


def _delete_memory_locked(category: str, key: str, match_text: str) -> str:
    mem = _load_for_update()
    if not mem:
        return "Hafizada silinecek bir kayit yok."

    category = (category or "").strip()
    key = (key or "").strip()
    match_text = (match_text or "").strip()

    if category and key:
        bucket = mem.get(category)
        if isinstance(bucket, dict) and key in bucket:
            del bucket[key]
            if not bucket:
                mem.pop(category, None)
            _write_memory(mem)
            return f"{category}/{key} hafizadan kaldirildi."
        return "Bu hafiza kaydini bulamadim."

    needle = _normalize_text(match_text or key)
    if not needle:
        return "Silmek icin category/key veya match_text gerekli."

    for cat, bucket in list(mem.items()):
        if cat in PROTECTED_CATEGORIES:
            continue  # never fuzzy-delete protected data; use explicit category+key
        if not isinstance(bucket, dict):
            if _entry_matches(needle, cat, cat, bucket):
                del mem[cat]
                _write_memory(mem)
                return f"{cat} hafizadan kaldirildi."
            continue

        for item_key, item_value in list(bucket.items()):
            if _entry_matches(needle, cat, item_key, item_value):
                del bucket[item_key]
                if not bucket:
                    mem.pop(cat, None)
                _write_memory(mem)
                return f"{cat}/{item_key} hafizadan kaldirildi."

    return "Eslestigim bir hafiza kaydi bulamadim."


PROMPT_PRIORITY = ("identity", "preferences", "projects", "notes")
PROMPT_MAX_CHARS = 2500
PROMPT_MAX_VALUE = 200


def format_memory_for_prompt(memory: dict, max_chars: int = PROMPT_MAX_CHARS) -> str:
    """Bounded, prioritised prompt block. Contacts never enter the prompt (only a count)."""
    if not memory:
        return ""
    header = "[KULLANICI HAKKINDA BİLGİLER]"
    contacts = memory.get("whatsapp_contacts")
    tail_lines = []
    if isinstance(contacts, dict) and contacts:
        tail_lines.append(f"  whatsapp_contacts: {len(contacts)} kişi kayıtlı (send_whatsapp_message ile ada göre aranır)")
    categories = [c for c in PROMPT_PRIORITY if c in memory] + sorted(
        c for c in memory if c not in PROMPT_PRIORITY and c != "whatsapp_contacts")
    rows: list[str] = []
    for category in categories:
        items = memory[category]
        if isinstance(items, dict):
            for key, val in items.items():
                value = val.get("value", val) if isinstance(val, dict) else val
                rows.append(f"  {category}/{key}: {str(value)[:PROMPT_MAX_VALUE]}")
        else:
            rows.append(f"  {category}: {str(items)[:PROMPT_MAX_VALUE]}")
    reserve = len(header) + sum(len(t) + 1 for t in tail_lines) + 60
    lines, used = [], reserve
    for row in rows:
        if used + len(row) + 1 > max_chars:
            break
        lines.append(row)
        used += len(row) + 1
    omitted = len(rows) - len(lines)
    out = [header, *lines]
    if omitted:
        out.append(f"  … {omitted} kayıt daha (bağlama sığmadı; save/search araçlarıyla erişilir)")
    out += tail_lines
    return "\n".join(out)
