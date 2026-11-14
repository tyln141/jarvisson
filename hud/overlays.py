"""Small transient windows of the Control Center: notification tray, Ctrl+K
palette and the approval detail view.  They are children of the main window,
close on Escape and never hold the only copy of anything."""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import search, theme
from .notifications import Note, Tray

LEVEL_MARK = {"info": "ℹ", "ok": "✓", "warn": "⚠", "error": "✖"}
LEVEL_COLOUR = {
    "info": theme.ELECTRIC, "ok": theme.SUCCESS,
    "warn": theme.WARNING, "error": theme.DANGER,
}  # fmt: skip


def _window(parent: tk.Misc, title: str, size: str) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.title(title)
    win.configure(bg=theme.BG)
    win.geometry(size)
    win.transient(parent.winfo_toplevel())  # type: ignore[arg-type]
    win.bind("<Escape>", lambda _e: win.destroy())
    return win


def note_line(note: Note) -> str:
    stamp = time.strftime("%H:%M:%S", time.localtime(note.ts)) if note.ts else "--:--"
    tail = f" — {note.detail}" if note.detail else ""
    return f"{LEVEL_MARK.get(note.level, '•')} {stamp}  {note.title}{tail}"


class TrayWindow:
    def __init__(self, parent: tk.Misc, tray: Tray, on_close: Callable[[], None]):
        self.tray = tray
        self.win = _window(parent, "Bildirimler", "560x360")
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.on_close = on_close
        top = tk.Frame(self.win, bg=theme.BG)
        top.pack(fill="x", padx=10, pady=8)
        tk.Label(top, text="Bildirimler", bg=theme.BG, fg=theme.TEXT,
                 font=(theme.FONT, 12, "bold")).pack(side="left")  # fmt: skip
        tk.Button(top, text="Temizle", relief="flat", bg=theme.EDGE, fg=theme.TEXT,
                  command=self.clear).pack(side="right")  # fmt: skip
        self.box = tk.Listbox(
            self.win, bg=theme.PANEL, fg=theme.TEXT, relief="flat",
            highlightthickness=0, font=(theme.FONT, 9), activestyle="none",
            selectbackground=theme.SELECT,
        )  # fmt: skip
        self.box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.render()

    def render(self) -> None:
        self.box.delete(0, "end")
        notes = self.tray.items()
        for note in notes:
            self.box.insert("end", note_line(note))
            self.box.itemconfig(
                "end", fg=LEVEL_COLOUR.get(note.level, theme.TEXT)
            )
        if not notes:
            self.box.insert("end", "Bildirim yok.")

    def clear(self) -> None:
        self.tray.clear()
        self.render()
        self.on_close()

    def close(self) -> None:
        self.tray.mark_read()
        self.on_close()
        self.win.destroy()


class Palette:
    """Ctrl+K: search pages, settings and tools; Enter / double click opens."""

    def __init__(
        self,
        parent: tk.Misc,
        index: list[search.Hit],
        on_pick: Callable[[search.Hit], None],
    ) -> None:
        self.index, self.on_pick = index, on_pick
        self.hits: list[search.Hit] = []
        self.win = _window(parent, "Ara (Ctrl+K)", "520x340")
        self.var = tk.StringVar(self.win)
        self.entry = tk.Entry(
            self.win, textvariable=self.var, bg=theme.PANEL, fg=theme.TEXT,
            insertbackground=theme.TEXT, relief="flat", font=(theme.FONT, 12),
        )  # fmt: skip
        self.entry.pack(fill="x", padx=10, pady=10, ipady=5)
        self.box = tk.Listbox(
            self.win, bg=theme.PANEL, fg=theme.TEXT, relief="flat",
            highlightthickness=0, font=(theme.FONT, 10), activestyle="none",
            selectbackground=theme.SELECT, selectforeground=theme.TEXT,
        )  # fmt: skip
        self.box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.var.trace_add("write", lambda *_a: self.update())
        self.entry.bind("<Return>", lambda _e: self.pick())
        self.entry.bind("<Down>", lambda _e: self._move(1))
        self.entry.bind("<Up>", lambda _e: self._move(-1))
        self.box.bind("<Double-Button-1>", lambda _e: self.pick())
        self.entry.focus_set()
        self.update()

    def update(self) -> None:
        self.hits = search.search(self.index, self.var.get())
        self.box.delete(0, "end")
        for hit in self.hits:
            self.box.insert("end", f"{hit.label}    ·  {hit.hint}")
        if self.hits:
            self.box.selection_set(0)
        elif self.var.get().strip():
            self.box.insert("end", "Sonuç yok.")

    def _move(self, step: int) -> str:
        if self.hits:
            current = (self.box.curselection() or (0,))[0]
            target = max(0, min(len(self.hits) - 1, current + step))
            self.box.selection_clear(0, "end")
            self.box.selection_set(target)
            self.box.see(target)
        return "break"

    def pick(self) -> None:
        chosen = self.box.curselection()
        if not self.hits or not chosen:
            return
        hit = self.hits[chosen[0]]
        self.win.destroy()
        self.on_pick(hit)


def approval_detail(parent: tk.Misc, item: dict[str, Any]) -> tk.Toplevel:
    """Full title/detail of the pending approval; the decision stays in the banner."""
    win = _window(parent, "Onay ayrıntısı", "560x300")
    heading = tk.Label(win, text=str(item.get("title", "")), bg=theme.BG,
                       fg=theme.WARNING, anchor="w", justify="left", wraplength=520,
                       font=(theme.FONT, 11, "bold"))  # fmt: skip
    heading.pack(fill="x", padx=14, pady=(14, 6))
    body = tk.Text(win, bg=theme.PANEL, fg=theme.TEXT, relief="flat", wrap="word",
                   font=(theme.FONT, 10), height=8)  # fmt: skip
    body.insert("1.0", str(item.get("detail", "")) or "(ayrıntı yok)")
    body.config(state="disabled")
    body.pack(fill="both", expand=True, padx=14, pady=(0, 6))
    note = "Karar yalnızca ana penceredeki ONAYLA / REDDET ile verilir."
    tk.Label(win, text=note, bg=theme.BG, fg=theme.MUTED,
             font=(theme.FONT, 9)).pack(pady=(0, 10))  # fmt: skip
    return win
