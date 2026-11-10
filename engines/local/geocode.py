"""City lookup via Open-Meteo geocoding (no API key)."""

from __future__ import annotations

import unicodedata
from typing import Callable

import requests

from .profile import LocationProfile

URL = "https://geocoding-api.open-meteo.com/v1/search"


class GeocodeError(RuntimeError):
    pass


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).replace("İ", "i").replace("I", "ı").casefold())
    return "".join(c for c in text if not unicodedata.combining(c)).replace("ı", "i")


def search_places(name: str, count: int = 6, http_get: Callable = requests.get) -> list[dict]:
    name = (name or "").strip()
    if len(name) < 2:
        raise GeocodeError("Şehir adı çok kısa.")
    try:
        response = http_get(URL, params={"name": name, "count": count, "language": "tr", "format": "json"}, timeout=10)
        response.raise_for_status()
        return list(response.json().get("results") or [])
    except Exception as exc:
        raise GeocodeError(f"Konum servisine ulaşılamadı: {type(exc).__name__}") from exc


def to_profile(place: dict) -> LocationProfile:
    return LocationProfile(
        city=str(place["name"]), country=str(place.get("country", "")),
        lat=float(place["latitude"]), lon=float(place["longitude"]),
        timezone=str(place.get("timezone") or "Europe/Istanbul"), source="user",
    )


def choose(candidates: list[dict], country_hint: str = "") -> tuple[dict | None, list[dict]]:
    """-> (chosen, ambiguous_list). Ambiguous = several comparable places in different countries."""
    if country_hint:
        hint = _fold(country_hint)
        filtered = [c for c in candidates if hint in _fold(c.get("country", "")) or hint == _fold(c.get("country_code", ""))]
        candidates = filtered or candidates
    if not candidates:
        return None, []
    if len(candidates) == 1:
        return candidates[0], []
    top, second = candidates[0], candidates[1]
    same_place = (top.get("country_code"), top.get("admin1")) == (second.get("country_code"), second.get("admin1"))
    top_pop, second_pop = top.get("population") or 0, second.get("population") or 0
    if same_place or top_pop >= 3 * max(second_pop, 1):
        return top, []
    return None, candidates[:4]


def describe(place: dict) -> str:
    parts = [str(place.get("name", "")), str(place.get("admin1", "")), str(place.get("country", ""))]
    return ", ".join(p for p in parts if p)
