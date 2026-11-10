"""Weather for a LocationProfile: Open-Meteo first, wttr.in as fallback, short cache.

Output keeps the exact shape the HUD weather card parses:
"<Şehir> için hava durumu: 12 derece, açık, hissedilen 10 derece, nem yüzde 60, rüzgar 14 km/s."
"""

from __future__ import annotations

import time
from typing import Callable

import requests

from .profile import LocationProfile

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL = 600.0

WMO = {
    0: "açık", 1: "çoğunlukla açık", 2: "parçalı bulutlu", 3: "kapalı", 45: "sisli", 48: "kırağılı sis",
    51: "hafif çiseleme", 53: "çiseleme", 55: "yoğun çiseleme", 56: "dondurucu çiseleme", 57: "dondurucu çiseleme",
    61: "hafif yağmurlu", 63: "yağmurlu", 65: "şiddetli yağmurlu", 66: "dondurucu yağmur", 67: "dondurucu yağmur",
    71: "hafif karlı", 73: "karlı", 75: "yoğun karlı", 77: "kar taneleri", 80: "hafif sağanak", 81: "sağanak",
    82: "şiddetli sağanak", 85: "kar sağanağı", 86: "yoğun kar sağanağı", 95: "gök gürültülü fırtına",
    96: "dolu ile fırtına", 99: "şiddetli dolu ile fırtına",
}
_cache: dict[tuple, tuple[float, dict]] = {}


def clear_cache() -> None:
    _cache.clear()


def _open_meteo(profile: LocationProfile, http_get: Callable) -> dict:
    response = http_get(
        FORECAST_URL,
        params={
            "latitude": profile.lat, "longitude": profile.lon, "timezone": profile.timezone,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "temperature_unit": "fahrenheit" if profile.units == "imperial" else "celsius",
        },
        timeout=10,
    )
    response.raise_for_status()
    current = response.json()["current"]
    return {
        "temp": current["temperature_2m"], "feels": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"), "wind": current.get("wind_speed_10m"),
        "desc": WMO.get(int(current.get("weather_code", -1)), ""), "provider": "open-meteo",
    }


def _wttr(profile: LocationProfile, http_get: Callable) -> dict:
    response = http_get(f"https://wttr.in/{profile.city}", params={"format": "j1"}, timeout=10,
                        headers={"User-Agent": "JARVIS Windows"})
    response.raise_for_status()
    current = (response.json().get("current_condition") or [{}])[0]
    return {
        "temp": float(current["temp_C"]), "feels": float(current.get("FeelsLikeC", current["temp_C"])),
        "humidity": current.get("humidity"), "wind": current.get("windspeedKmph"),
        "desc": str(((current.get("weatherDesc") or [{}])[0]).get("value", "")).lower(), "provider": "wttr.in",
    }


def fetch(profile: LocationProfile, http_get: Callable = requests.get, now: Callable[[], float] = time.monotonic) -> dict:
    key = (round(profile.lat, 2), round(profile.lon, 2), profile.units)
    hit = _cache.get(key)
    if hit and now() - hit[0] < CACHE_TTL:
        return hit[1]
    errors = []
    for provider in (_open_meteo, _wttr):
        try:
            data = provider(profile, http_get)
            _cache[key] = (now(), data)
            return data
        except Exception as exc:
            errors.append(f"{provider.__name__}: {type(exc).__name__}")
    if hit:  # stale beats nothing
        return hit[1]
    raise RuntimeError("; ".join(errors))


def summarize(profile: LocationProfile, data: dict) -> str:
    unit = "derece"
    parts = [f"{round(float(data['temp']))} {unit}"]
    if data.get("desc"):
        parts.append(data["desc"])
    if data.get("feels") is not None and round(float(data["feels"])) != round(float(data["temp"])):
        parts.append(f"hissedilen {round(float(data['feels']))} {unit}")
    if data.get("humidity") not in (None, ""):
        parts.append(f"nem yüzde {data['humidity']}")
    if data.get("wind") not in (None, ""):
        parts.append(f"rüzgar {round(float(data['wind']))} km/s")
    return f"{profile.city} için hava durumu: " + ", ".join(parts) + "."


def weather_summary(profile: LocationProfile, http_get: Callable = requests.get) -> str:
    try:
        return summarize(profile, fetch(profile, http_get))
    except Exception:
        return "Hava durumu bilgisi şu anda alınamadı."
