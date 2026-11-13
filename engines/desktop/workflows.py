"""Video / photo / creator workflow plans over INSTALLED applications (Phase 5.3-5.5).

This module only plans. It never creates files, launches programs or sends input; it returns
an ordered list of steps that name existing tools (ffmpeg engine, desktop control, file guard).
No editor is built here, and an application that is not installed is reported, never assumed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .apps import CATEGORY_TR, AppRegistry, InstalledApp
from .fileguard import _is_secret, unique_path

KINDS = ("video", "photo", "creator")
_VERTICAL = {"dikey", "9:16", "shorts", "short", "vertical", "reels", "tiktok"}
_CUT = {"kes", "kesim", "kırp", "trim", "cut", "böl"}


class WorkflowError(ValueError):
    pass


@dataclass(frozen=True)
class PlanStep:
    text: str
    tool: str = ""  # existing tool that performs it ("" = informational / manual)
    needs_approval: bool = False


@dataclass
class WorkflowPlan:
    kind: str
    task: str
    source: Path
    work_path: Path
    output_path: Path
    app: InstalledApp | None
    steps: list[PlanStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def render(self) -> str:
        head = [f"İş akışı ({self.kind}): {self.task}",
                f"Orijinal (korunur, değiştirilmez): {self.source}",
                f"Çalışma kopyası: {self.work_path}", f"Çıktı: {self.output_path}"]
        head.append(f"Program: {self.app.describe()}" if self.app else "Program: gerekmiyor / seçilmedi")
        body = [f"{i}. {s.text}" + (f" [{s.tool}]" if s.tool else "") + (" (onay gerekir)" if s.needs_approval else "")
                for i, s in enumerate(self.steps, 1)]
        return "\n".join(head + ["Adımlar:"] + body + [f"Not: {n}" for n in self.notes])


def _words(task: str) -> set[str]:
    return set(re.findall(r"[\w:]+", task.casefold()))


def plan_workflow(kind: str, task: str, source: Path | str, registry: AppRegistry, *,
                  prefer: list[str] | None = None) -> WorkflowPlan:
    kind = (kind or "").strip().lower()
    if kind not in KINDS:
        raise WorkflowError("kind video, photo veya creator olmalı.")
    src = Path(source)
    if not src.is_file():
        raise WorkflowError("Kaynak dosya bulunamadı.")
    if _is_secret(src):
        raise WorkflowError("Gizli/kimlik bilgisi dosyaları işlenmez.")
    words = _words(task)
    vertical, cut = bool(words & _VERTICAL), bool(words & _CUT)
    suffix = ".mp4" if kind == "creator" and src.suffix.lower() not in (".mp4", ".mov") else src.suffix
    work = unique_path(src.with_name(f"{src.stem}_edit{src.suffix}"))
    out = unique_path(src.with_name(f"{src.stem}_{'short' if kind == 'creator' else 'edited'}{suffix}"))
    plan = WorkflowPlan(kind, task, src, work, out, None)
    plan.steps.append(PlanStep("Orijinalin doğrulanmış çalışma kopyasını oluştur", "prepare_edit_copy"))

    if kind == "creator":
        _creator(plan)
    else:
        headless = kind == "video" and (vertical or cut)
        category = kind
        if not headless:
            plan.app = registry.pick(category, prefer=prefer, task=task)
        if headless:
            if cut:
                plan.steps.append(PlanStep("Çalışma kopyasından istenen aralığı ffmpeg ile kes", "video_cut"))
            if vertical:
                plan.steps.append(PlanStep("9:16 dikey çıktı üret", "video_to_vertical"))
        elif plan.app is None:
            plan.notes.append(f"{CATEGORY_TR[category].capitalize()} programı kurulu değil — hiçbir uygulama "
                              "varsayılmadı. " + registry.explain_missing(category))
        else:
            name = plan.app.name
            plan.steps += [
                PlanStep(f"{name} başlat (kayıtlı uygulama)", "desktop_launch_app", True),
                PlanStep(f"{name} içinde çalışma kopyasını aç ve düzenlemeyi yap; her eylemde expect_title ve "
                         "verify_title/verify_file ile ekranı doğrula, beklenmedik arayüzde dur", "desktop_act", True),
                PlanStep(f"Sonucu {out.name} olarak dışa aktar (var olan dosyanın üzerine yazma)", "desktop_act", True),
            ]
            plan.notes.append("Uygulama arayüz otomasyonu gerçek makinede DOĞRULANMADI; dry_run ile önizle.")
    plan.steps.append(PlanStep("Çıktıyı doğrula (var, taze, boş değil, biçim uyuyor)", "verify_export_file"))
    if kind == "creator":
        _creator_finish(plan)
    plan.notes.append("Orijinal dosya hiçbir adımda değiştirilmez; çıktı var olan bir dosyanın üzerine yazılmaz.")
    return plan


def _creator(plan: WorkflowPlan) -> None:
    plan.steps += [
        PlanStep("Altyazıdan vurgu aralıklarını öner (altyazı dosyası varsa)", "find_highlights"),
        PlanStep("Seçilen aralığı çalışma kopyasından kes", "video_cut"),
        PlanStep("9:16 dikey çıktı üret", "video_to_vertical"),
        PlanStep("Kapak görseli üret", "make_thumbnail"),
    ]


def _creator_finish(plan: WorkflowPlan) -> None:
    plan.steps.append(PlanStep("İçerik taslağı oluştur (özel/private)", "draft_create"))
    plan.notes.append("Yayın bu akışın parçası değil: yayın ayrı HUD onayı ister (youtube_publish).")
