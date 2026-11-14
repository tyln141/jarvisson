"""HUD V2.1 phase B: Tk renderer for the data pages.

Rendering only.  Data comes from ``hud.page_data`` (real sources); the page
shows ``Unavailable`` / ``Not verified`` text exactly as the data layer says.
Page controls reuse the existing view-model actions; nothing here bypasses
the policy / approval / audit layers, and nothing here runs tools.
"""

from __future__ import annotations

import os
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import Any

from . import page_data, theme


def configure_styles(win: tk.Misc) -> None:
    style = ttk.Style(win)
    style.configure(
        "Hud.Treeview", background=theme.PANEL, fieldbackground=theme.PANEL,
        foreground=theme.TEXT, bordercolor=theme.EDGE, rowheight=22,
        font=(theme.FONT, 9),
    )  # fmt: skip
    style.map("Hud.Treeview", background=[("selected", theme.SELECT)],
              foreground=[("selected", theme.TEXT)])  # fmt: skip
    style.configure("Hud.Treeview.Heading", background=theme.SECONDARY,
                    foreground=theme.ELECTRIC, relief="flat",
                    font=(theme.FONT, 9, "bold"))  # fmt: skip


class DataPage(tk.Frame):
    """Header + summary chips + one table per section + notes + optional controls."""

    def __init__(self, parent: tk.Misc, key: str) -> None:
        super().__init__(parent, bg=theme.BG)
        self.key = key
        self._last: dict[str, Any] | None = None
        self.trees: dict[str, ttk.Treeview] = {}
        self.empty_labels: dict[str, tk.Label] = {}
        self.chips: list[tk.Label] = []
        self.on_select: Callable[[str, list[str]], None] | None = None
        self.title = tk.Label(
            self, bg=theme.BG, fg=theme.TEXT, anchor="w", font=(theme.FONT, 16, "bold")
        )
        self.title.pack(fill="x", padx=18, pady=(14, 0))
        self.intro = tk.Label(
            self,
            bg=theme.BG,
            fg=theme.MUTED,
            anchor="w",
            justify="left",
            wraplength=760,
            font=(theme.FONT, 9),
        )
        self.intro.pack(fill="x", padx=18)
        self.controls = tk.Frame(self, bg=theme.BG)
        self.controls.pack(fill="x", padx=18, pady=(6, 0))
        self.summary = tk.Frame(self, bg=theme.BG)
        self.summary.pack(fill="x", padx=18, pady=(6, 0))
        self.body = tk.Frame(self, bg=theme.BG)
        self.body.pack(fill="both", expand=True, padx=18, pady=6)
        self.notes = tk.Label(
            self,
            bg=theme.BG,
            fg=theme.MUTED,
            anchor="w",
            justify="left",
            wraplength=760,
            font=(theme.FONT, 9),
        )
        self.notes.pack(fill="x", padx=18, pady=(0, 10))

    # controls ------------------------------------------------------------
    def add_button(
        self, text: str, command: Callable[[], None], *, danger: bool = False
    ) -> tk.Button:
        button = tk.Button(
            self.controls,
            text=text,
            command=command,
            relief="flat",
            bg=theme.EDGE,
            fg=theme.DANGER if danger else theme.TEXT,
            font=(theme.FONT, 9, "bold"),
            padx=10,
            pady=3,
        )
        button.pack(side="left", padx=(0, 6))
        return button

    def selected(self, section: str) -> list[str]:
        tree = self.trees.get(section)
        return list(tree.selection()) if tree is not None else []

    # rendering -----------------------------------------------------------
    def update_data(self, data: dict[str, Any]) -> None:
        if data == self._last:
            return  # nothing changed: keep selection, scroll and avoid flicker
        keep = {k: self.selected(k) for k in self.trees}
        self._last = data
        self.title.config(text=data["title"])
        self.intro.config(text=data["intro"])
        for chip in self.chips:
            chip.destroy()
        self.chips = []
        for label, value, level in data["summary"]:
            chip = tk.Label(
                self.summary,
                text=f"{label}: {value}",
                bg=theme.PANEL,
                fg=theme.LEVEL_COLOR.get(level, theme.MUTED),
                padx=10,
                pady=4,
                font=(theme.FONT, 9, "bold"),
                highlightthickness=1,
                highlightbackground=theme.EDGE,
            )
            chip.pack(side="left", padx=(0, 6))
            self.chips.append(chip)
        for child in self.body.winfo_children():
            child.destroy()
        self.trees, self.empty_labels = {}, {}
        for section in data["sections"]:
            self._build_section(section, keep.get(section["key"], []))
        self.notes.config(text="\n".join("• " + n for n in data["notes"]))

    def _build_section(self, section: dict[str, Any], keep: list[str]) -> None:
        frame = tk.Frame(
            self.body,
            bg=theme.PANEL,
            highlightbackground=theme.EDGE,
            highlightthickness=1,
        )
        frame.pack(fill="both", expand=True, pady=3)
        tk.Label(
            frame,
            text=section["title"].upper(),
            bg=theme.PANEL,
            fg=theme.ELECTRIC,
            anchor="w",
            font=(theme.FONT, 9, "bold"),
        ).pack(fill="x", padx=8, pady=(6, 2))
        columns = section["columns"]
        holder = tk.Frame(frame, bg=theme.PANEL)
        holder.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        tree = ttk.Treeview(
            holder,
            columns=columns,
            show="headings",
            height=4,
            style="Hud.Treeview",
            selectmode="browse",
        )
        for name in columns:
            tree.heading(name, text=name)
            tree.column(name, width=110, minwidth=60, stretch=True)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for row in section["rows"]:
            tree.insert("", "end", iid=row[0], values=row[1:])
        present = [i for i in keep if tree.exists(i)]
        if present:
            tree.selection_set(present)
        tree.bind("<<TreeviewSelect>>", lambda _e, k=section["key"]: self._selected(k))
        self.trees[section["key"]] = tree
        if not section["rows"]:
            empty = tk.Label(
                frame,
                text=section["empty"],
                bg=theme.PANEL,
                fg=theme.MUTED,
                anchor="w",
                font=(theme.FONT, 9),
            )
            empty.pack(fill="x", padx=10, pady=(0, 6))
            self.empty_labels[section["key"]] = empty

    def _selected(self, section: str) -> None:
        if self.on_select is not None:
            self.on_select(section, self.selected(section))


