"""Settings V2.1 page: nine sections on the left, the selected section's form on
the right, Save / Restore defaults / Cancel at the bottom.

Same window, same theme tokens.  Real-device and external actions (microphone,
speaker, API connection test, location reset, key removal) always ask first.
"""

from __future__ import annotations

import platform
import queue
import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox, ttk
from typing import Any

from . import device_tools, settings_model as sm, theme

STATUS_COLOR = {
    sm.WORKING: theme.SUCCESS,
    sm.RESTART: theme.WARNING,
    sm.NOT_IMPLEMENTED: theme.MUTED,
    sm.UNAVAILABLE: theme.DANGER,
}


def info_lines(key: str, vm: Any, extra: dict[str, str] | None = None) -> list[str]:
    """Read-only current state for ``info`` fields, from real sources only."""
    from core import features

    extra = extra or {}
    if key == "theme":
        name = "Açık" if theme.MODE == "light" else "Koyu lacivert"
        return [f"{name} ({theme.BG}) · vurgu {theme.ELECTRIC}"]
    if key == "provider":
        return ["Gemini — uygulandı", "Diğer sağlayıcılar: Not implemented"]
    if key in ("policy_enforce", "audit_log"):
        on = features.is_enabled(key)
        return [f"{'Açık' if on else 'KAPALI'} (kaynak: {features.source(key)})"]
    if key == "approvals":
        try:
            state = vm.autonomy()
            return [
                f"Otonomi: {state['level']} · katı yazma: "
                f"{'açık' if state['strict_writes'] else 'kapalı'}"
            ]
        except Exception:
            return ["Unavailable: politika okunamadı"]
    if key == "windows_startup":
        return [f"Mevcut kayıt: {device_tools.windows_startup_state()} (salt okunur)"]
    if key == "monitors":
        try:
            from engines.system.monitors import list_monitors

            monitors = list_monitors()
        except Exception as exc:
            return [f"Unavailable: monitörler okunamadı ({type(exc).__name__})"]
        return [m.describe() for m in monitors] or ["Monitör algılanmadı"]
    if key == "audio_devices":
        return [extra.get("audio_devices", "Listelenmedi — 'Ses cihazlarını listele'.")]
    if key == "diagnostics":
        return diagnostics_lines(vm)
    return []


def diagnostics_lines(vm: Any) -> list[str]:
    from core import features

    lines = [
        f"Python {platform.python_version()} · Tk {tk.TkVersion} · {sys.platform}",
    ]
    try:
        import app_config

        lines.append(f"Yapılandırma: {app_config.USER_CONFIG_PATH}")
    except Exception:
        lines.append("Yapılandırma yolu: Unavailable")
    try:
        lines.append(f"Denetim dizini: {vm.audit_dir()}")
    except Exception:
        lines.append("Denetim dizini: Unavailable")
    try:
        for c in vm.component_status()["components"]:
            lines.append(f"{c.label}: {c.state} — {c.detail}")
    except Exception as exc:
        lines.append(f"Bileşen durumu: Unavailable ({type(exc).__name__})")
    for name in sorted(features.DEFAULTS):
        lines.append(
            f"özellik {name}: {'açık' if features.is_enabled(name) else 'kapalı'}"
            f" ({features.source(name)})"
        )
    return lines


