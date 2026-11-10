"""Location / local time tools."""

from __future__ import annotations

from core.dynamic_tools import ToolDef, object_schema
from engines.local import clock, geocode, profile as profile_mod

STR = {"type": "STRING"}


def get_location(args: dict) -> str:
    p = profile_mod.load_profile()
    origin = "kullanıcı ayarı" if p.source == "user" else "varsayılan"
    return f"Konum: {p.label} ({origin}); saat dilimi {p.timezone}."


def set_location(args: dict) -> str:
    city = str(args.get("city", "")).strip()
    if str(args.get("reset", "")).lower() in ("true", "1") or city.lower() in ("varsayılan", "varsayilan", "default"):
        p = profile_mod.reset_profile()
        return f"Konum varsayılana döndü: {p.label}."
    try:
        place, ambiguous = geocode.choose(geocode.search_places(city), str(args.get("country", "")))
    except geocode.GeocodeError as exc:
        return f"Hata: {exc}"
    if place is None and ambiguous:
        options = "; ".join(geocode.describe(c) for c in ambiguous)
        return f"Birden fazla eşleşme var, hangisi? {options}. Ülkeyi belirterek tekrar dene."
    if place is None:
        return f"Hata: '{city}' için konum bulunamadı."
    saved = profile_mod.save_profile(geocode.to_profile(place))
    return f"Konum {saved.label} olarak kaydedildi (saat dilimi {saved.timezone}). Hava ve saat artık buna göre."


def get_local_time(args: dict) -> str:
    return clock.describe(profile_mod.load_profile())


TOOLS = [
    ToolDef("get_location", "Kayıtlı konumu (varsayılan Ankara, Türkiye) söyler.", object_schema(), get_location, risk="read"),
    ToolDef("set_location",
            "Kullanıcının şehrini/konumunu kalıcı olarak değiştirir (hava ve yerel saat buna göre). "
            "'varsayılana dön' için city='varsayılan'.",
            object_schema({"city": STR, "country": STR}, ["city"]), set_location, risk="write"),
    ToolDef("get_local_time", "Seçili konumun yerel saatini ve tarihini söyler.", object_schema(), get_local_time, risk="read"),
]
