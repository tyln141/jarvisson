"""Persistent location profile. Default: Ankara, Türkiye. User-changeable."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Callable
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class LocationProfile:
    city: str
    country: str
    lat: float
    lon: float
    timezone: str
    units: str = "metric"
    source: str = "default"  # "default" | "user"

    @property
    def label(self) -> str:
        return f"{self.city}, {self.country}" if self.country else self.city


DEFAULT_PROFILE = LocationProfile("Ankara", "Türkiye", 39.9334, 32.8597, "Europe/Istanbul")


def _valid(data: dict) -> LocationProfile | None:
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
        city = str(data["city"]).strip()[:80]
        timezone = str(data["timezone"])
        ZoneInfo(timezone)
        if not city or not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
            return None
        units = data.get("units") if data.get("units") in ("metric", "imperial") else "metric"
        return LocationProfile(city, str(data.get("country", ""))[:60], lat, lon, timezone, units, "user")
    except (KeyError, TypeError, ValueError, Exception):
        return None


def parse_profile(data: dict) -> LocationProfile | None:
    """Validated profile from raw data, or None when invalid."""
    return _valid(data)


def _default_reader() -> dict:
    from app_config import get_app_config_value

    value = get_app_config_value("location", {})
    return value if isinstance(value, dict) else {}


def _default_writer(data: dict) -> None:
    from app_config import save_app_config

    save_app_config({"location": data})


def load_profile(reader: Callable[[], dict] | None = None) -> LocationProfile:
    stored = (reader or _default_reader)()
    return (_valid(stored) if stored else None) or DEFAULT_PROFILE


def save_profile(profile: LocationProfile, writer: Callable[[dict], None] | None = None) -> LocationProfile:
    saved = LocationProfile(**{**asdict(profile), "source": "user"})
    (writer or _default_writer)(asdict(saved))
    return saved


def reset_profile(writer: Callable[[dict], None] | None = None) -> LocationProfile:
    (writer or _default_writer)({})
    return DEFAULT_PROFILE