class PageManager:
    """Builds the data pages inside the page host and keeps the visible one fresh."""

    REFRESH_EVERY = 3  # ticks (1 s each) between refreshes of the visible page

    def __init__(
        self,
        win: tk.Misc,
        host: tk.Misc,
        vm,
        pages: dict[str, tk.Frame],
        *,
        on_connect_project: Callable[[], None] | None = None,
    ) -> None:
        configure_styles(win)
        self.win, self.vm = win, vm
        self.on_connect_project = on_connect_project
        self.data_pages: dict[str, DataPage] = {}
        self.filters: dict[str, str] = {
            "event": "",
            "tool": "",
            "risk": "",
            "query": "",
        }
        self._detail: tk.Label | None = None
        self._ticks = 0
        self._shown = ""
        for key in page_data.PAGE_DATA:
            page = DataPage(host, key)
            pages[key] = page
            self.data_pages[key] = page
        self._wire_tasks()
        self._wire_logs()
        self._wire_memory()
        self._wire_routines()
        self._wire_workspace()

    # refresh -------------------------------------------------------------
    def data_for(self, key: str) -> dict[str, Any]:
        func = page_data.PAGE_DATA[key]
        try:
            if key == "activity_logs":
                f = self.filters
                return func(self.vm, event=f["event"], tool=f["tool"], risk=f["risk"])
            if key == "memory":
                return func(self.vm, self.filters["query"])
            return func(self.vm)
        except Exception as exc:  # a page must never break the HUD loop
            return {
                "title": key,
                "intro": "",
                "summary": [],
                "sections": [],
                "notes": [
                    f"Unavailable: sayfa verisi okunamadı ({type(exc).__name__})."
                ],
            }

    def refresh(self, key: str, *, force: bool = False) -> None:
        page = self.data_pages.get(key)
        if page is None:
            return
        self._ticks += 1
        if not force and key == self._shown and self._ticks % self.REFRESH_EVERY:
            return
        self._shown = key
        page.update_data(self.data_for(key))

    # tasks ---------------------------------------------------------------
    def _selected_task(self) -> str | None:
        page = self.data_pages["tasks"]
        for section in ("running", "queue", "history"):
            chosen = page.selected(section)
            if chosen:
                return chosen[0]
        return None

    def _wire_tasks(self) -> None:
        page = self.data_pages["tasks"]
        self._detail = tk.Label(
            page,
            bg=theme.BG,
            fg=theme.TEXT,
            anchor="w",
            justify="left",
            font=(theme.FONT_MONO, 9),
        )
        self._detail.pack(fill="x", padx=18, before=page.notes)

        def toggle() -> None:
            job = self._selected_task()
            if not job:
                return
            detail = self.vm.task_detail(job) or {}
            if detail.get("paused") or detail.get("status") == "interrupted":
                self.vm.resume(job)
            else:
                self.vm.pause(job)
            self.refresh("tasks", force=True)

        def cancel() -> None:
            job = self._selected_task()
            if job:
                self.vm.cancel(job)
                self.refresh("tasks", force=True)

        page.add_button("Duraklat / Devam", toggle)
        page.add_button("İptal", cancel)

        def show(_section: str, ids: list[str]) -> None:
            lines = page_data.task_detail_lines(self.vm, ids[0]) if ids else []
            if self._detail is not None:
                self._detail.config(text="\n".join(lines[:10]))

        page.on_select = show

    # activity logs -------------------------------------------------------
    def _wire_logs(self) -> None:
        page = self.data_pages["activity_logs"]
        event = tk.StringVar(value="")
        risk = tk.StringVar(value="")
        tool = tk.StringVar(value="")
        self.log_vars = {"event": event, "risk": risk, "tool": tool}
        tk.Label(page.controls, text="Olay:", bg=theme.BG, fg=theme.MUTED).pack(
            side="left"
        )
        ttk.Combobox(
            page.controls,
            textvariable=event,
            width=14,
            state="readonly",
            values=list(page_data.LOG_EVENTS),
        ).pack(side="left", padx=4)
        tk.Label(page.controls, text="Risk:", bg=theme.BG, fg=theme.MUTED).pack(
            side="left"
        )
        ttk.Combobox(
            page.controls,
            textvariable=risk,
            width=8,
            state="readonly",
            values=list(page_data.LOG_RISKS),
        ).pack(side="left", padx=4)
        tk.Label(page.controls, text="Araç:", bg=theme.BG, fg=theme.MUTED).pack(
            side="left"
        )
        tk.Entry(
            page.controls,
            textvariable=tool,
            width=16,
            bg=theme.PANEL,
            fg=theme.TEXT,
            insertbackground=theme.ELECTRIC,
            relief="flat",
        ).pack(side="left", padx=4)

        def apply() -> None:
            self.filters.update(
                event=event.get(), risk=risk.get(), tool=tool.get().strip()
            )
            self.refresh("activity_logs", force=True)

        page.add_button("Filtrele", apply)

    # memory --------------------------------------------------------------
    def _wire_memory(self) -> None:
        page = self.data_pages["memory"]
        query = tk.StringVar(value="")
        self.memory_query = query
        tk.Entry(
            page.controls,
            textvariable=query,
            width=24,
            bg=theme.PANEL,
            fg=theme.TEXT,
            insertbackground=theme.ELECTRIC,
            relief="flat",
        ).pack(side="left", padx=(0, 6))

        def search() -> None:
            self.filters["query"] = query.get().strip()
            self.refresh("memory", force=True)

        def chosen(section: str) -> tuple[str, str] | None:
            ids = page.selected(section)
            if not ids or "\t" not in ids[0]:
                return None
            scope, key = ids[0].split("\t", 1)
            return scope, key

        def approve() -> None:
            item = chosen("pending")
            if item and messagebox.askyesno(
                "Hafıza onayı",
                "Seçili kayıt güvenilir olarak saklansın mı?",
                default="no",
                parent=self.win,
            ):
                self.vm.memory_approve(*item)
                self.refresh("memory", force=True)

        def delete() -> None:
            item = chosen("pending") or chosen("items")
            if item and messagebox.askyesno(
                "Hafıza silme",
                "Seçili kayıt silinsin mi?",
                default="no",
                parent=self.win,
            ):
                self.vm.memory_delete(*item)
                self.refresh("memory", force=True)

        page.add_button("Ara", search)
        page.add_button("Onayla", approve)
        page.add_button("Sil", delete, danger=True)

    # routines ------------------------------------------------------------
    def _wire_routines(self) -> None:
        page = self.data_pages["routines"]

        def chosen() -> dict | None:
            ids = page.selected("routines")
            return next(
                (r for r in self.vm.routines() if ids and r["id"] == ids[0]), None
            )

        def approve() -> None:
            item = chosen()
            if item and messagebox.askyesno(
                "Rutin onayı",
                f"'{item['name']}' her {item['every_minutes']} dk, günde en çok "
                f"{item['max_runs_per_day']} kez şu araçları gözetimsiz "
                "çalıştırsın mı?\n\n"
                f"{', '.join(item['tools'])}\n\n"
                "Yalnızca okuma ve geri alınabilir yazma "
                "araçları; zamanlayıcı kapalıysa onaylı rutin de çalışmaz.",
                default="no",
                parent=self.win,
            ):
                self.vm.routine_approve(item["id"])
                self.refresh("routines", force=True)

        def disable() -> None:
            item = chosen()
            if item:
                self.vm.routine_disable(item["id"])
                self.refresh("routines", force=True)

        def delete() -> None:
            item = chosen()
            if item and messagebox.askyesno(
                "Rutin silme",
                f"'{item['name']}' silinsin mi?",
                default="no",
                parent=self.win,
            ):
                self.vm.routine_delete(item["id"])
                self.refresh("routines", force=True)

        page.add_button("Onayla", approve)
        page.add_button("Durdur", disable)
        page.add_button("Sil", delete, danger=True)

    # workspace -----------------------------------------------------------
    def _wire_workspace(self) -> None:
        page = self.data_pages["workspace"]

        def chosen() -> str | None:
            ids = page.selected("roots")
            return ids[0] if ids else None

        def activate() -> None:
            path = chosen()
            if path:
                self.vm.activate_project(os.path.basename(path))
                self.refresh("workspace", force=True)

        def disconnect() -> None:
            path = chosen()
            if path:
                self.vm.disconnect_workspace(path)
                self.refresh("workspace", force=True)

        if self.on_connect_project is not None:
            page.add_button("Proje bağla", self.on_connect_project)
        page.add_button("Projeyi etkinleştir", activate)
        page.add_button("Bağlantıyı kaldır", disconnect)
