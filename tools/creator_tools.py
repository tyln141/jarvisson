"""Social & Creator tools.

Local, reversible work (cut, thumbnails, drafts) is write-risk.  Anything that
reaches an external account is high/critical and therefore HUD-approved.  The
publish tool is ``critical`` (always confirmed, even if the policy flag is off)
and is bound to a content hash + the visible title/privacy of the draft.
"""

from __future__ import annotations

import json
import time
from functools import lru_cache
from pathlib import Path

from core.dynamic_tools import ToolDef, object_schema
from engines.desktop import fileguard
from engines.creator import adobe, drafts as drafts_mod, fcpxml, highlights, media, thumbnails, youtube

STR = {"type": "STRING"}
NUM = {"type": "NUMBER"}
INT = {"type": "INTEGER"}
ARR = {"type": "ARRAY", "items": {"type": "STRING"}}


def _workspace():
    from tools import system_tools
    return system_tools.workspace()


@lru_cache(maxsize=1)
def _store() -> drafts_mod.DraftStore:
    from core.jobs import default_data_dir
    return drafts_mod.DraftStore(default_data_dir() / "creator_drafts.json")


def _safe(fn):
    def wrapper(args: dict) -> str:
        try:
            return fn(args)
        except (drafts_mod.DraftError, media.MediaError, youtube.YouTubeError, ValueError) as exc:
            return f"Hata: {exc}"
        except Exception as exc:  # noqa: BLE001 - tool boundary
            from tools.system_tools import files_mod
            if isinstance(exc, files_mod.FileGuardError):
                return f"Hata: {exc}"
            return f"Hata: {type(exc).__name__}: {exc}"
    return wrapper


def _in_ws(path: str, must_exist: bool = True) -> str:
    return str(_workspace().resolve(path, must_exist=must_exist))


# ── local media ─────────────────────────────────────────────────────────────
@_safe
def video_cut(args: dict) -> str:
    ff = media.find_ffmpeg()
    if not ff:
        return "Hata: ffmpeg kurulu değil (winget install Gyan.FFmpeg ya da JARVIS_FFMPEG ayarla)."
    src, out = _in_ws(args["src"]), _in_ws(args["out"], must_exist=False)
    fileguard.check_output_target(out, source=src)
    started = time.time()
    result = media.run(media.cut_cmd(ff, src, float(args["start"]), float(args["end"]), out))
    if result.returncode != 0:
        return f"Hata: ffmpeg başarısız: {result.stderr[-300:]}"
    return f"Kesildi: {out}\n{fileguard.verify_export(out, started_at=started).report()}"


@_safe
def video_to_vertical(args: dict) -> str:
    ff = media.find_ffmpeg()
    if not ff:
        return "Hata: ffmpeg kurulu değil."
    src, out = _in_ws(args["src"]), _in_ws(args["out"], must_exist=False)
    fileguard.check_output_target(out, source=src)
    started = time.time()
    result = media.run(media.vertical_cmd(ff, src, out))
    if result.returncode != 0:
        return f"Hata: ffmpeg başarısız: {result.stderr[-300:]}"
    return f"9:16 video hazır: {out}\n{fileguard.verify_export(out, started_at=started).report()}"


@_safe
def find_highlights(args: dict) -> str:
    path = _in_ws(args["subtitle_path"])
    segs = highlights.parse_srt(Path(path).read_text(encoding="utf-8", errors="replace"))
    if not segs:
        return "Hata: Altyazıda segment bulunamadı."
    picks = highlights.pick_highlights(segs, int(args.get("count", 3)), keywords=list(args.get("keywords") or []))
    return "\n".join(f"{i}. {highlights.srt_time(h.start)[:8]}–{highlights.srt_time(h.end)[:8]} (puan {h.score}): {h.text[:80]}"
                     for i, h in enumerate(picks, 1)) or "Uygun vurgu bulunamadı."


@_safe
def make_thumbnail(args: dict) -> str:
    bg = _in_ws(args["background"]) if args.get("background") else None
    out = _in_ws(args["out"], must_exist=False)
    fileguard.check_output_target(out, source=bg)
    started = time.time()
    made = thumbnails.make_thumbnail(args["title"], out, background=bg)
    return f"Kapak hazır: {made}\n{fileguard.verify_export(made, started_at=started).report()}"


@_safe
def export_premiere_xml(args: dict) -> str:
    clips = [(_in_ws(c["path"]), float(c["start"]), float(c["end"])) for c in json.loads(args["clips_json"])]
    out = Path(_in_ws(args["out"], must_exist=False))
    out.write_text(fcpxml.build_fcpxml(args.get("name", "JARVIS Cut"), clips), encoding="utf-8")
    return f"Premiere için XML yazıldı: {out} (Premiere'de içe aktarma bu ortamda doğrulanmadı)."