class SettingsPage(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        vm: Any,
        *,
        store: sm.SettingsStore | None = None,
        monitors_provider: Callable[[], list] | None = None,
        on_move_monitor: Callable[[int], None] | None = None,
        on_saved: Callable[[list[str]], None] | None = None,
    ) -> None:
        super().__init__(parent, bg=theme.BG)
        self.vm = vm
        self.on_saved = on_saved
        self.store = store or sm.SettingsStore(audit=self._audit)
        self.monitors_provider = monitors_provider or (lambda: [])
        self.on_move_monitor = on_move_monitor
        self.section = sm.SECTIONS[0][0]
        self.baseline: dict[str, Any] = {}
        self.vars: dict[str, tk.Variable] = {}
        self.extra: dict[str, str] = {}
        self._wrap: list[tk.Label] = []
        self._traced: set[str] = set()
        self.cards: dict[str, tk.Frame] = {}
        self._results: queue.Queue = queue.Queue()
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self.loaded = False
        self._build_shell()

    def ensure_loaded(self) -> None:
        """Read the stores on first view only (UI-only mode never opens Settings)."""
        if not self.loaded:
            self.reload()

    # shell -----------------------------------------------------------------
    def _audit(self, event: str, **fields: Any) -> None:
        audit = getattr(getattr(self.vm, "agent_core", None), "audit", None)
        if audit is not None:
            audit.record(event, **fields)

    def _build_shell(self) -> None:
        side = tk.Frame(self, bg=theme.SECONDARY, width=190)
        side.grid(row=0, column=0, sticky="ns", padx=(18, 0), pady=14)
        side.grid_propagate(False)
        title = tk.Label(side, text="Settings", bg=theme.SECONDARY, fg=theme.TEXT,
                         font=(theme.FONT, 13, "bold"))  # fmt: skip
        title.pack(anchor="w", padx=12, pady=(12, 8))
        self.section_buttons: dict[str, tk.Button] = {}
        for key, title in sm.SECTIONS:
            button = tk.Button(
                side, text=title, anchor="w", relief="flat", bd=0, padx=12, pady=6,
                bg=theme.SECONDARY, fg=theme.TEXT, activebackground=theme.PANEL,
                activeforeground=theme.TEXT, font=(theme.FONT, 10),
                command=lambda k=key: self.show_section(k),
            )  # fmt: skip
            button.pack(fill="x", padx=6, pady=1)
            self.section_buttons[key] = button

        right = tk.Frame(self, bg=theme.BG)
        right.grid(row=0, column=1, sticky="nsew", padx=18, pady=14)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        self.heading = tk.Label(right, bg=theme.BG, fg=theme.TEXT, anchor="w",
                                font=(theme.FONT, 16, "bold"))  # fmt: skip
        self.heading.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.canvas = tk.Canvas(right, bg=theme.BG, highlightthickness=0)
        scroll = ttk.Scrollbar(right, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        scroll.grid(row=1, column=1, sticky="ns")
        self.form = tk.Frame(self.canvas, bg=theme.BG)
        self._window = self.canvas.create_window((0, 0), window=self.form, anchor="nw")
        self.canvas.bind("<Configure>", self._on_resize)
        self.form.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))

        bar = tk.Frame(right, bg=theme.SECONDARY)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.message = tk.Label(
            bar, text="", bg=theme.SECONDARY, fg=theme.MUTED, anchor="w",
            justify="left", font=(theme.FONT, 9, "bold"),
        )  # fmt: skip
        self.message.pack(side="left", fill="x", expand=True, padx=10, pady=8)
        self.cancel_button = self._bar_button(bar, "İptal", self.cancel)
        self.defaults_button = self._bar_button(
            bar, "Varsayılana Dön", self.restore_defaults
        )
        self.save_button = self._bar_button(bar, "Kaydet", self.save, primary=True)

    def _bar_button(self, bar, text, command, primary=False) -> tk.Button:
        button = tk.Button(
            bar, text=text, command=command, relief="flat", padx=14, pady=5,
            bg=theme.PRIMARY if primary else theme.EDGE, fg=theme.TEXT,
            font=(theme.FONT, 10, "bold"), disabledforeground=theme.MUTED,
        )  # fmt: skip
        button.pack(side="right", padx=(0, 8), pady=6)
        return button

    def _bind_wheel(self, on: bool) -> None:
        if on:
            self.canvas.bind_all("<MouseWheel>", self._wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event) -> None:
        self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _on_resize(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        for label in self._wrap:
            if label.winfo_exists():
                label.config(wraplength=max(220, event.width - 70))

    # state -----------------------------------------------------------------
    def reload(self) -> None:
        """Re-read every value from the real stores; drops all pending edits."""
        self.loaded = True
        self.baseline = self.store.load()
        for key, value in self.baseline.items():
            field = sm.BY_KEY[key]
            if field.kind == "secret":
                var = self.vars.setdefault(key, tk.StringVar(self))
                var.set("")
            elif field.kind == "bool":
                bvar = self.vars.setdefault(key, tk.BooleanVar(self))
                bvar.set(bool(value))
            else:
                svar = self.vars.setdefault(key, tk.StringVar(self))
                svar.set(str(value))
        for key, var in self.vars.items():
            if key not in self._traced:
                var.trace_add("write", lambda *_a: self._update_dirty())
                self._traced.add(key)
        self.show_section(self.section)

    def pending(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, var in self.vars.items():
            field = sm.BY_KEY[key]
            value = var.get()
            if field.kind == "secret":
                if str(value).strip():
                    out[key] = value
            elif value != self.baseline.get(key):
                out[key] = value
        return out

    def _update_dirty(self) -> None:
        pending = self.pending()
        dirty_sections = {sm.BY_KEY[k].section for k in pending}
        for key, title in sm.SECTIONS:
            mark = "● " if key in dirty_sections else ""
            self.section_buttons[key].config(
                text=f"{mark}{title}",
                fg=theme.WARNING if key in dirty_sections else theme.TEXT,
            )
        state = "normal" if pending else "disabled"
        self.save_button.config(state=state)
        self.cancel_button.config(state=state)
        if pending:
            self._say(f"● Kaydedilmemiş değişiklik: {len(pending)}", theme.WARNING)
        elif self.message.cget("text").startswith("●"):
            self._say("", theme.MUTED)

    def _say(self, text: str, colour: str) -> None:
        self.message.config(text=text, fg=colour)

    # navigation ------------------------------------------------------------
    def show_section(self, key: str) -> None:
        self.section = key
        title = dict(sm.SECTIONS)[key]
        self.heading.config(text=title)
        for k, button in self.section_buttons.items():
            button.config(bg=theme.PRIMARY if k == key else theme.SECONDARY)
        for child in self.form.winfo_children():
            child.destroy()
        self._wrap = []
        self.cards = {}
        for field in sm.fields_for(key):
            self._build_field(field)
        self._build_section_actions(key)
        self.canvas.yview_moveto(0)
        self._update_dirty()

    def _label(self, parent, text, fg=theme.MUTED, size=9, bold=False) -> tk.Label:
        weight = "bold" if bold else "normal"
        label = tk.Label(parent, text=text, bg=theme.PANEL, fg=fg, anchor="w",
                         justify="left", font=(theme.FONT, size, weight))  # fmt: skip
        self._wrap.append(label)
        return label

    def _build_field(self, field: sm.Field) -> None:
        card = tk.Frame(self.form, bg=theme.PANEL, highlightthickness=1,
                        highlightbackground=theme.EDGE)  # fmt: skip
        card.pack(fill="x", pady=4, padx=(0, 6))
        head = tk.Frame(card, bg=theme.PANEL)
        head.pack(fill="x", padx=12, pady=(8, 0))
        changed = field.key in self.pending()
        title = tk.Label(head, text=("● " if changed else "") + field.label,
                         bg=theme.PANEL, fg=theme.WARNING if changed else theme.TEXT,
                         font=(theme.FONT, 10, "bold"))  # fmt: skip
        title.pack(side="left")
        tk.Label(head, text=field.status, bg=theme.PANEL,
                 fg=STATUS_COLOR.get(field.status, theme.MUTED),
                 font=(theme.FONT, 8, "bold")).pack(side="right")  # fmt: skip
        if field.help:
            self._label(card, field.help).pack(fill="x", padx=12, pady=(2, 0))
        body = tk.Frame(card, bg=theme.PANEL)
        body.pack(fill="x", padx=12, pady=(4, 10))
        self.cards[field.key] = card
        if field.kind == "info" or field.status == sm.NOT_IMPLEMENTED:
            self._build_info(body, field)
        elif field.kind == "bool":
            tk.Checkbutton(
                body, text="Açık", variable=self.vars[field.key], bg=theme.PANEL,
                fg=theme.TEXT, selectcolor=theme.BG, activebackground=theme.PANEL,
                activeforeground=theme.TEXT, font=(theme.FONT, 10),
            ).pack(anchor="w")  # fmt: skip
        elif field.kind == "choice":
            box = ttk.Combobox(
                body, textvariable=self.vars[field.key], values=list(field.choices),
                state="readonly", width=24,
            )
            box.pack(anchor="w")
        elif field.kind == "secret":
            self._label(body, "Durum: " + self.store.secret_state(field.key),
                        fg=theme.TEXT).pack(fill="x")
            entry = tk.Entry(
                body, textvariable=self.vars[field.key], show="•", width=44,
                bg=theme.BG, fg=theme.TEXT, insertbackground=theme.TEXT,
                relief="flat", font=(theme.FONT, 10),
            )  # fmt: skip
            entry.pack(anchor="w", pady=(4, 0), ipady=3)
            remove = tk.Button(
                body, text="Kayıtlı anahtarı sil", relief="flat", bg=theme.EDGE,
                fg=theme.DANGER, font=(theme.FONT, 9, "bold"),
                command=lambda k=field.key: self.remove_secret(k),
            )  # fmt: skip
            remove.pack(anchor="w", pady=(6, 0))
        else:
            tk.Entry(body, textvariable=self.vars[field.key], width=44, bg=theme.BG,
                     fg=theme.TEXT, insertbackground=theme.TEXT, relief="flat",
                     font=(theme.FONT, 10)).pack(anchor="w", ipady=3)  # fmt: skip

    def _build_info(self, body: tk.Frame, field: sm.Field) -> None:
        lines = info_lines(field.key, self.vm, self.extra)
        if field.status == sm.NOT_IMPLEMENTED:
            lines = lines or ["Not implemented — bu ayar kaydedilmez, etkisi yoktur."]
        for line in lines:
            self._label(body, line, fg=theme.TEXT).pack(fill="x")

    # per-section actions ---------------------------------------------------
    def _button(self, text: str, command: Callable[[], None]) -> tk.Button:
        button = tk.Button(self.form, text=text, command=command, relief="flat",
                           bg=theme.EDGE, fg=theme.TEXT, padx=12, pady=5,
                           font=(theme.FONT, 9, "bold"))  # fmt: skip
        button.pack(anchor="w", pady=(4, 0))
        return button

    def _build_section_actions(self, key: str) -> None:
        if key == "ai_api":
            self._button("API bağlantısını test et (gerçek dış çağrı)", self.test_api)
        elif key == "voice":
            self._button("Mikrofon testi…", self.test_mic)
            self._button("Hoparlör testi…", self.test_speaker)
        elif key == "location":
            self._button("Kayıtlı konumu sil (varsayılana dön)…", self.reset_location)
        elif key == "devices":
            self._button("Ses cihazlarını listele", self.list_audio)
            monitors = self.monitors_provider()
            if monitors and self.on_move_monitor is not None:
                self.move_var = tk.StringVar(self, value=str(monitors[0].index))
                row = tk.Frame(self.form, bg=theme.BG)
                row.pack(anchor="w", pady=(8, 0))
                tk.Label(row, text="Pencereyi monitöre taşı:", bg=theme.BG,
                         fg=theme.TEXT, font=(theme.FONT, 9)).pack(side="left")
                choices = [str(m.index) for m in monitors]
                picker = ttk.Combobox(row, textvariable=self.move_var, width=4,
                                      state="readonly", values=choices)  # fmt: skip
                picker.pack(side="left", padx=6)
                tk.Button(row, text="Taşı", relief="flat", bg=theme.EDGE, fg=theme.TEXT,
                          command=self.move_window).pack(side="left")  # fmt: skip
        elif key == "diagnostics":
            self._button("Yenile", lambda: self.show_section("diagnostics"))

    # actions ---------------------------------------------------------------
    def save(self) -> None:
        pending = self.pending()
        if not pending:
            return
        try:
            saved = self.store.save(pending)
        except sm.SettingsError as exc:
            self._say(f"Kaydedilemedi: {exc}", theme.DANGER)
            return
        except Exception as exc:  # secure storage / disk; never echo values
            self._say(f"Kaydedilemedi: {type(exc).__name__}", theme.DANGER)
            return
        restart = [
            sm.BY_KEY[k].label for k in saved if sm.BY_KEY[k].status == sm.RESTART
        ]
        self.reload()
        if self.on_saved is not None:
            self.on_saved(saved)
        text = f"✓ Kaydedildi ({len(saved)} ayar)."
        if restart:
            text += " Yeniden başlatma gerekir: " + ", ".join(restart)
        self._say(text, theme.SUCCESS)

    def cancel(self) -> None:
        self.reload()
        self._say("Değişiklikler iptal edildi.", theme.MUTED)

    def restore_defaults(self) -> None:
        if not messagebox.askyesno(
            "Varsayılana dön",
            "Bu bölümdeki ayarlar varsayılan değerlere ayarlansın? "
            "(Kaydet'e basana kadar kalıcı olmaz; anahtarlar değişmez.)",
            parent=self.winfo_toplevel(),
        ):
            return
        defaults = self.store.defaults()
        for field in sm.fields_for(self.section):
            if field.key in defaults and field.key in self.vars:
                self.vars[field.key].set(defaults[field.key])
        self.show_section(self.section)

    def remove_secret(self, key: str) -> None:
        label = sm.BY_KEY[key].label
        if not messagebox.askyesno(
            "Anahtarı sil",
            f"{label} kayıtlı değeri silinsin mi?",
            parent=self.winfo_toplevel(),
        ):
            return
        try:
            self.store.clear_secret(key)
        except Exception as exc:
            self._say(f"Silinemedi: {type(exc).__name__}", theme.DANGER)
            return
        self._say(f"✓ {label} silindi.", theme.SUCCESS)
        self.show_section(self.section)

    def reset_location(self) -> None:
        if not messagebox.askyesno(
            "Konumu sil",
            "Kayıtlı konum silinsin ve varsayılana (Ankara) dönülsün mü?",
            parent=self.winfo_toplevel(),
        ):
            return
        try:
            self.store.reset_location()
        except Exception as exc:
            self._say(f"Silinemedi: {type(exc).__name__}", theme.DANGER)
            return
        self.reload()
        self._say("✓ Konum varsayılana döndü.", theme.SUCCESS)

    def move_window(self) -> None:
        if self.on_move_monitor is None:
            return
        try:
            self.on_move_monitor(int(self.move_var.get()))
        except Exception as exc:
            self._say(f"Taşınamadı: {type(exc).__name__}", theme.DANGER)

    def _ask(self, title: str, text: str) -> bool:
        return bool(messagebox.askyesno(title, text, parent=self.winfo_toplevel()))

    def _background(
        self, work: Callable[[], dict], done: Callable[[dict], None]
    ) -> None:
        import threading

        def run() -> None:
            self._results.put((done, work()))

        threading.Thread(target=run, daemon=True, name="settings-action").start()
        self.after(100, self._poll)

    def _poll(self) -> None:
        try:
            done, result = self._results.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(100, self._poll)
            return
        done(result)

    def test_mic(self) -> None:
        if not self._ask("Mikrofon testi", "Mikrofon yaklaşık 2 sn açılacak; ses "
                         "kaydedilmez, yalnızca seviye ölçülür. Devam?"):
            return
        self._say("Mikrofon dinleniyor…", theme.MUTED)

        def done(r: dict) -> None:
            if r.get("ok"):
                peak = r["peak"]
                note = "ses algılandı" if peak > 0.02 else "ses algılanmadı (sessiz)"
                self._say(f"Mikrofon: çalışıyor — {note} (tepe {peak}).", theme.SUCCESS)
            else:
                self._say(f"Mikrofon: Unavailable ({r.get('error')}).", theme.DANGER)

        self._background(device_tools.mic_test, done)

    def test_speaker(self) -> None:
        if not self._ask("Hoparlör testi", "Kısa bir ses tonu çalınacak. Devam?"):
            return
        self._say("Ton çalınıyor…", theme.MUTED)

        def done(r: dict) -> None:
            if r.get("ok"):
                self._say("Hoparlör: ton çalındı (duyup duymadığınızı siz doğrulayın).",
                          theme.SUCCESS)  # fmt: skip
            else:
                self._say(f"Hoparlör: Unavailable ({r.get('error')}).", theme.DANGER)

        self._background(device_tools.speaker_test, done)

    def test_api(self) -> None:
        if not self._ask(
            "API bağlantı testi",
            "Gemini'ye GERÇEK bir dış API isteği gönderilecek "
            "(anahtar kullanılır, değer gösterilmez). Devam?",
        ):
            return
        self._say("Gemini bağlantısı sınanıyor…", theme.MUTED)

        def work() -> dict:
            from app_config import get_app_config_value

            key = str(get_app_config_value("gemini_api_key", "") or "")
            return device_tools.test_gemini_connection(key)

        def done(r: dict) -> None:
            if r.get("ok"):
                self._say("Gemini: bağlantı başarılı.", theme.SUCCESS)
            elif r.get("error") == "no_key":
                self._say("Gemini: anahtar kayıtlı değil.", theme.WARNING)
            else:
                self._say(
                    f"Gemini: bağlantı başarısız ({r.get('error')}).", theme.DANGER
                )

        self._background(work, done)

    def list_audio(self) -> None:
        result = device_tools.list_audio_devices()
        if "error" in result:
            text = f"Unavailable: ses cihazları okunamadı ({result['error']})"
        else:
            text = (
                f"Girişler ({len(result['inputs'])}, varsayılan: "
                f"{result['default_input']}): {', '.join(result['inputs']) or '—'}\n"
                f"Çıkışlar ({len(result['outputs'])}, varsayılan: "
                f"{result['default_output']}): {', '.join(result['outputs']) or '—'}"
            )
        self.extra["audio_devices"] = text
        self.show_section("devices")
