"""JARVIS Control Center — Tk window with left / right panels, orb+wave, workspace
(monitor preview), bottom control bar and system-status strip.

Rendering only: all data comes from ``HudViewModel``. The window refreshes by
polling every second on the Tk thread, so no worker thread ever touches Tk.
Monitor previews are OFF by default (privacy) and only captured while enabled.
"""

from __future__ import annotations

import contextlib
import math
import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import nav, overlays, search, theme
from .notifications import Tray, from_audit
from .pages import PageManager
from .settings_page import SettingsPage
from .preview import PreviewController, describe_monitor, mss_grabber
from .resources import format_resources
from .viewmodel import HudViewModel, parse_drop_paths

BG, PANEL, EDGE = theme.BG, theme.PANEL, theme.EDGE
CYAN, CYAN_DIM, TEXT, MUTED = theme.ELECTRIC, theme.SELECT, theme.TEXT, theme.MUTED
GREEN, AMBER, RED = theme.SUCCESS, theme.WARNING, theme.DANGER
NAV_WIDTH = 220
STATE_COLOR = {"LISTENING": CYAN, "SPEAKING": GREEN, "THINKING": AMBER, "ERROR": RED, "PAUSED": MUTED}
REFRESH_MS = 1000


def pick_monitor_geometry(monitors, width: int = 1280, height: int = 780, prefer_secondary: bool = True) -> str:
    """Tk geometry string placing the window on the secondary monitor when one exists."""
    if not monitors:
        return f"{width}x{height}+60+60"
    target = next((m for m in monitors if not m.primary), monitors[0]) if prefer_secondary else monitors[0]
    width, height = min(width, target.work_width), min(height, target.work_height)
    x = target.work_left + (target.work_width - width) // 2
    y = target.work_top + (target.work_height - height) // 2
    return f"{width}x{height}+{x}+{y}"


def _prefer_secondary() -> bool:
    """Settings > General 'hud_prefer_secondary' (default: True)."""
    try:
        from app_config import get_app_config_value

        return bool(get_app_config_value("hud_prefer_secondary", True))
    except Exception:
        return True


