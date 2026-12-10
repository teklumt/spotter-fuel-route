from django.test import SimpleTestCase, override_settings
from unittest import mock

from routing.services.geocoding import GeocodingError, geocode
from routing.text import normalize_place

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "geo-tests"}}


@override_settings(CACHES=LOCMEM)
@mock.patch("routing.services.geocoding._nominatim", return_value=None)
class GeocodingTests(SimpleTestCase):
    def test_city_state_variants(self, _nom):
        for q in ["Chicago, IL", "chicago il", "Chicago, Illinois", "CHICAGO,IL"]:
            loc = geocode(q)
            self.assertEqual(loc.source, "gazetteer", q)
            self.assertAlmostEqual(loc.lat, 41.85, delta=0.2)
            self.assertAlmostEqual(loc.lon, -87.65, delta=0.2)

    def test_multi_word_state_and_saint(self, _nom):
        self.assertAlmostEqual(geocode("St. Louis, MO").lat, 38.63, delta=0.2)
        self.assertAlmostEqual(geocode("Saint Louis Missouri").lat, 38.63, delta=0.2)
        self.assertAlmostEqual(geocode("Albuquerque New Mexico").lon, -106.65, delta=0.2)

    def test_zip_and_coordinates(self, _nom):
        self.assertEqual(geocode("10001").source, "zip")
        loc = geocode("34.05, -118.24")
        self.assertEqual(loc.source, "coordinates")
        self.assertEqual((loc.lat, loc.lon), (34.05, -118.24))

    def test_rejects_points_outside_usa(self, _nom):
        with self.assertRaises(GeocodingError):
            geocode("48.85,2.35")  # Paris

    def test_rejects_foreign_regions_without_api_call(self, nom):
        for q in ["Toronto, ON", "Vancouver, British Columbia", "Monterrey, Mexico"]:
            with self.assertRaises(GeocodingError):
                geocode(q)
        nom.assert_not_called()

    def test_unknown_place(self, nom):
        with self.assertRaises(GeocodingError):
            geocode("Atlantis, ZZ")
        nom.assert_called_once()

    def test_normalize(self, _nom):
        self.assertEqual(normalize_place("Ft. Worth"), normalize_place("Fort Worth"))
        self.assertEqual(normalize_place("Mt. Vernon "), "mount vernon")


@override_settings(CACHES=LOCMEM)
class NominatimTests(SimpleTestCase):
    def test_nominatim_result_outside_usa_is_rejected(self):
        fake = mock.Mock(status_code=200)
        fake.json.return_value = [{"lat": "43.65", "lon": "-79.38", "display_name": "Toronto, Canada",
                                   "address": {"country_code": "ca"}}]
        fake.raise_for_status.return_value = None
        from routing.services import geocoding
        with mock.patch.object(geocoding.requests, "get", return_value=fake):
            with self.assertRaises(GeocodingError):
                geocoding._nominatim("Toronto")