@_safe
def export_after_effects_script(args: dict) -> str:
    clips = [(_in_ws(c["path"]), float(c["start"]), float(c["end"])) for c in json.loads(args["clips_json"])]
    out = Path(_in_ws(args["out"], must_exist=False))
    out.write_text(adobe.jsx_import_and_cut(clips), encoding="utf-8")
    return f"JSX yazıldı: {out}. After Effects'te Dosya > Komut Dosyası > Çalıştır ile kendiniz çalıştırın (otomatik çalıştırılmaz)."


# ── drafts / calendar ───────────────────────────────────────────────────────
@_safe
def draft_create(args: dict) -> str:
    video = _in_ws(args["video"]) if args.get("video") else ""
    d = _store().create(args["title"], description=args.get("description", ""), tags=list(args.get("tags") or []),
                        video=video, platform=args.get("platform", "youtube"), privacy=args.get("privacy", "private"),
                        scheduled=args.get("scheduled", ""))
    return f"Taslak oluşturuldu: {d['id']} ('{d['title']}', {d['privacy']}). Yayınlanmadı."


@_safe
def draft_list(args: dict) -> str:
    rows = _store().list(args.get("status") or None)
    return "\n".join(f"{d['id']} [{d['status']}] {d['platform']} {d['privacy']} {d['scheduled'] or '-'} {d['title']}"
                     for d in rows) or "Taslak yok."


@_safe
def draft_update(args: dict) -> str:
    fields = {k: args[k] for k in ("title", "description", "tags", "privacy", "scheduled") if k in args}
    d = _store().update_metadata(args["draft_id"], **fields)
    return f"Taslak güncellendi ({d['id']}); önceki onay geçersiz."


@_safe
def draft_prepare(args: dict) -> str:
    d = _store().prepare(args["draft_id"])
    return (f"Yayına hazır: '{d['title']}' ({d['privacy']}). İçerik özeti: {d['content_hash']}\n"
            "Yayın için youtube_publish çağrılır; HUD'da onayınız gerekir.")


@_safe
def content_calendar(args: dict) -> str:
    rows = [d for d in _store().list() if d["scheduled"]]
    return "\n".join(f"{d['scheduled']} — {d['title']} [{d['status']}]" for d in rows) or "Planlı içerik yok."


# ── YouTube account ─────────────────────────────────────────────────────────
def _oauth_conf() -> tuple[str, str]:
    from app_config import get_app_config_value
    from core.secure_storage import load_secret
    return str(get_app_config_value("youtube_oauth_client_id", "") or ""), load_secret("youtube_oauth_client_secret")


def _access_token() -> str:
    from core.secure_storage import load_secret
    client_id, secret = _oauth_conf()
    refresh = load_secret("youtube_refresh_token")
    if not client_id or not refresh:
        raise youtube.YouTubeError("YouTube hesabı bağlı değil (youtube_connect).")
    return youtube.refresh_access_token(client_id, secret, refresh)


@_safe
def youtube_connect(args: dict) -> str:
    import webbrowser
    from core.secure_storage import save_secret
    client_id, secret = _oauth_conf()
    if not client_id:
        return ("Hata: OAuth istemci kimliği yok. Google Cloud'da 'Masaüstü uygulaması' OAuth istemcisi oluşturup "
                "youtube_oauth_client_id değerini ayarlara ekleyin.")
    verifier, challenge = youtube.generate_pkce()
    state = youtube.secrets.token_urlsafe(16)
    server = youtube.LoopbackServer()
    webbrowser.open(youtube.build_auth_url(client_id, server.redirect_uri, challenge, state))
    code = server.wait(state)
    tokens = youtube.exchange_code(client_id, secret, code, verifier, server.redirect_uri)
    if not tokens.get("refresh_token"):
        return "Hata: Google yenileme anahtarı vermedi; erişimi kaldırıp tekrar deneyin."
    save_secret("youtube_refresh_token", tokens["refresh_token"])
    return "YouTube hesabı bağlandı (anahtar Windows DPAPI ile saklandı)."


@_safe
def youtube_analytics(args: dict) -> str:
    end = args.get("end") or time.strftime("%Y-%m-%d")
    start = args.get("start") or time.strftime("%Y-%m-%d", time.localtime(time.time() - 28 * 86400))
    data = youtube.YouTubeClient(_access_token).analytics(start, end)
    names = [h["name"] for h in data.get("columnHeaders", [])]
    row = (data.get("rows") or [[]])[0]
    return f"{start} → {end}: " + ", ".join(f"{n}={v}" for n, v in zip(names, row)) if row else "Veri yok."


