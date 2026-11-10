"""One shared place that decides whether a tool's text result is a failure."""

from __future__ import annotations

_PREFIXES = ("hata:", "error:", "güvenlik:", "politika engelledi", "kullanıcı onaylamadı")
_PHRASES = (
    "açılamadı", "alınamadı", "kaydedilemedi", "gönderilemedi", "başarısız",
    "zaman aşımına uğradı", "bulunamadı veya açılamadı", "traceback",
)


def is_failure(text) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return lowered.startswith(_PREFIXES) or any(p in lowered[:300] for p in _PHRASES)


TRANSIENT_MARKERS = ("zaman aşımı", "timeout", "timed out", "429", "503", "504", "bağlantı", "connection",
                     "geçici", "unavailable", "overloaded", "rate limit")
DENIED_MARKERS = ("onaylamadı", "güvenlik:", "politika engelledi", "izin yok", "engellendi")
BAD_INPUT_MARKERS = ("geçersiz", "zorunlu alan", "türü geçersiz", "belirtilmedi", "eksik", "kayıtsız araç")


def classify_error(text) -> str:
    """-> 'denied' | 'transient' | 'bad_input' | 'fatal'"""
    lowered = str(text or "").lower()
    if any(m in lowered for m in DENIED_MARKERS):
        return "denied"
    if any(m in lowered for m in TRANSIENT_MARKERS):
        return "transient"
    if any(m in lowered for m in BAD_INPUT_MARKERS):
        return "bad_input"
    return "fatal"
