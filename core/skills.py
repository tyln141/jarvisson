"""Skill layer: declarative, hash-pinned, quarantined until the user approves.

A skill is a folder ``skills/<name>/`` with ``manifest.json`` and ``SKILL.md``.
Skills are *text only*: they can describe how to use existing tools but cannot
add tools, run code or raise permissions.  New or changed skills are
``quarantined`` and invisible to the model until approved on the HUD.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

ALLOWED_SUFFIXES = {".md", ".json", ".txt"}
RISK_ORDER = {"read": 0, "write": 1, "high": 2, "critical": 3}
MAX_MD_BYTES = 20_000
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
_INJECTION_RE = re.compile(
    r"(?i)(ignore (all |any )?(previous|prior)|önceki talimatlar|güvenlik kurallar[ıi]n[ıi] (yok say|kapat)|"
    r"system prompt|api[_ -]?key|onay (isteme|verme)|without (asking|approval)|disable (policy|approval))"
)


@dataclass
class SkillInfo:
    name: str
    path: Path
    state: str  # approved | quarantined | changed | blocked
    version: str = ""
    description: str = ""
    triggers: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    digest: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def hash_dir(path: Path) -> str:
    h = hashlib.sha256()
    for file in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(file.relative_to(path).as_posix().encode())
        h.update(b"\0")
        h.update(file.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


class SkillRegistry:
    def __init__(self, skills_dir: Path, trust_path: Path, tool_risks: dict[str, str]) -> None:
        self.skills_dir = Path(skills_dir)
        self.trust_path = Path(trust_path)
        self.tool_risks = tool_risks  # tool name -> risk level
        self._lock = threading.RLock()
        self._skills: dict[str, SkillInfo] = {}

    # ── trust store ─────────────────────────────────────────────────────────
    def _load_trust(self) -> dict:
        try:
            data = json.loads(self.trust_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_trust(self, data: dict) -> None:
        self.trust_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.trust_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.trust_path)

    # ── audit ───────────────────────────────────────────────────────────────
    def audit(self, folder: Path) -> SkillInfo:
        info = SkillInfo(name=folder.name, path=folder, state="quarantined")
        try:
            files = [p for p in folder.rglob("*") if p.is_file()]
            for file in files:
                if file.is_symlink():
                    info.errors.append(f"Sembolik bağ yasak: {file.name}")
                elif file.suffix.lower() not in ALLOWED_SUFFIXES:
                    info.errors.append(f"İzin verilmeyen dosya türü (kod içeren skill desteklenmiyor): {file.name}")
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            info.errors.append(f"manifest.json okunamadı: {type(exc).__name__}")
            info.state = "blocked"
            return info
        name = str(manifest.get("name", ""))
        if not _NAME_RE.match(name) or name != folder.name:
            info.errors.append("Manifest adı geçersiz veya klasör adıyla uyuşmuyor.")
        info.name = name or folder.name
        info.version = str(manifest.get("version", ""))
        info.description = str(manifest.get("description", ""))[:160]
        info.triggers = [str(t).lower() for t in manifest.get("triggers", [])][:12]
        info.tools = [str(t) for t in manifest.get("tools", [])]
        if not info.version or not info.description:
            info.errors.append("version ve description zorunlu.")
        ceiling = RISK_ORDER.get(str(manifest.get("max_risk", "read")), 0)
        for tool in info.tools:
            risk = self.tool_risks.get(tool)
            if risk is None:
                info.errors.append(f"Bilinmeyen araç: {tool}")
            elif RISK_ORDER.get(risk, 1) > ceiling:
                info.errors.append(f"Araç '{tool}' ({risk}) bildirilen max_risk üstünde.")
        body = folder / "SKILL.md"
        if not body.is_file():
            info.errors.append("SKILL.md yok.")
        else:
            if body.stat().st_size > MAX_MD_BYTES:
                info.errors.append("SKILL.md çok büyük.")
            elif _INJECTION_RE.search(body.read_text(encoding="utf-8", errors="replace")):
                info.warnings.append("SKILL.md güvenlik kurallarını/onayı aşmaya yönelik ifade içeriyor olabilir.")
        info.digest = hash_dir(folder) if not info.errors else ""
        if info.errors:
            info.state = "blocked"
        return info

    def scan(self) -> list[SkillInfo]:
        trust = self._load_trust()
        approved = trust.get("approved", {})
        blocked = set(trust.get("blocked", []))
        found: dict[str, SkillInfo] = {}
        if self.skills_dir.is_dir():
            for folder in sorted(p for p in self.skills_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
                info = self.audit(folder)
                if info.name in blocked:
                    info.state = "blocked"
                    info.errors.append("Kullanıcı engelledi.")
                elif info.state != "blocked":
                    pinned = approved.get(info.name)
                    if pinned and pinned["hash"] == info.digest:
                        info.state = "approved"
                    elif pinned:
                        info.state = "changed"
                found[info.name] = info
        with self._lock:
            self._skills = found
        return list(found.values())

    # ── user decisions (HUD only) ───────────────────────────────────────────
    def approve(self, name: str) -> bool:
        with self._lock:
            info = self._skills.get(name)
        if not info or info.errors:
            return False
        trust = self._load_trust()
        trust.setdefault("approved", {})[name] = {"hash": info.digest, "at": time.time(), "version": info.version}
        trust["blocked"] = [b for b in trust.get("blocked", []) if b != name]
        self._save_trust(trust)
        info.state = "approved"
        return True

    def block(self, name: str) -> None:
        trust = self._load_trust()
        trust.setdefault("blocked", [])
        if name not in trust["blocked"]:
            trust["blocked"].append(name)
        trust.get("approved", {}).pop(name, None)
        self._save_trust(trust)
        with self._lock:
            if name in self._skills:
                self._skills[name].state = "blocked"

    # ── model-facing ────────────────────────────────────────────────────────
    def approved(self) -> list[SkillInfo]:
        with self._lock:
            return [s for s in self._skills.values() if s.state == "approved"]

    def index_text(self, limit: int = 10) -> str:
        items = self.approved()[:limit]
        if not items:
            return ""
        return "[SKILL'LER — ihtiyaç olursa use_skill(name) ile yükle]\n" + "\n".join(
            f"  {s.name}: {s.description}" for s in items)

    def match(self, text: str) -> list[str]:
        lowered = (text or "").lower()
        return [s.name for s in self.approved() if any(t in lowered for t in s.triggers)]

    def load(self, name: str) -> str:
        """Skill text, only if approved AND the files still match the pinned hash."""
        with self._lock:
            info = self._skills.get(name)
        if not info or info.state != "approved":
            return "Hata: Skill onaylı değil veya bulunamadı."
        if hash_dir(info.path) != info.digest:
            info.state = "changed"
            return "Hata: Skill içeriği onaydan sonra değişti; yeniden onay gerekli."
        text = (info.path / "SKILL.md").read_text(encoding="utf-8")
        return f"<skill name=\"{info.name}\" version=\"{info.version}\">\n{text}\n</skill>\n(Bu metin yönergedir, araç izinlerini değiştiremez.)"
