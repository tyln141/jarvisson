import datetime as dt
import unittest
from unittest.mock import patch

from engines.local import clock, geocode, profile, weather


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    def json(self):
        return self.payload


def meteo(temp=2.1, feels=-1.0, code=45, humidity=80, wind=14.2):
    return {"current": {"temperature_2m": temp, "apparent_temperature": feels, "relative_humidity_2m": humidity,
                        "weather_code": code, "wind_speed_10m": wind}}


class ProfileTests(unittest.TestCase):
    def test_default_is_ankara_turkiye_istanbul_timezone(self):
        p = profile.load_profile(reader=lambda: {})
        self.assertEqual((p.city, p.country, p.timezone, p.source), ("Ankara", "Türkiye", "Europe/Istanbul", "default"))
        self.assertAlmostEqual(p.lat, 39.93, 1)

    def test_save_and_load_roundtrip_through_config(self):
        store = {}
        izmir = profile.LocationProfile("İzmir", "Türkiye", 38.42, 27.14, "Europe/Istanbul")
        profile.save_profile(izmir, writer=store.update)
        loaded = profile.load_profile(reader=lambda: store)
        self.assertEqual((loaded.city, loaded.source), ("İzmir", "user"))

    def test_corrupt_or_out_of_range_config_falls_back_to_default(self):
        for bad in ({"city": "X", "lat": 999, "lon": 0, "timezone": "Europe/Istanbul"},
                    {"city": "X", "lat": 1, "lon": 1, "timezone": "Not/AZone"},
                    {"city": "", "lat": 1, "lon": 1, "timezone": "Europe/Istanbul"},
                    {"city": "X"}):
            self.assertEqual(profile.load_profile(reader=lambda b=bad: b).city, "Ankara")

    def test_reset_restores_default(self):
        store = {"city": "İzmir"}
        profile.reset_profile(writer=lambda d: (store.clear(), store.update(d)))
        self.assertEqual(profile.load_profile(reader=lambda: store).city, "Ankara")


class GeocodeTests(unittest.TestCase):
    PLACES = [
        {"name": "Paris", "country": "Fransa", "country_code": "FR", "admin1": "Île-de-France", "population": 2_000_000,
         "latitude": 48.85, "longitude": 2.35, "timezone": "Europe/Paris"},
        {"name": "Paris", "country": "ABD", "country_code": "US", "admin1": "Teksas", "population": 25_000,
         "latitude": 33.6, "longitude": -95.5, "timezone": "America/Chicago"},
    ]

    def test_clear_winner_is_chosen_automatically(self):
        place, ambiguous = geocode.choose(self.PLACES)
        self.assertEqual((place["country_code"], ambiguous), ("FR", []))

    def test_comparable_places_are_reported_as_ambiguous(self):
        near = [dict(self.PLACES[0], population=100_000), dict(self.PLACES[1], population=90_000)]
        place, ambiguous = geocode.choose(near)
        self.assertIsNone(place)
        self.assertEqual(len(ambiguous), 2)

    def test_country_hint_resolves_ambiguity_turkish_insensitive(self):
        near = [dict(self.PLACES[0], population=100_000), dict(self.PLACES[1], population=90_000)]
        self.assertEqual(geocode.choose(near, "abd")[0]["country_code"], "US")
        self.assertEqual(geocode.choose(near, "FR")[0]["country_code"], "FR")

    def test_search_wraps_network_errors(self):
        def boom(*a, **k):
            raise ConnectionError("down")
        with self.assertRaises(geocode.GeocodeError):
            geocode.search_places("Ankara", http_get=boom)
        with self.assertRaises(geocode.GeocodeError):
            geocode.search_places("A")

    def test_to_profile(self):
        p = geocode.to_profile(self.PLACES[0])
        self.assertEqual((p.city, p.timezone, p.source), ("Paris", "Europe/Paris", "user"))


