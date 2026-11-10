"""Hava durumu özeti — konum profiline bağlı (varsayılan Ankara, Türkiye).

Eski imza korunur: ``get_weather_summary(location=None)``. Konum verilmezse
kayıtlı profil kullanılır; verilirse yalnızca bu çağrı için çözülür (profil
değişmez). ``JARVIS_WEATHER_LOCATION`` yalnızca profil hâlâ varsayılansa geçerlidir.
"""

from __future__ import annotations

import os

from engines.local import geocode, profile as profile_mod, weather


def get_weather_summary(location: str | None = None) -> str:
    base = profile_mod.load_profile()
    target = (location or "").strip()
    if not target and base.source == "default":
        target = os.environ.get("JARVIS_WEATHER_LOCATION", "").strip()

    if not target or target.casefold() == base.city.casefold():
        return weather.weather_summary(base)
    try:
        place, ambiguous = geocode.choose(geocode.search_places(target))
        place = place or (ambiguous[0] if ambiguous else None)
    except geocode.GeocodeError:
        return "Hava durumu bilgisi şu anda alınamadı."
    if place is None:
        return "Hava durumu bilgisi şu anda alınamadı (konum bulunamadı)."
    return weather.weather_summary(geocode.to_profile(place))