class ControlCenter:
    def __init__(self, root: tk.Misc, vm: HudViewModel, *, on_command=None, on_stop=None, on_mute=None,
                 on_pause=None, on_connect_project=None, monitors_provider=None,
                 on_close=None, preview=None) -> None:
        self.vm = vm
        # on_close: called instead of destroying the window, so closing the single
        # visible window runs the app's controlled shutdown.
        self.on_close = on_close
        self._closing = False
        self._fade_jobs: list[str] = []
        self._anim_after = None
        self.on_command, self.on_stop, self.on_mute, self.on_pause = on_command, on_stop, on_mute, on_pause
        self.on_connect_project = on_connect_project
        self.monitors_provider = monitors_provider or (lambda: [])
        self.preview_ctl = preview or PreviewController(self.monitors_provider, mss_grabber)
        self.win = tk.Toplevel(root)
        self.win.title("JARVIS — Kontrol Merkezi")
        self.win.configure(bg=BG)
        self.win.geometry(
            pick_monitor_geometry(
                self.monitors_provider(), prefer_secondary=_prefer_secondary()
            )
        )
        self.win.minsize(980, 620)
        self._phase = 0.0
        self._after = None
        self._preview_on = tk.BooleanVar(value=False)
        self._monitor_choice = tk.StringVar(value="1")
        self._preview_img = None
        self._build()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self._tick()
        self._animate()

    # ── layout ──────────────────────────────────────────────────────────────
    def _frame(self, parent, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        tk.Label(outer, text=title.upper(), bg=PANEL, fg=CYAN, font=("Segoe UI Semibold", 9), anchor="w") \
            .pack(fill="x", padx=10, pady=(8, 2))
        return outer

    def _listbox(self, parent, height=6) -> tk.Listbox:
        box = tk.Listbox(parent, bg=PANEL, fg=TEXT, selectbackground=CYAN_DIM, relief="flat", height=height,
                         highlightthickness=0, font=("Segoe UI", 9), activestyle="none")
        box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        return box

    def _build(self) -> None:
        win = self.win
        win.columnconfigure(1, weight=1)
        win.rowconfigure(2, weight=1)
        style = ttk.Style(win)
        style.theme_use("clam")
        style.configure("Horizontal.TProgressbar", troughcolor=BG, background=CYAN, bordercolor=EDGE,
                        lightcolor=CYAN, darkcolor=CYAN)
        style.configure("TCombobox", fieldbackground=BG, background=EDGE, foreground=TEXT)
        # pending-approval banner (row 0): hidden until an approval waits
        self._build_approval_banner()
        # status strip
        self._build_top_bar()
        self._build_nav()
        self.page_host = tk.Frame(win, bg=BG)
        self.page_host.grid(row=2, column=1, sticky="nsew")
        self.page_host.columnconfigure(0, weight=1)
        self.page_host.rowconfigure(0, weight=1)
        self.pages: dict[str, tk.Frame] = {}
        # Command Center page: the existing three-column content, unchanged
        cc = tk.Frame(self.page_host, bg=BG)
        self.pages["command_center"] = cc
        cc.columnconfigure(1, weight=1)
        cc.rowconfigure(0, weight=1)
        self.res_label = tk.Label(win, text="", bg=BG, fg=MUTED, font=("Consolas", 9),
                                  anchor="w")
        self.res_label.grid(row=4, column=0, columnspan=2, sticky="ew", padx=12,
                            pady=(0, 6))
        # left panel
        left = tk.Frame(cc, bg=BG)
        left.grid(row=0, column=0, sticky="ns", padx=(10, 5), pady=8)
        self._left_panel = left
        self.chat_box = self._lbl_list(left, "Sohbet geçmişi", 9, width=34)
        self.prev_box = self._lbl_list(left, "Önceki görevler", 5, width=34)
        self.proj_box = self._lbl_list(left, "Projeler ve proje hafızası", 6, width=34)
        sk = self._frame(left, "Skill / araçlar")
        self.skill_box = self._listbox(sk, 4)
        row = tk.Frame(sk, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(0, 8))
        for text, cmd in (("Onayla", self._approve_skill), ("Engelle", self._block_skill)):
            tk.Button(row, text=text, command=cmd, bg=EDGE, fg=TEXT, relief="flat").pack(side="left", padx=(0, 6))
        sk.pack(fill="x", pady=3)
        mem = self._frame(left, "Hafıza — onay bekleyen öğrenilenler")
        self.mem_box = self._listbox(mem, 4)
        mrow = tk.Frame(mem, bg=PANEL)
        mrow.pack(fill="x", padx=8, pady=(0, 8))
        for text, cmd in (("Onayla", self._approve_memory), ("Sil", self._delete_memory)):
            tk.Button(mrow, text=text, command=cmd, bg=EDGE, fg=TEXT, relief="flat").pack(side="left", padx=(0, 6))
        mem.pack(fill="x", pady=3)
        rou = self._frame(left, "Rutinler (L3)")
        self.routine_box = self._listbox(rou, 3)
        rrow = tk.Frame(rou, bg=PANEL)
        rrow.pack(fill="x", padx=8, pady=(0, 8))
        for text, cmd in (("Onayla", self._approve_routine), ("Durdur", self._disable_routine),
                          ("Sil", self._delete_routine)):
            tk.Button(rrow, text=text, command=cmd, bg=EDGE, fg=TEXT, relief="flat").pack(side="left", padx=(0, 6))
        rou.pack(fill="x", pady=3)
        prow = tk.Frame(left, bg=BG)
        prow.pack(fill="x")
        for text, cmd in (("Projeyi etkinleştir", self._activate_selected_project),
                          ("Bağlantıyı kaldır", self._disconnect_selected_project)):
            tk.Button(prow, text=text, command=cmd, bg=EDGE, fg=TEXT, relief="flat").pack(side="left", padx=(0, 6))
        # center: orb + workspace
        center = tk.Frame(cc, bg=BG)
        center.grid(row=0, column=1, sticky="nsew", padx=5, pady=8)
        center.rowconfigure(1, weight=1)
        center.columnconfigure(0, weight=1)
        self.orb = tk.Canvas(center, bg=BG, height=210, highlightthickness=0)
        self.orb.grid(row=0, column=0, sticky="ew")
        ws = self._frame(center, "Çalışma alanı — monitör / pencere")
        ws.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        ctl = tk.Frame(ws, bg=PANEL)
        ctl.pack(fill="x", padx=8)
        tk.Label(ctl, text="Monitör:", bg=PANEL, fg=MUTED).pack(side="left")
        self.monitor_menu = ttk.Combobox(ctl, textvariable=self._monitor_choice, width=4, state="readonly", values=["1"])
        self.monitor_menu.pack(side="left", padx=6)
        self.monitor_menu.bind("<<ComboboxSelected>>", lambda _e: self._on_monitor_change())
        tk.Checkbutton(ctl, text="Canlı önizleme (varsayılan kapalı)", variable=self._preview_on, bg=PANEL, fg=TEXT,
                       selectcolor=BG, activebackground=PANEL, command=self._toggle_preview).pack(side="left", padx=8)
        tk.Button(ctl, text="Pencereyi bu monitöre taşı", command=self._move_to_choice, bg=EDGE, fg=TEXT,
                  relief="flat").pack(side="left", padx=4)
        self.preview = tk.Label(ws, bg=BG, fg=MUTED, text="Önizleme kapalı. Etkinleştirirseniz seçili monitörün küçük "
                                "bir görüntüsü yalnızca bu pencerede gösterilir; kaydedilmez, gönderilmez.")
        self.preview.pack(fill="both", expand=True, padx=8, pady=8)
        # right panel: tabs (tasks / tools / logs) + approvals always visible
        right = tk.Frame(cc, bg=BG)
        right.grid(row=0, column=2, sticky="ns", padx=(5, 10), pady=8)
        self._right_panel = right
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="x", pady=3)
        tasks_tab, tools_tab, logs_tab = (tk.Frame(self.tabs, bg=PANEL) for _ in range(3))
        self.tabs.add(tasks_tab, text="Görevler")
        self.tabs.add(tools_tab, text="Araçlar")
        self.tabs.add(logs_tab, text="Loglar")
        tk.Label(tasks_tab, text="AKTİF", bg=PANEL, fg=CYAN, font=("Segoe UI Semibold", 8),
                 anchor="w").pack(fill="x", padx=8, pady=(6, 0))
        self.task_box = self._listbox(tasks_tab, 5)
        tk.Label(tasks_tab, text="KUYRUK / YARIDA KALAN", bg=PANEL, fg=CYAN,
                 font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", padx=8)
        self.queue_box = self._listbox(tasks_tab, 3)
        self.progress = ttk.Progressbar(tasks_tab, maximum=100)
        self.progress.pack(fill="x", padx=8)
        self.step_label = tk.Label(tasks_tab, text="", bg=PANEL, fg=MUTED, justify="left", wraplength=300,
                                   anchor="w")
        self.step_label.pack(fill="x", padx=8, pady=4)
        buttons = tk.Frame(tasks_tab, bg=PANEL)
        buttons.pack(fill="x", padx=8, pady=(0, 8))
        for text, cmd in (("Duraklat/Devam", self._pause_selected), ("İptal", self._cancel_selected),
                          ("İzin paketi", self._grant_selected)):
            tk.Button(buttons, text=text, command=cmd, bg=EDGE, fg=TEXT, relief="flat") \
                .pack(side="left", padx=(0, 6))
        self.task_box.bind("<<ListboxSelect>>", lambda _e: self._show_steps())
        self.queue_box.bind("<<ListboxSelect>>", lambda _e: self._show_steps())
        tk.Label(tools_tab, text="ÇALIŞAN ARAÇLAR", bg=PANEL, fg=CYAN, font=("Segoe UI Semibold", 8),
                 anchor="w").pack(fill="x", padx=8, pady=(6, 0))
        self.tools_box = self._listbox(tools_tab, 4)
        tk.Label(tools_tab, text="ARAÇ GEÇMİŞİ", bg=PANEL, fg=CYAN, font=("Segoe UI Semibold", 8),
                 anchor="w").pack(fill="x", padx=8)
        self.hist_box = self._listbox(tools_tab, 6)
        self.log_box = self._listbox(logs_tab, 11)
        self.appr_box = self._lbl_list(right, "Onay bekleyenler", 3, width=40)
        # bottom control bar
        bar = tk.Frame(win, bg=PANEL, highlightbackground=EDGE, highlightthickness=1)
        bar.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 10))
        self.entry = tk.Entry(bar, bg=BG, fg=TEXT, insertbackground=CYAN, relief="flat", font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, padx=10, pady=10)
        self.entry.bind("<Return>", self._submit)
        # Emergency Stop: far right, filled red, larger than every other control and
        # separated by a gap + divider.  ONE click (or F12) runs it at once: no
        # delay, no modal, no second confirmation.
        self.stop_button = tk.Button(
            bar, text="⏹  ACİL DURDUR  (F12)", command=self._emergency_stop,
            bg=theme.DANGER, fg=theme.ON_DANGER, activebackground="#FF8A93",
            activeforeground=theme.ON_DANGER, relief="flat", bd=0, cursor="hand2",
            font=(theme.FONT, 12, "bold"), padx=26, pady=12)
        self.stop_button.pack(side="right", padx=(16, 10), pady=8)
        self.stop_divider = tk.Frame(bar, bg=theme.EDGE, width=2)
        self.stop_divider.pack(side="right", fill="y", padx=(28, 0), pady=6)
        for text, cmd, colour in (("Mikrofon", self.on_mute, CYAN), ("Duraklat", self.on_pause, CYAN),
                                  ("Dosya ekle", self._pick_files, CYAN),
                                  ("Proje bağla", self._connect_project, CYAN)):
            tk.Button(bar, text=text, command=cmd or (lambda: None), bg=EDGE, fg=colour, relief="flat",
                      font=("Segoe UI Semibold", 9)).pack(side="left", padx=4, pady=10)
        self.win.bind("<F12>", lambda _e: self._emergency_stop())
        self.page_manager = PageManager(
            self.win, self.page_host, self.vm, self.pages,
            on_connect_project=self._connect_project)
        self.tray = Tray()
        self.settings_page = SettingsPage(
            self.page_host, self.vm, monitors_provider=self.monitors_provider,
            on_move_monitor=self.move_to_monitor, on_saved=self._settings_saved)
        self.apply_layout()
        for sequence in ("<Control-k>", "<Control-K>"):
            self.win.bind(sequence, self.open_palette)
        self.pages["settings"] = self.settings_page
        self._build_placeholder_pages()
        self.show_page(nav.DEFAULT_PAGE)
        self._enable_drop()
        for sequence in ("<Key>", "<Button-1>"):
            self.win.bind(sequence, lambda _e: self.preview_ctl.touch(), add="+")

    # ── shell: top bar, navigation, pages (HUD V2.1 phase A) ─────────────────
    def _build_top_bar(self) -> None:
        bar = tk.Frame(self.win, bg=theme.SECONDARY, highlightbackground=EDGE,
                       highlightthickness=1)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(8, 0))
        self.top_bar = bar
        tk.Label(bar, text="JARVIS", bg=theme.SECONDARY, fg=CYAN,
                 font=(theme.FONT, 11, "bold")).pack(side="left", padx=(12, 8), pady=6)
        self.health_label = tk.Label(bar, text="● …", bg=theme.SECONDARY, fg=MUTED,
                                     font=(theme.FONT, 10, "bold"), cursor="hand2")
        self.health_label.pack(side="left", padx=8)
        self.health_label.bind("<Button-1>", lambda _e: self._show_component_details())
        self.clock_label = tk.Label(bar, text="", bg=theme.SECONDARY, fg=TEXT,
                                    font=(theme.FONT, 10))
        self.clock_label.pack(side="right", padx=12)
        self.gear_button = self._top_button("⚙", lambda: self.show_page("settings"))
        self.bell_button = self._top_button("🔔", self.open_tray)
        self.search_button = self._top_button("🔍  Ara  Ctrl+K", self.open_palette)
        self.status = tk.Label(bar, text="", bg=theme.SECONDARY, fg=MUTED,
                               font=(theme.FONT_MONO, 9), anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=8)

    def _settings_saved(self, saved: list[str]) -> None:
        self.apply_layout()
        self.notify("ok", f"Ayarlar kaydedildi ({len(saved)})")

    def _top_button(self, text: str, command) -> tk.Button:
        button = tk.Button(
            self.top_bar, text=text, command=command, relief="flat", bd=0,
            bg=theme.PANEL, fg=TEXT, activebackground=theme.EDGE,
            activeforeground=TEXT, font=(theme.FONT, 9), padx=10, pady=3,
            cursor="hand2",
        )  # fmt: skip
        button.pack(side="right", padx=3, pady=5)
        return button

    # ── notifications, search, layout (phase D/E) ───────────────────────────
    def notify(self, level: str, title: str, detail: str = "") -> None:
        self.tray.add(level, title, detail)
        self._update_bell()

    def _update_bell(self) -> None:
        count = self.tray.unread()
        colour = overlays.LEVEL_COLOUR.get(self.tray.worst_unread(), TEXT)
        self.bell_button.config(
            text=f"🔔 {count}" if count else "🔔", fg=colour if count else TEXT
        )

    def _poll_notifications(self, *, force: bool = False) -> None:
        self._poll_n = getattr(self, "_poll_n", -1) + 1
        if not force and self._poll_n % 5:  # audit files are re-read: every 5th tick
            return
        try:
            from core.audit import read_events

            rows = read_events(self.vm.audit_dir(), limit=60, days=1)
        except Exception:
            return  # tray keeps the local notes; audit unreadable -> no fake ones
        self.tray.absorb(from_audit(rows))
        self._update_bell()

    def open_tray(self) -> None:
        window = getattr(self, "_tray_window", None)
        if window is not None and window.win.winfo_exists():
            window.win.lift()
            return
        self._poll_notifications(force=True)

        def closed() -> None:
            self._update_bell()

        self._tray_window = overlays.TrayWindow(self.win, self.tray, closed)
        self.tray.mark_read()
        self._update_bell()

    def open_palette(self, _event=None) -> str:
        window = getattr(self, "_palette", None)
        if window is not None and window.win.winfo_exists():
            window.entry.focus_set()
            return "break"
        try:
            names = list(self.vm.runtime.registry.names())
        except Exception:
            names = []
        self._palette = overlays.Palette(self.win, search.build_index(names), self._go)
        return "break"

    def _go(self, hit: search.Hit) -> None:
        if hit.kind == "setting":
            self.show_page("settings")
            self.settings_page.ensure_loaded()
            self.settings_page.show_section(hit.target)
        else:
            self.show_page(hit.target)

    def apply_layout(self, _saved=None) -> None:
        """Show/hide the Command Center side panels (Settings > Appearance)."""
        try:
            from app_config import get_app_config_value

            show = {
                "left": bool(get_app_config_value("hud_show_left_panel", True)),
                "right": bool(get_app_config_value("hud_show_right_panel", True)),
            }
        except Exception:
            show = {"left": True, "right": True}
        for side, panel in (("left", self._left_panel), ("right", self._right_panel)):
            if show[side]:
                panel.grid()
            else:
                panel.grid_remove()

    def _fade_in(self, page: tk.Misc) -> None:
        """Short heading colour fade (no layout change, so it can't flicker)."""
        heading = getattr(page, "title", None) or getattr(page, "heading", None)
        if not isinstance(heading, tk.Label) or self._closing:
            return
        for job in self._fade_jobs:  # a quick page switch cancels the older fade
            self.win.after_cancel(job)
        self._fade_jobs = [
            self.win.after(70 * i, lambda c=colour, h=heading: self._tint(h, c))
            for i, colour in enumerate([theme.PRIMARY, theme.ELECTRIC, TEXT])
        ]

    def _tint(self, label: tk.Label, colour: str) -> None:
        if not self._closing and label.winfo_exists():
            label.config(fg=colour)

    def _build_nav(self) -> None:
        side = tk.Frame(self.win, bg=theme.SECONDARY, width=NAV_WIDTH,
                        highlightbackground=EDGE, highlightthickness=1)
        side.grid(row=2, column=0, sticky="ns", padx=(10, 0), pady=8)
        side.grid_propagate(False)
        self.nav_frame = side
        self.nav_buttons: dict[str, tk.Button] = {}
        for item in nav.NAV_ITEMS:
            label = item.title if item.implemented else f"{item.title}  ·  yakında"
            button = tk.Button(
                side, text=label, anchor="w", relief="flat", bd=0, padx=14, pady=7,
                bg=theme.SECONDARY, fg=TEXT if item.implemented else MUTED,
                activebackground=theme.PANEL, activeforeground=TEXT,
                font=(theme.FONT, 10), command=lambda k=item.key: self.show_page(k))
            button.pack(fill="x", padx=6, pady=1)
            self.nav_buttons[item.key] = button
        self.current_page = ""

    def _build_placeholder_pages(self) -> None:
        for item in nav.NAV_ITEMS:
            if item.key in self.pages:
                continue
            page = tk.Frame(self.page_host, bg=BG)
            tk.Label(page, text=item.title, bg=BG, fg=TEXT,
                     font=(theme.FONT, 16, "bold")).pack(anchor="w", padx=24, pady=(24, 4))
            tk.Label(page, text=item.purpose, bg=BG, fg=MUTED,
                     font=(theme.FONT, 10)).pack(anchor="w", padx=24)
            tk.Label(
                page, justify="left", wraplength=620, bg=BG, fg=theme.WARNING,
                font=(theme.FONT, 10),
                text="Not implemented — bu sayfa henüz yapılmadı (HUD V2.1 sonraki "
                     "aşaması). Gerçek veri bağlanmadan sahte içerik gösterilmez; "
                     "onay bandı ve alt kontrol çubuğu bu sayfada da çalışır."
            ).pack(anchor="w", padx=24, pady=16)
            self.pages[item.key] = page

    def show_page(self, key: str) -> None:
        """Swap the visible page inside the SAME window (never opens a window)."""
        if key not in self.pages:
            return
        for name, page in self.pages.items():
            if name == key:
                page.grid(row=0, column=0, sticky="nsew")
                if key != self.current_page:
                    self._fade_in(page)
            else:
                page.grid_remove()
        self.current_page = key
        if key == "settings":
            self.settings_page.ensure_loaded()
        manager = getattr(self, "page_manager", None)
        if manager is not None and key in manager.data_pages:
            manager.refresh(key, force=True)
        for name, button in self.nav_buttons.items():
            item = nav.item(name)
            built = item is not None and item.implemented
            active = name == key
            button.config(bg=theme.PRIMARY if active else theme.SECONDARY,
                          fg=TEXT if active or built else MUTED)

    def _refresh_health(self) -> None:
        data = self.vm.component_status()
        overall = data["overall"]
        self._component_lines = [
            f"{c.label}: {c.state} — {c.detail}" for c in data["components"]]
        self.health_label.config(
            text=f"● {overall.label}", fg=theme.LEVEL_COLOR.get(overall.level, MUTED))
        self.clock_label.config(text=time.strftime("%d.%m.%Y  %H:%M"))

    def _show_component_details(self) -> None:
        lines = getattr(self, "_component_lines", [])
        messagebox.showinfo("Sistem durumu (bileşen bazlı)",
                            "\n".join(lines) or "Veri yok", parent=self.win)

    def _emergency_stop(self) -> None:
        """Immediate: no confirmation, no delay, never raises into Tk."""
        if self.on_stop is None:
            return
        try:
            self.on_stop()
        except Exception as exc:  # the stop path must not break the HUD
            self.status.config(text=f"Acil durdurma hatası: {type(exc).__name__}", fg=RED)
            self.notify("error", "Acil durdurma başarısız", type(exc).__name__)
            return
        self.notify("warn", "Acil durdurma tetiklendi")

    # ── pending approvals (HUD click is the only approval channel) ───────────
    def _build_approval_banner(self) -> None:
        banner = tk.Frame(self.win, bg=AMBER, highlightbackground=RED,
                          highlightthickness=2)
        self.approval_banner = banner
        font = ("Segoe UI Semibold", 10)
        self.approval_text = tk.Label(banner, text="", bg=AMBER, fg=theme.ON_WARNING,
                                      anchor="w", justify="left", wraplength=760,
                                      font=font)
        self.approval_text.pack(side="left", fill="x", expand=True, padx=10, pady=6)
        self.approval_deny_btn = tk.Button(
            banner, text="REDDET", bg=EDGE, fg=RED, relief="flat", font=font,
            width=10, command=lambda: self._answer_approval(False))
        self.approval_allow_btn = tk.Button(
            banner, text="ONAYLA", bg=EDGE, fg=GREEN, relief="flat", font=font,
            width=10, command=lambda: self._answer_approval(True))
        self.approval_detail_btn = tk.Button(
            banner, text="DETAY", bg=EDGE, fg=TEXT, relief="flat", font=font,
            width=8, command=self._show_approval_detail)
        self.approval_deny_btn.pack(side="right", padx=(4, 10), pady=6)
        self.approval_allow_btn.pack(side="right", padx=4, pady=6)
        self.approval_detail_btn.pack(side="right", padx=4, pady=6)
        self._banner_request_id = ""

    def _show_approval_detail(self) -> None:
        items = self.vm.pending_approval_items()
        if items:
            overlays.approval_detail(self.win, items[0])

    def refresh_approvals(self) -> None:
        """Show the oldest pending approval in the banner (on every change and tick)."""
        items = self.vm.pending_approval_items()
        if not items:
            self._banner_request_id = ""
            if self.approval_banner.winfo_manager():
                self.approval_banner.grid_remove()
            return
        first = items[0]
        if first["id"] != self._banner_request_id:
            self.notify("warn", f"Onay bekleniyor: {first['title']}")
        self._banner_request_id = first["id"]
        extra = f"  (+{len(items) - 1} bekleyen daha)" if len(items) > 1 else ""
        lines = str(first["detail"]).splitlines()[:2]
        self.approval_text.config(
            text=f"⚠ ONAY BEKLENİYOR: {first['title']}{extra}\n"
                 + ("  ".join(lines) + "\n" if lines else "")
                 + "Sesli 'evet' geçerli değildir — ONAYLA düğmesine basın.")
        if not self.approval_banner.winfo_manager():
            self.approval_banner.grid(row=0, column=0, columnspan=2, sticky="ew",
                                      padx=10, pady=(8, 0))

    def _answer_approval(self, approved: bool) -> None:
        request_id = self._banner_request_id
        if request_id:
            self.vm.resolve_approval(request_id, approved)
        self.refresh_approvals()

    def _lbl_list(self, parent, title, height, width=30) -> tk.Listbox:
        frame = self._frame(parent, title)
        frame.pack(fill="x", pady=3)
        box = self._listbox(frame, height)
        box.config(width=width)
        return box

    # ── actions ─────────────────────────────────────────────────────────────
    def _submit(self, _event=None) -> None:
        text = self.entry.get().strip()
        if text and self.on_command:
            self.entry.delete(0, "end")
            self.on_command(self.vm.compose_command(text))

    # attachments: picker and drag-and-drop both end in ``attach``; read on send
    def _pick_files(self) -> None:
        paths = filedialog.askopenfilenames(parent=self.win, title="Eklenecek dosyaları seç")
        if paths:
            self.attach(list(paths))

    def attach(self, paths) -> None:
        accepted, rejected = self.vm.attach_files(paths)
        if accepted:
            self.add_chat(
                f"SYS: {len(accepted)} dosya eklendi; komutu gönderdiğinizde içeriği "
                "okunup Agent'a iletilir (çalışma alanı genişlemez).")
        if rejected:
            errors = self.vm.attach_errors
            reasons = sorted({errors.get(p, "reddedildi") for p in rejected})
            self.add_chat(
                f"SYS: {len(rejected)} dosya eklenemedi ({'; '.join(reasons)}).")

    def _on_drop(self, data: str) -> None:
        self.attach(parse_drop_paths(data))

    def _enable_drop(self) -> None:
        """Drag-and-drop needs the optional tkdnd package; without it only the picker works."""
        self.drop_enabled = False
        try:
            interp = self.win.tk
            interp.call("package", "require", "tkdnd")
            command = interp.createcommand(f"jarvis_drop_{id(self)}", self._on_drop)
            interp.call("tkdnd::drop_target", "register", self.win._w, "DND_Files")  # pyright: ignore[reportAttributeAccessIssue]
            interp.call("bind", self.win._w, "<<Drop:DND_Files>>", f"{command} %D")  # pyright: ignore[reportAttributeAccessIssue]
            self.drop_enabled = True
        except Exception:
            self.drop_enabled = False

    def _selected_task_id(self) -> str | None:
        sel = self.task_box.curselection()
        tasks = getattr(self, "_active", [])
        return tasks[sel[0]]["id"] if sel and sel[0] < len(tasks) else None

    def _selected_any_id(self) -> str | None:
        """Active task first, otherwise a queued / interrupted one."""
        job_id = self._selected_task_id()
        if job_id:
            return job_id
        sel = self.queue_box.curselection()
        rows = getattr(self, "_queue", [])
        return rows[sel[0]]["id"] if sel and sel[0] < len(rows) else None

    def _cancel_selected(self) -> None:
        job_id = self._selected_any_id()
        if job_id:
            self.vm.cancel(job_id)
            self._refresh()

    def _grant_selected(self) -> None:
        """L2: pre-approve the mission's covered `write` calls (30 dk, 20 çağrı, proje klasörü içinde)."""
        job_id = self._selected_any_id()
        if not job_id:
            return
        tools = self.vm.grant_candidates(job_id)
        if not self.vm.autonomy()["grants_enabled"]:
            messagebox.showinfo("İzin paketi", "Görev paketi izni yalnızca otonomi L2 ve strict_writes açıkken "
                                "verilebilir.", parent=self.win)
            return
        if tools and messagebox.askyesno(
                "İzin paketi", "Bu görev için şu 'write' araçlar 30 dk / 20 çağrı boyunca, yalnızca bağlı proje "
                f"klasörlerinde onaysız çalışsın mı?\n\n{', '.join(tools)}\n\nYüksek riskli, kritik ve dış etkili "
                "işlemler (silme, mesaj gönderme, yayın) her zaman ayrıca onay ister. Güvenilmeyen içerik "
                "okunursa veya acil durdurulursa izin kalkar.", default="no", parent=self.win):
            result = self.vm.grant_issue(job_id)
            messagebox.showinfo("İzin paketi", result["message"], parent=self.win)
            self._refresh()
        elif not tools:
            messagebox.showinfo("İzin paketi", "Planda izin paketine alınabilecek 'write' araç yok.", parent=self.win)

    def _pause_selected(self) -> None:
        """Toggle: pause a running goal, resume a paused or interrupted one."""
        job_id = self._selected_any_id()
        if not job_id:
            return
        detail = self.vm.task_detail(job_id) or {}
        if detail.get("paused") or detail.get("status") == "interrupted":
            self.vm.resume(job_id)
        else:
            self.vm.pause(job_id)
        self._refresh()

    def _show_steps(self) -> None:
        job_id = self._selected_any_id()
        detail = self.vm.task_detail(job_id) if job_id else None
        if not detail:
            return
        self.progress["value"] = detail["progress"] * 100
        steps = " → ".join(f"{s['tool']} ({s['status']})" for s in detail["steps"])
        head = f"{detail['state']}{' · duraklatıldı' if detail['paused'] else ''}"
        lines = [head + (f" — {detail['message']}" if detail["message"] else "")]
        if steps:
            lines.append("Adımlar: " + steps)
        if detail["error"]:
            lines.append("Hata: " + str(detail["error"]))
        self.step_label.config(text="\n".join(lines))

    def _selected_skill(self) -> str | None:
        sel = self.skill_box.curselection()
        skills = getattr(self, "_skills", [])
        return skills[sel[0]]["name"] if sel and sel[0] < len(skills) else None

    def _approve_skill(self) -> None:
        name = self._selected_skill()
        if name and messagebox.askyesno("Skill onayı", f"'{name}' skill'i onaylansın mı?\n\n"
                                           f"{self.vm.skill_report(name)}\n\n"
                                           "İçeriği (SKILL.md) yalnızca yönerge olarak kullanılır; kod çalıştırmaz.",
                                           default="no", parent=self.win):
            self.vm.approve_skill(name)
            self._refresh()

    def _selected_routine(self) -> dict | None:
        sel = self.routine_box.curselection()
        items = getattr(self, "_routines", [])
        return items[sel[0]] if sel and sel[0] < len(items) else None

    def _approve_routine(self) -> None:
        item = self._selected_routine()
        if item and messagebox.askyesno(
                "Rutin onayı", f"'{item['name']}' her {item['every_minutes']} dk, günde en çok "
                f"{item['max_runs_per_day']} kez şu araçları gözetimsiz çalıştırsın mı?\n\n"
                f"{', '.join(item['tools'])}\n\nYalnızca okuma ve geri alınabilir yazma araçları; "
                "üç hatada kendiliğinden durur, acil durdurmada çalışmaz.", default="no", parent=self.win):
            self.vm.routine_approve(item["id"])
            self._refresh()

    def _disable_routine(self) -> None:
        item = self._selected_routine()
        if item:
            self.vm.routine_disable(item["id"])
            self._refresh()

    def _delete_routine(self) -> None:
        item = self._selected_routine()
        if item and messagebox.askyesno("Rutin silme", f"'{item['name']}' silinsin mi?", default="no",
                                        parent=self.win):
            self.vm.routine_delete(item["id"])
            self._refresh()

    def _selected_memory(self) -> dict | None:
        sel = self.mem_box.curselection()
        items = getattr(self, "_memory", [])
        return items[sel[0]] if sel and sel[0] < len(items) else None

    def _approve_memory(self) -> None:
        item = self._selected_memory()
        if item and messagebox.askyesno("Hafıza onayı", f"Güvenilir kayıt olarak saklansın mı?\n\n{item['value'][:300]}",
                                        default="no", parent=self.win):
            self.vm.memory_approve(item["scope"], item["key"])
            self._refresh()

    def _delete_memory(self) -> None:
        item = self._selected_memory()
        if item and messagebox.askyesno("Hafıza silme", f"Bu kayıt silinsin mi?\n\n{item['value'][:300]}",
                                        default="no", parent=self.win):
            self.vm.memory_delete(item["scope"], item["key"])
            self._refresh()

    def _block_skill(self) -> None:
        name = self._selected_skill()
        if name:
            self.vm.block_skill(name)
            self._refresh()

    def _connect_project(self) -> None:
        folder = filedialog.askdirectory(parent=self.win, title="Proje klasörünü seç")
        if not folder:
            return
        if self.on_connect_project:
            self.add_chat(self.on_connect_project(folder))
        else:
            ok, message = self.vm.connect_workspace(folder)
            self.add_chat(("SYS: " if ok else "SYS: Proje bağlanamadı: ") + message)

    def _selected_workspace(self) -> str | None:
        sel = self.proj_box.curselection()
        row = self.proj_box.get(sel[0]) if sel else ""
        return row[2:].strip() if row.startswith("📁 ") else None

    def _activate_selected_project(self) -> None:
        path = self._selected_workspace()
        if path and not self.vm.activate_project(os.path.basename(path)):
            self.add_chat("SYS: Proje etkinleştirilemedi (bağlı bir çalışma alanı seçin).")
        self._refresh()

    def _disconnect_selected_project(self) -> None:
        path = self._selected_workspace()
        if path and self.vm.disconnect_workspace(path):
            self.add_chat("SYS: Çalışma alanı bağlantısı kaldırıldı (dosyalara dokunulmadı).")
        self._refresh()

    # ── monitors / preview ──────────────────────────────────────────────────
    def _choice(self) -> int:
        try:
            return int(self._monitor_choice.get() or 1)
        except ValueError:
            return 1

    def move_to_monitor(self, index: int) -> None:
        target = next((m for m in self.monitors_provider() if m.index == int(index)), None)
        if target is None:
            self.add_chat(f"SYS: Monitör {index} bulunamadı.")
            return
        self.win.geometry(pick_monitor_geometry([target]))

    def _move_to_choice(self) -> None:
        self.move_to_monitor(self._choice())

    def _toggle_preview(self) -> None:
        """Checkbox handler: the controller is the single source of truth."""
        if self._preview_on.get():
            ok, message = self.preview_ctl.enable(self._choice())
            if not ok:
                self._preview_on.set(False)
                self.preview.config(image="", text=message)
        else:
            self.preview_ctl.disable("Kullanıcı kapattı.")
            self._clear_preview("Önizleme kapalı.")

    def _on_monitor_change(self) -> None:
        if self.preview_ctl.enabled:
            ok, message = self.preview_ctl.enable(self._choice())
            if not ok:
                self._preview_on.set(False)
                self._clear_preview(message)

    def _clear_preview(self, text: str) -> None:
        self._preview_img = None
        self.preview.config(image="", text=text)

    def add_chat(self, text: str) -> None:
        self.vm.add_chat(text)

    # ── refresh ─────────────────────────────────────────────────────────────
    def _refresh(self) -> None:
        vm = self.vm
        self._fill(self.chat_box, list(vm.chat)[-30:], see_end=True)
        self._active = vm.active_tasks()
        self._fill(self.task_box, [f"{t['goal'][:34]} — {t['status_tr']} %{int(t['progress'] * 100)}" for t in self._active])
        self._queue = vm.queued_tasks() + vm.recoverable_tasks()
        self._fill(self.queue_box, [
            f"{'↻' if t['status'] == 'interrupted' else '#' + str(t.get('priority', '-'))} "
            f"{t['goal'][:34]} — {t['status_tr']}" for t in self._queue])
        self._fill(self.tools_box, [f"⚙ {t['tool']}" for t in vm.active_tools()] or ["(çalışan araç yok)"])
        self._fill(self.hist_box, [f"{h['status']:<10} {h['tool']}" for h in vm.tool_history(20)])
        self._fill(self.log_box, vm.logs(60), see_end=True)
        self._fill(self.prev_box, [f"{t['status_tr']:<10} {t['goal'][:30]}" for t in vm.previous_tasks()])
        proj = vm.projects()
        self._fill(self.proj_box, [f"Aktif proje: {proj['active']}"] + [f"📁 {w}" for w in proj["workspaces"]]
                   + vm.project_memory())
        self._routines = vm.routines()
        self._fill(self.routine_box, [f"{r['name']} [{r['state']}] her {r['every_minutes']} dk"
                                      for r in self._routines] or ["(rutin yok)"])
        self._memory = vm.memory_pending()
        self._fill(self.mem_box, [f"? {m['value'][:48]}" for m in self._memory] or ["(onay bekleyen kayıt yok)"])
        self._skills = vm.skills()
        self._fill(self.skill_box, [f"{s['name']} [{s['state']}]" + (" ⚠" if s["warnings"] else "") for s in self._skills])
        self._fill(self.appr_box, [f"⏳ {title}" for title, _d in vm.pending_approvals()] or ["(bekleyen onay yok)"])
        self.refresh_approvals()
        s = vm.status()
        mons = self.monitors_provider()
        self.monitor_menu.config(values=[str(m.index) for m in mons] or ["1"])
        self.status.config(
            text=f"Durum: {s['state']} ({s['connection']['label']})  |  Aktif görev: {s['active']}  |  "
                 f"Onay: {s['approvals']}  |  "
                 f"Token bütçesi: %{int(s['budget_ratio'] * 100)} ({s['budget_level']})  |  Monitör: {len(mons)}  |  {s['time']}",
            fg={"warn": AMBER, "stop": RED}.get(s["budget_level"], MUTED))
        self.res_label.config(text=format_resources(s["resources"]),
                              fg=AMBER if s["resources"].get("stale") else MUTED)
        self._refresh_health()
        self._poll_notifications()
        self.page_manager.refresh(self.current_page)
        self._update_preview()

    @staticmethod
    def _fill(box: tk.Listbox, rows: list[str], see_end: bool = False) -> None:
        current = list(box.get(0, "end"))
        if current == rows:
            return
        selected = [i for i in box.curselection() if i < len(rows)]  # keep the user's selection
        box.delete(0, "end")
        for row in rows:
            box.insert("end", row)
        for index in selected:
            box.selection_set(index)
        if see_end:
            box.see("end")

    def _update_preview(self) -> None:
        ctl = self.preview_ctl
        if not ctl.enabled:
            if self._preview_on.get():  # the controller switched itself off (timeout, error...)
                self._preview_on.set(False)
                self._clear_preview(ctl.last_reason or "Önizleme kapalı.")
            elif self._preview_img is not None:
                self._clear_preview("Önizleme kapalı.")
            return
        frame = ctl.frame()
        if frame is None:
            self._preview_on.set(False)
            self._clear_preview(ctl.last_reason or "Önizleme kapalı.")
            return
        try:
            from PIL import Image, ImageTk
            size, pixels = frame
            image = Image.frombytes("RGB", size, pixels, "raw", "BGRX")
            image.thumbnail((max(200, self.preview.winfo_width() - 16),
                             max(120, self.preview.winfo_height() - 16)))
            self._preview_img = ImageTk.PhotoImage(image)
            self.preview.config(image=self._preview_img, text="")
        except Exception as exc:
            ctl.disable(f"Önizleme gösterilemedi ({type(exc).__name__}); kapatıldı.")
            self._preview_on.set(False)
            self._clear_preview(ctl.last_reason)

    def _tick(self) -> None:
        try:
            self._refresh()
        except Exception as exc:  # the HUD must never crash the assistant
            self.status.config(text=f"HUD yenileme hatası: {type(exc).__name__}", fg=RED)
        self._after = self.win.after(REFRESH_MS, self._tick)

    # ── orb + voice wave ────────────────────────────────────────────────────
    def _animate(self) -> None:
        c = self.orb
        c.delete("all")
        w, h = max(200, c.winfo_width()), max(120, c.winfo_height())
        state = str(self.vm.status()["state"])
        colour = STATE_COLOR.get(state, CYAN_DIM)
        self._phase += 0.18
        cx, cy = w / 2, h / 2 - 8
        active = state in ("SPEAKING", "LISTENING", "THINKING")
        base = 46 + (5 * math.sin(self._phase) if active else 0)
        for i, r in enumerate((base + 26, base + 12, base)):
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=colour if i else colour, width=1 + (i == 2) * 2)
        amp = {"SPEAKING": 16, "LISTENING": 7, "THINKING": 4}.get(state, 1)
        points = []
        for x in range(0, int(w), 6):
            y = cy + amp * math.sin(x / 14 + self._phase * 2) * math.sin(x / w * math.pi)
            points += [x, y]
        if len(points) >= 4:
            c.create_line(*points, fill=colour, width=2, smooth=True)
        c.create_text(cx, h - 14, text=state, fill=colour, font=("Segoe UI Semibold", 10))
        self._anim_after = self.win.after(60, self._animate)

    def close(self) -> None:
        """Window-close handler; with ``on_close`` set, delegates to app shutdown."""
        if self._closing:
            return
        self._closing = True
        for job in (self._after, self._anim_after, *self._fade_jobs):
            if job:
                try:
                    self.win.after_cancel(job)
                except tk.TclError:
                    pass
        self._after = self._anim_after = None
        self._fade_jobs = []
        self.preview_ctl.disable("Pencere kapandı.")
        with contextlib.suppress(Exception):
            self.vm.close()  # stops the resource sampler thread
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception as exc:
                print(f"[HUD] Kapanış geri çağrısı başarısız: "
                      f"{type(exc).__name__}: {exc}")
            return
        self.win.destroy()