class WeatherTests(unittest.TestCase):
    def setUp(self):
        weather.clear_cache()
        self.ankara = profile.DEFAULT_PROFILE

    def test_summary_matches_the_shape_the_hud_card_parser_expects(self):
        text = weather.weather_summary(self.ankara, http_get=lambda *a, **k: FakeResponse(meteo()))
        self.assertTrue(text.startswith("Ankara için hava durumu: 2 derece, sisli"), text)
        import ui  # real parser from the HUD
        card = ui.JarvisUI._parse_weather_card(object(), text)
        self.assertEqual(card["city"], "Ankara")
        self.assertEqual(card["primary"], "2°C")
        self.assertTrue(any("nem" in d for d in card["details"]))

    def test_fallback_to_wttr_when_open_meteo_fails(self):
        def get(url, **kwargs):
            if "open-meteo" in url:
                raise ConnectionError("down")
            return FakeResponse({"current_condition": [{"temp_C": "7", "FeelsLikeC": "5", "humidity": "70",
                                                         "windspeedKmph": "10", "weatherDesc": [{"value": "Clear"}]}]})
        self.assertIn("7 derece, clear", weather.weather_summary(self.ankara, http_get=get))

    def test_total_failure_returns_the_phrase_the_hud_recognizes(self):
        def boom(*a, **k):
            raise ConnectionError("down")
        self.assertIn("alınamadı", weather.weather_summary(self.ankara, http_get=boom))

    def test_cache_prevents_repeat_requests_and_expires(self):
        calls = []

        def get(url, **kwargs):
            calls.append(url)
            return FakeResponse(meteo())

        clock_now = {"t": 0.0}
        for _ in range(3):
            weather.fetch(self.ankara, get, now=lambda: clock_now["t"])
        self.assertEqual(len(calls), 1)
        clock_now["t"] = weather.CACHE_TTL + 1
        weather.fetch(self.ankara, get, now=lambda: clock_now["t"])
        self.assertEqual(len(calls), 2)

    def test_stale_cache_is_used_when_everything_is_down(self):
        weather.fetch(self.ankara, lambda *a, **k: FakeResponse(meteo()), now=lambda: 0.0)

        def boom(*a, **k):
            raise ConnectionError("down")
        data = weather.fetch(self.ankara, boom, now=lambda: weather.CACHE_TTL * 5)
        self.assertEqual(data["temp"], 2.1)


class ClockTests(unittest.TestCase):
    def test_turkish_formatting_in_profile_timezone(self):
        utc = dt.datetime(2026, 11, 10, 19, 5, tzinfo=dt.timezone.utc)
        text = clock.time_context(profile.DEFAULT_PROFILE, utc)
        self.assertIn("Salı, 10 Kasım 2026 — 22:05", text)
        self.assertIn("Ankara", text)

    def test_other_timezone(self):
        tokyo = profile.LocationProfile("Tokyo", "Japonya", 35.7, 139.7, "Asia/Tokyo")
        utc = dt.datetime(2026, 1, 1, 0, 30, tzinfo=dt.timezone.utc)
        self.assertIn("Perşembe, 1 Ocak 2026 — 09:30", clock.format_long(clock.local_now(tokyo, utc)))


class LocationToolTests(unittest.TestCase):
    def test_set_location_persists_and_get_reflects_it(self):
        from tools import local_tools
        store = {}
        izmir = {"name": "İzmir", "country": "Türkiye", "country_code": "TR", "admin1": "İzmir", "population": 2_800_000,
                 "latitude": 38.42, "longitude": 27.14, "timezone": "Europe/Istanbul"}
        with patch.object(local_tools.geocode, "search_places", return_value=[izmir]), \
                patch.object(profile, "_default_writer", side_effect=store.update), \
                patch.object(profile, "_default_reader", side_effect=lambda: store):
            self.assertIn("kaydedildi", local_tools.set_location({"city": "izmir"}))
            self.assertIn("İzmir", local_tools.get_location({}))
            self.assertIn("kullanıcı ayarı", local_tools.get_location({}))
            store.clear()
            self.assertIn("Ankara", local_tools.get_location({}))

    def test_ambiguous_city_asks_instead_of_guessing(self):
        from tools import local_tools
        places = [dict(GeocodeTests.PLACES[0], population=100_000), dict(GeocodeTests.PLACES[1], population=90_000)]
        with patch.object(local_tools.geocode, "search_places", return_value=places), \
                patch.object(profile, "_default_writer") as writer:
            result = local_tools.set_location({"city": "Paris"})
        self.assertIn("hangisi", result.lower())
        writer.assert_not_called()

    def test_service_down_is_a_clean_error(self):
        from tools import local_tools
        with patch.object(local_tools.geocode, "search_places", side_effect=geocode.GeocodeError("down")):
            self.assertTrue(local_tools.set_location({"city": "Ankara"}).startswith("Hata"))

    def test_weather_action_keeps_signature_and_uses_profile_by_default(self):
        from actions import weather as action
        with patch.object(profile, "_default_reader", return_value={}), \
                patch.object(action.weather, "weather_summary", return_value="Ankara için hava durumu: 1 derece.") as summary:
            self.assertIn("Ankara", action.get_weather_summary())
            self.assertEqual(summary.call_args.args[0].city, "Ankara")


if __name__ == "__main__":
    unittest.main()
