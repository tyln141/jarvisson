"""Content drafts, calendar, and the publish gate.

A draft is *never* published by creating or editing it.  Publishing needs:
  1. a prepared draft whose ``content_hash`` covers the video bytes + metadata,
  2. the caller to present that exact hash (the HUD approval dialog shows it),
  3. a successful re-hash at publish time (file or metadata changed => refused).
Privacy defaults to ``private``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from pathlib import Path

PRIVACY = ("private", "unlisted", "public")
PLATFORMS = ("youtube", "tiktok", "instagram", "x", "linkedin")


class DraftError(ValueError):
    pass


def hash_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(chunk):
            h.update(block)
    return h.hexdigest()


class DraftStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def create(self, title: str, *, description: str = "", tags: list[str] | None = None, video: str = "",
               platform: str = "youtube", privacy: str = "private", scheduled: str = "") -> dict:
        if not title.strip():
            raise DraftError("Başlık boş.")
        if platform not in PLATFORMS:
            raise DraftError(f"Platform desteklenmiyor: {platform}")
        if privacy not in PRIVACY:
            raise DraftError("Gizlilik: private/unlisted/public")
        draft = {"id": uuid.uuid4().hex[:10], "title": title.strip()[:100], "description": description[:5000],
                 "tags": [t.strip() for t in (tags or []) if t.strip()][:30], "video": video, "platform": platform,
                 "privacy": privacy, "scheduled": scheduled, "status": "draft", "created": time.time(),
                 "content_hash": "", "published_id": ""}
        with self._lock:
            data = self._load()
            data[draft["id"]] = draft
            self._save(data)
        return draft

    def get(self, draft_id: str) -> dict | None:
        return self._load().get(draft_id)

    def list(self, status: str | None = None) -> list[dict]:
        rows = sorted(self._load().values(), key=lambda d: (d.get("scheduled") or "9999", d["created"]))
        return [d for d in rows if not status or d["status"] == status]

    def _update(self, draft_id: str, **fields) -> dict:
        with self._lock:
            data = self._load()
            if draft_id not in data:
                raise DraftError("Taslak bulunamadı.")
            data[draft_id].update(fields)
            self._save(data)
            return data[draft_id]

    # gate ------------------------------------------------------------------
    @staticmethod
    def compute_hash(draft: dict) -> str:
        video = Path(draft["video"]) if draft.get("video") else None
        if not video or not video.is_file():
            raise DraftError("Video dosyası bulunamadı.")
        meta = json.dumps({k: draft[k] for k in ("title", "description", "tags", "platform", "privacy")},
                          ensure_ascii=False, sort_keys=True)
        return hashlib.sha256((hash_file(video) + "|" + meta).encode("utf-8")).hexdigest()

    def prepare(self, draft_id: str) -> dict:
        draft = self.get(draft_id)
        if not draft:
            raise DraftError("Taslak bulunamadı.")
        if draft["status"] == "published":
            raise DraftError("Bu taslak zaten yayınlandı.")
        return self._update(draft_id, status="ready", content_hash=self.compute_hash(draft))

    def verify_for_publish(self, draft_id: str, presented_hash: str) -> dict:
        draft = self.get(draft_id)
        if not draft:
            raise DraftError("Taslak bulunamadı.")
        if draft["status"] != "ready" or not draft["content_hash"]:
            raise DraftError("Taslak hazırlanmamış (önce hazırla ve onay al).")
        if presented_hash != draft["content_hash"]:
            raise DraftError("Onaylanan içerik özeti eşleşmiyor; yayın reddedildi.")
        if self.compute_hash(draft) != draft["content_hash"]:
            raise DraftError("Video veya metadata onaydan sonra değişti; yeniden hazırlayın.")
        return draft

    def mark_published(self, draft_id: str, remote_id: str) -> dict:
        return self._update(draft_id, status="published", published_id=remote_id)

    def update_metadata(self, draft_id: str, **fields) -> dict:
        allowed = {k: v for k, v in fields.items() if k in ("title", "description", "tags", "privacy", "scheduled")}
        if "privacy" in allowed and allowed["privacy"] not in PRIVACY:
            raise DraftError("Gizlilik: private/unlisted/public")
        # any edit invalidates a prior approval
        return self._update(draft_id, **allowed, status="draft", content_hash="")
