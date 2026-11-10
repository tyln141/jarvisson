"""Local time for the profile's timezone, in Turkish."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from .profile import LocationProfile

DAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def local_now(profile: LocationProfile, now: dt.datetime | None = None) -> dt.datetime:
    moment = now or dt.datetime.now(dt.timezone.utc)
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone(ZoneInfo(profile.timezone))


def format_long(moment: dt.datetime) -> str:
    return f"{DAYS[moment.weekday()]}, {moment.day} {MONTHS[moment.month - 1]} {moment.year} — {moment:%H:%M}"


def time_context(profile: LocationProfile, now: dt.datetime | None = None) -> str:
    moment = local_now(profile, now)
    return f"[ŞU ANKİ ZAMAN]\n{format_long(moment)} ({profile.city}, {profile.timezone})\n\n"


def describe(profile: LocationProfile, now: dt.datetime | None = None) -> str:
    moment = local_now(profile, now)
    text = f"{profile.city} yerel saati: {format_long(moment)}."
    system_offset = (now or dt.datetime.now(dt.timezone.utc)).astimezone().utcoffset()
    if system_offset != moment.utcoffset():
        text += " Not: bilgisayarın saat dilimi seçili konumdan farklı."
    return text
