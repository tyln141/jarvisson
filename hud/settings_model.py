"""Settings V2.1 model: Tk-free schema + persistence on the REAL config stores.

Sources (nothing here invents a store):

* ``config``   -> ``app_config.save_app_config`` (``%APPDATA%\\JARVIS\\config.json``)
* ``feature``  -> the ``features`` object of the same file (``core.features``)
* ``location`` -> ``engines.local.profile`` (``location`` object of the same file)
* ``secret``   -> ``core.secure_storage`` (Windows DPAPI).  Secret values are
  write-only: never read back into a widget, never logged, never audited.

A field whose backend does not exist carries ``status="Not implemented"`` and
is never saved.  Fields that a running session only reads at start carry
``status="Restart required"``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SECTIONS: tuple[tuple[str, str], ...] = (
    ("general", "General"),
    ("appearance", "Appearance"),
    ("ai_api", "AI & API"),
    ("voice", "Voice"),
    ("location", "Location"),
    ("devices", "Devices & Monitors"),
    ("security", "Security & Permissions"),
    ("integrations", "Integrations"),
    ("diagnostics", "Diagnostics & About"),
)

WORKING = "Working"
RESTART = "Restart required"
NOT_IMPLEMENTED = "Not implemented"
UNAVAILABLE = "Unavailable"

# Same list as ui.VOICES (a test keeps them identical).
VOICES = ("Charon", "Puck", "Aoede", "Kore", "Fenrir", "Leda", "Orus", "Zephyr")
AUDIO_MODES = ("speaker", "headset")
# L2/L3 loosen approvals; the UI only lets a user stay at or below L1.
SELECTABLE_AUTONOMY = ("L0", "L1")
MIN_SECRET_LENGTH = 8


@dataclass(frozen=True)
class Field:
    key: str
    section: str
    label: str
    help: str
    kind: str  # text | bool | choice | secret | info
    store: str = "config"  # config | feature | location | secret | none
    status: str = WORKING
    choices: tuple[str, ...] = ()
    default: Any = None


def _f(key, section, label, help_, kind, **kw) -> Field:
    return Field(key, section, label, help_, kind, **kw)


FIELDS: tuple[Field, ...] = (
    # General ---------------------------------------------------------------
    _f("preferred_editors", "general", "Tercih edilen editörler",
       "Virgülle ayrılmış editör adları (ör. code, notepad). dev araçları bunu okur.",
       "text", default=""),
    _f("feature.routines", "general", "Rutin zamanlayıcı (L3)",
       "Yalnızca onaylı rutinler çalışır. Varsayılan kapalı.", "bool",
       store="feature", status=RESTART, default=False),
    _f("feature.async_tools", "general", "Arka planda araç çalıştırma",
       "Kapalıysa araçlar sırayla çalışır (eski davranış).", "bool",
       store="feature", status=RESTART, default=True),
    _f("hud_prefer_secondary", "general", "Pencereyi ikinci monitörde aç",
       "Kontrol penceresi açılışta ikincil monitörü tercih eder (varsa).", "bool",
       default=True, status=RESTART),
    _f("language", "general", "Arayüz dili",
       "Yalnızca Türkçe; dil seçimi için arka uç yok.", "info", store="none",
       status=NOT_IMPLEMENTED),
    # Appearance --------------------------------------------------------------
    _f("theme", "appearance", "Etkin tema", "Şu an kullanılan palet.", "info",
       store="none"),
    _f("hud_theme", "appearance", "Tema seçimi",
       "dark: koyu lacivert + elektrik mavisi. light: açık palet. Yeniden "
       "başlatınca uygulanır.", "choice", choices=("dark", "light"),
       default="dark", status=RESTART),
    _f("hud_show_left_panel", "appearance", "Command Center: sol panel",
       "Sohbet, görev geçmişi, proje ve hafıza listeleri.", "bool", default=True),
    _f("hud_show_right_panel", "appearance", "Command Center: sağ panel",
       "Görev/araç/log sekmeleri ve onay listesi.", "bool", default=True),
    _f("font_scale", "appearance", "Yazı boyutu",
       "Ölçekleme ayarı için arka uç yok.", "info", store="none",
       status=NOT_IMPLEMENTED),
    # AI & API ----------------------------------------------------------------
    _f("gemini_api_key", "ai_api", "Gemini API anahtarı",
       "DPAPI ile şifrelenir; değer asla gösterilmez. Boş bırakmak = değiştirme.",
       "secret", store="secret", status=RESTART),
    _f("youtube_api_key", "ai_api", "YouTube Data API anahtarı",
       "Opsiyonel. DPAPI ile şifrelenir; değer asla gösterilmez.", "secret",
       store="secret"),
    _f("youtube_channel_handle", "ai_api", "YouTube kanal adı / handle",
       "Kanal istatistikleri aracı bunu kullanır.", "text", default=""),
    _f("provider", "ai_api", "Sağlayıcı",
       "Yalnızca Gemini uygulanmış; diğer sağlayıcılar yönlendiriciye bağlı değil.",
       "info", store="none"),
    # Voice ---------------------------------------------------------------------
    _f("voice", "voice", "Ses (Gemini Live)", "Yeni bir oturumda geçerli olur.",
       "choice", choices=VOICES, default="Charon", status=RESTART),
    _f("audio_mode", "voice", "Ses modu",
       "speaker: JARVIS konuşurken mikrofon bastırılır. headset: kesintisiz.",
       "choice", choices=AUDIO_MODES, default="speaker", status=RESTART),
    _f("feature.mic_release_on_pause", "voice", "Duraklatınca mikrofonu bırak",
       "Açıkken Duraklat mikrofon akışını kapatır.", "bool", store="feature",
       status=RESTART, default=True),
    _f("mic_device", "voice", "Mikrofon cihazı seçimi",
       "Sistem varsayılanı kullanılır; cihaz seçimi için arka uç yok.", "info",
       store="none", status=NOT_IMPLEMENTED),
    _f("speaker_device", "voice", "Hoparlör cihazı seçimi",
       "Sistem varsayılanı kullanılır; cihaz seçimi için arka uç yok.", "info",
       store="none", status=NOT_IMPLEMENTED),
    # Location ----------------------------------------------------------------
    _f("location.city", "location", "Şehir", "Hava durumu vb. için varsayılan şehir.",
       "text", store="location"),
    _f("location.country", "location", "Ülke", "", "text", store="location"),
    _f("location.lat", "location", "Enlem", "-90 … 90", "text", store="location"),
    _f("location.lon", "location", "Boylam", "-180 … 180", "text", store="location"),
    _f("location.timezone", "location", "Saat dilimi",
       "IANA adı (ör. Europe/Istanbul).", "text", store="location"),
    _f("location.units", "location", "Birimler", "", "choice", store="location",
       choices=("metric", "imperial")),
    _f("os_location", "location", "İşletim sistemi konum erişimi",
       "JARVIS Windows konum servisini kullanmaz; konum yalnızca burada elle "
       "girdiğiniz değerdir.", "info", store="none", status=NOT_IMPLEMENTED),
    # Devices & Monitors ------------------------------------------------------
    _f("monitors", "devices", "Monitörler", "Gerçek sistemden okunur.", "info",
       store="none"),
    _f("audio_devices", "devices", "Ses cihazları",
       "İsteğe bağlı listeleme (akış açılmaz).", "info", store="none"),
    # Security ----------------------------------------------------------------
    _f("autonomy", "security", "Otonomi seviyesi",
       "L0 yalnızca okuma, L1 varsayılan. L2/L3 arayüzden verilemez "
       "(yapılandırma dosyası + yeniden başlatma).", "choice",
       choices=SELECTABLE_AUTONOMY, default="L1", status=RESTART),
    _f("feature.strict_writes", "security", "Katı yazma onayı",
       "Açıkken her yazma işlemi onay ister.", "bool", store="feature",
       status=RESTART, default=False),
    _f("policy_enforce", "security", "Politika uygulaması",
       "Arayüzden kapatılamaz.", "info", store="none"),
    _f("audit_log", "security", "Denetim (audit) kaydı",
       "Arayüzden kapatılamaz.", "info", store="none"),
    _f("windows_startup", "security", "Windows ile başlat",
       "Kayıt defteri girdisi yazan bir arka uç yok; ayrı onay gerektirir.",
       "info", store="none", status=NOT_IMPLEMENTED),
    _f("approvals", "security", "Onay mekanizması",
       "Onay yalnızca HUD tıklamasıyla verilir; sesli 'evet' onay değildir.",
       "info", store="none"),
    # Integrations ------------------------------------------------------------
    _f("youtube_oauth_client_id", "integrations", "YouTube OAuth istemci kimliği",
       "Gerçek OAuth akışı ayrı onay ister.", "text", default=""),
    _f("youtube_oauth_client_secret", "integrations", "YouTube OAuth istemci sırrı",
       "DPAPI ile şifrelenir; değer asla gösterilmez.", "secret", store="secret"),
    _f("feature.feed_network", "integrations", "Harici akışlar ağı kullanabilir",
       "Açık olsa bile ağ kullanımı ayrıca onaya tabidir. Doğrulanmadı.", "bool",
       store="feature", default=False),
    # Diagnostics -------------------------------------------------------------
    _f("diagnostics", "diagnostics", "Tanılama", "Salt okunur.", "info",
       store="none"),
)

BY_KEY = {f.key: f for f in FIELDS}
EDITABLE_KINDS = ("text", "bool", "choice", "secret")


def fields_for(section: str) -> list[Field]:
    return [f for f in FIELDS if f.section == section]


def is_editable(field: Field) -> bool:
    return field.kind in EDITABLE_KINDS and field.status != NOT_IMPLEMENTED


class SettingsError(ValueError):
    """A value failed validation; the message never contains a secret."""


Reader = Callable[[], dict]
Writer = Callable[[dict], Any]


class SettingsStore:
    """Loads current values and saves a validated batch of changes."""

    def __init__(
        self,
        *,
        reader: Reader | None = None,
        writer: Writer | None = None,
        secret_present: Callable[[str], bool] | None = None,
        secret_writer: Callable[[str, str], None] | None = None,
        audit: Callable[..., None] | None = None,
    ) -> None:
        self._reader = reader or _default_reader
        self._writer = writer or _default_writer
        self._secret_present = secret_present or _default_secret_present
        self._secret_writer = secret_writer or _default_secret_writer
        self._audit = audit

    # reading ---------------------------------------------------------------
    def _config(self) -> dict:
        try:
            return dict(self._reader())
        except Exception:
            return {}

    def load(self) -> dict[str, Any]:
        """Current value per editable field. Secrets map to a presence bool."""
        from core import features
        from engines.local.profile import load_profile

        config = self._config()
        profile = load_profile(lambda: config.get("location") or {})
        values: dict[str, Any] = {}
        for field in FIELDS:
            if not is_editable(field):
                continue
            if field.store == "secret":
                values[field.key] = self._present(field.key)
            elif field.store == "feature":
                name = field.key.split(".", 1)[1]
                values[field.key] = features.is_enabled(
                    name, config_reader=lambda: config.get("features") or {}
                )
            elif field.store == "location":
                value = getattr(profile, field.key.split(".", 1)[1])
                values[field.key] = str(value)
            else:
                raw = config.get(field.key, field.default)
                if field.key == "preferred_editors" and isinstance(raw, list):
                    raw = ", ".join(str(x) for x in raw)
                if field.kind == "bool":
                    values[field.key] = bool(raw if raw is not None else field.default)
                else:
                    values[field.key] = str(raw if raw is not None else "")
        return values

    def defaults(self) -> dict[str, Any]:
        """Default per editable non-secret field (secrets are never reset here)."""
        from engines.local.profile import DEFAULT_PROFILE

        out: dict[str, Any] = {}
        for field in FIELDS:
            if not is_editable(field) or field.kind == "secret":
                continue
            if field.store == "location":
                out[field.key] = str(getattr(DEFAULT_PROFILE, field.key.split(".")[1]))
            elif field.kind == "bool":
                out[field.key] = bool(field.default)
            else:
                out[field.key] = str(field.default or "")
        return out

    def secret_state(self, key: str) -> str:
        env = {
            "gemini_api_key": "JARVIS_GEMINI_API_KEY",
            "youtube_api_key": "JARVIS_YOUTUBE_API_KEY",
        }.get(key)
        if env and os.environ.get(env, "").strip():
            return "Ortam değişkeniyle ayarlı (kayıtlı değer geçersiz kılınır)"
        present = self._present(key)
        if present is None:
            return "Not verified (güvenli depolama okunamadı)"
        return "Kayıtlı" if present else "Kayıtlı değil"

    def _present(self, key: str) -> bool | None:
        """Presence only (never the value); None when storage can't be read."""
        try:
            return bool(self._secret_present(key))
        except Exception:
            return None

    # validation ------------------------------------------------------------
    def validate(self, changes: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            field = BY_KEY.get(key)
            if field is None or not is_editable(field):
                raise SettingsError(f"Bilinmeyen veya kaydedilemeyen ayar: {key}")
            if field.kind == "secret":
                text = str(value or "").strip()
                if len(text) < MIN_SECRET_LENGTH or any(c.isspace() for c in text):
                    raise SettingsError(f"{field.label}: geçersiz anahtar biçimi.")
                clean[key] = text
            elif field.kind == "bool":
                if not isinstance(value, bool):
                    raise SettingsError(f"{field.label}: açık/kapalı olmalı.")
                clean[key] = value
            elif field.kind == "choice":
                if str(value) not in field.choices:
                    raise SettingsError(f"{field.label}: izin verilmeyen değer.")
                clean[key] = str(value)
            else:
                clean[key] = str(value).strip()
        return clean

    # saving ----------------------------------------------------------------
    def save(self, changes: dict[str, Any]) -> list[str]:
        """Validate then persist; returns the saved keys. Nothing is written when
        any value is invalid.  Secret values never reach the audit trail."""
        clean = self.validate(changes)
        if not clean:
            return []
        config = self._config()
        updates: dict[str, Any] = {}
        feats = dict(config.get("features") or {})
        feats_changed = False
        location = {k: v for k, v in clean.items() if k.startswith("location.")}
        for key, value in clean.items():
            field = BY_KEY[key]
            if field.store == "secret":
                self._secret_writer(key, value)
            elif field.store == "feature":
                feats[key.split(".", 1)[1]] = value
                feats_changed = True
            elif field.store == "config":
                if key == "preferred_editors":
                    value = [p.strip() for p in str(value).split(",") if p.strip()]
                updates[key] = value
        if feats_changed:
            updates["features"] = feats
        if location:
            updates["location"] = self._merged_location(config, location)
        if updates:
            self._writer(updates)
        saved = sorted(clean)
        self._record(saved)  # names only, never values
        return saved

    def _record(self, keys: list[str]) -> None:
        if self._audit is None:
            return
        try:
            self._audit("settings_change", keys=keys)
        except Exception as exc:  # auditing must not break saving
            print(f"[Settings] audit yazılamadı: {type(exc).__name__}")

    def _merged_location(self, config: dict, changes: dict[str, Any]) -> dict:
        from dataclasses import asdict

        from engines.local.profile import load_profile, parse_profile

        current = asdict(load_profile(lambda: config.get("location") or {}))
        for key, value in changes.items():
            current[key.split(".", 1)[1]] = value
        profile = parse_profile(current)
        if profile is None:
            raise SettingsError("Konum geçersiz (şehir, enlem/boylam, saat dilimi).")
        return {**asdict(profile), "source": "user"}

    def reset_location(self) -> None:
        self._writer({"location": {}})
        self._record(["location.reset"])

    def clear_secret(self, key: str) -> None:
        field = BY_KEY.get(key)
        if field is None or field.store != "secret":
            raise SettingsError("Bu ayar bir anahtar değil.")
        self._secret_writer(key, "")
        self._record([f"{key}.cleared"])


def _default_reader() -> dict:
    from app_config import _read_json, USER_CONFIG_PATH

    return _read_json(USER_CONFIG_PATH)


def _default_writer(updates: dict) -> None:
    from app_config import save_app_config

    save_app_config(updates)


def _default_secret_present(key: str) -> bool:
    from core.secure_storage import load_secret

    return bool(load_secret(key))


def _default_secret_writer(key: str, value: str) -> None:
    from core.secure_storage import save_secret

    save_secret(key, value)