@_safe
def youtube_publish(args: dict) -> str:
    store = _store()
    draft = store.verify_for_publish(args["draft_id"], str(args.get("content_hash", "")))
    # what the user saw in the approval dialog must be what is published
    if str(args.get("confirm_title", "")).strip() != draft["title"] or str(args.get("privacy", "")) != draft["privacy"]:
        return "Hata: Onay penceresindeki başlık/gizlilik taslakla eşleşmiyor; yayın reddedildi."
    if draft["platform"] != "youtube":
        return "Hata: Bu araç yalnızca YouTube içindir."
    video_id = youtube.YouTubeClient(_access_token).upload(
        Path(draft["video"]), title=draft["title"], description=draft["description"], tags=draft["tags"],
        privacy=draft["privacy"])
    store.mark_published(draft["id"], video_id)
    return f"Yüklendi ({draft['privacy']}): https://youtu.be/{video_id}"


TOOLS = [
    ToolDef("video_cut", "ffmpeg ile çalışma alanındaki videodan [start,end] saniye aralığını keser.",
            object_schema({"src": STR, "out": STR, "start": NUM, "end": NUM}, ["src", "out", "start", "end"]), video_cut,
            risk="write", timeout_s=1800),
    ToolDef("video_to_vertical", "Videoyu 9:16 dikey (Shorts/Reels/TikTok) kırpar.",
            object_schema({"src": STR, "out": STR}, ["src", "out"]), video_to_vertical, risk="write", timeout_s=1800),
    ToolDef("find_highlights", "Bir .srt altyazıdan en iyi vurgu aralıklarını önerir.",
            object_schema({"subtitle_path": STR, "count": INT, "keywords": ARR}, ["subtitle_path"]), find_highlights, risk="read"),
    ToolDef("make_thumbnail", "Başlıktan YouTube kapak görseli (1280x720) üretir.",
            object_schema({"title": STR, "out": STR, "background": STR}, ["title", "out"]), make_thumbnail, risk="write"),
    ToolDef("export_premiere_xml", "Kesim listesini Premiere'e aktarılabilir XML olarak yazar. clips_json: [{path,start,end}].",
            object_schema({"clips_json": STR, "out": STR, "name": STR}, ["clips_json", "out"]), export_premiere_xml, risk="write"),
    ToolDef("export_after_effects_script", "Kesim listesinden After Effects JSX betiği yazar (çalıştırmaz).",
            object_schema({"clips_json": STR, "out": STR}, ["clips_json", "out"]), export_after_effects_script, risk="write"),
    ToolDef("draft_create", "İçerik taslağı oluşturur (yayınlamaz). Gizlilik varsayılanı private.",
            object_schema({"title": STR, "description": STR, "tags": ARR, "video": STR, "platform": STR, "privacy": STR,
                           "scheduled": STR}, ["title"]), draft_create, risk="write"),
    ToolDef("draft_list", "Taslakları listeler.", object_schema({"status": STR}), draft_list, risk="read"),
    ToolDef("draft_update", "Taslak metadatasını günceller (önceki onayı geçersiz kılar).",
            object_schema({"draft_id": STR, "title": STR, "description": STR, "tags": ARR, "privacy": STR,
                           "scheduled": STR}, ["draft_id"]), draft_update, risk="write"),
    ToolDef("draft_prepare", "Taslağı yayına hazırlar ve içerik özetini (hash) üretir; yayınlamaz.",
            object_schema({"draft_id": STR}, ["draft_id"]), draft_prepare, risk="write"),
    ToolDef("content_calendar", "Planlı içerik takvimini gösterir.", object_schema(), content_calendar, risk="read"),
    ToolDef("youtube_connect", "YouTube hesabını OAuth ile bağlar (tarayıcı açılır; HUD onayı gerekir).",
            object_schema(), youtube_connect, risk="high", timeout_s=240),
    ToolDef("youtube_analytics", "Bağlı kanalın son 28 gün analitiğini getirir.",
            object_schema({"start": STR, "end": STR}), youtube_analytics, risk="read", taints=True),
    ToolDef("youtube_publish",
            "Hazırlanmış taslağı YouTube'a yükler. draft_prepare çıktısındaki content_hash, taslağın başlığı (confirm_title) "
            "ve gizliliği (privacy) AYNEN verilmeli. Her çağrı HUD'da kullanıcı onayı ister.",
            object_schema({"draft_id": STR, "content_hash": STR, "confirm_title": STR, "privacy": STR},
                          ["draft_id", "content_hash", "confirm_title", "privacy"]), youtube_publish,
            risk="critical", timeout_s=3600),
]
