"""Social platform publishing gate (Phase 8) — mock connectors only.

No real connector exists: every platform resolves to ``UnavailableConnector`` until a user
approves a real OAuth integration for it. The gate is the single path a future connector
would use, and it is already strict:

* ``prepare`` publishes nothing; it returns a token bound to platform, title, description,
  privacy, media path and content hash
* ``publish`` needs that token plus a confirmation that repeats the title and privacy the user
  saw; public posts need an explicit acknowledgement; the token is single-use
* privacy defaults to ``private``; connector errors are reported without their details
"""

from __future__ import annotations

import hashlib
import hmac
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

PLATFORM_ORDER = ("youtube", "x", "linkedin", "instagram", "tiktok")
PRIVACIES = ("private", "unlisted", "public")


class PlatformError(RuntimeError):
    pass


@dataclass(frozen=True)
class PublishPayload:
    platform: str
    title: str
    description: str = ""
    privacy: str = "private"
    media_path: str = ""
    content_hash: str = ""


@dataclass(frozen=True)
class Prepared:
    token: str
    payload: PublishPayload


class PlatformConnector(Protocol):
    name: str

    def publish(self, payload: PublishPayload) -> str: ...


class UnavailableConnector:
    def __init__(self, name: str) -> None:
        self.name = name

    def publish(self, payload: PublishPayload) -> str:
        raise PlatformError(f"{self.name} için gerçek bağlayıcı yok: ayrı hesap bağlama (OAuth) ve kullanıcı onayı gerekir.")


@dataclass
class MockConnector:
    name: str
    fail: bool = False
    published: list[PublishPayload] = field(default_factory=list)

    def publish(self, payload: PublishPayload) -> str:
        if self.fail:
            raise RuntimeError("secret connector detail")
        self.published.append(payload)
        return f"mock-{len(self.published)}"


def default_registry() -> dict[str, Any]:
    return {name: UnavailableConnector(name) for name in PLATFORM_ORDER}


def platform_status() -> str:
    lines = []
    for name in PLATFORM_ORDER:
        note = ("yükleme kodu var, gerçek hesapla DOĞRULANMADI" if name == "youtube"
                else "uygulanmadı (yalnızca taslak/etiket)")
        lines.append(f"{name}: {note}; gerçek yayın için ayrı OAuth ve onay gerekir")
    return "\n".join(lines)


class PublishGate:
    def __init__(self, connectors: dict[str, Any] | None = None) -> None:
        self.connectors = connectors if connectors is not None else default_registry()
        self._pending: dict[str, PublishPayload] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _token(p: PublishPayload) -> str:
        body = "\x1f".join((p.platform, p.title, p.description, p.privacy, p.media_path, p.content_hash))
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def prepare(self, payload: PublishPayload) -> Prepared:
        if payload.platform not in PLATFORM_ORDER:
            raise PlatformError("Bilinmeyen platform.")
        if not payload.title.strip():
            raise PlatformError("Başlık boş.")
        if not payload.content_hash.strip():
            raise PlatformError("İçerik özeti (hash) yok; önce taslak hazırlanmalı.")
        if payload.privacy not in PRIVACIES:
            raise PlatformError("Gizlilik private, unlisted veya public olmalı.")
        token = self._token(payload)
        with self._lock:
            self._pending[token] = payload
        return Prepared(token, payload)

    def publish(self, token: str, confirm: dict[str, Any]) -> str:
        with self._lock:
            payload = self._pending.get(token)
        if payload is None:
            raise PlatformError("Geçersiz veya kullanılmış yayın belirteci.")
        if not hmac.compare_digest(str(confirm.get("token", "")), token):
            raise PlatformError("Onay belirteci eşleşmiyor.")
        if str(confirm.get("title", "")).strip() != payload.title or str(confirm.get("privacy", "")) != payload.privacy:
            raise PlatformError("Onaydaki başlık/gizlilik hazırlanan içerikle eşleşmiyor.")
        if payload.privacy == "public" and confirm.get("public_ack") is not True:
            raise PlatformError("Herkese açık yayın ayrıca açıkça onaylanmalı.")
        with self._lock:
            if self._pending.pop(token, None) is None:  # single use, even if the connector then fails
                raise PlatformError("Geçersiz veya kullanılmış yayın belirteci.")
        connector = self.connectors.get(payload.platform) or UnavailableConnector(payload.platform)
        try:
            return str(connector.publish(payload))
        except PlatformError:
            raise
        except Exception as exc:
            raise PlatformError(f"Yayın başarısız ({type(exc).__name__}).") from exc
