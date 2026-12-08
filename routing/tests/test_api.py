from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase

from routing.services.osrm import RoutingError
from routing.services.stations import reset_index

from .fake_route import NYC_TO_LA, build_route

FAKE = build_route()
SHORT = build_route(NYC_TO_LA[:3])  # NYC -> Harrisburg, ~170 mi


@mock.patch("routing.services.geocoding._nominatim", return_value=None)
class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_fuel_stations", stdout=open("/dev/null", "w"))

    def setUp(self):
        cache.clear()
        reset_index()

    def plan(self, method="get", **params):
        params.setdefault("start", "New York, NY")
        params.setdefault("finish", "Los Angeles, CA")
        if method == "post":
            return self.client.post("/api/route/", params, content_type="application/json")
        return self.client.get("/api/route/", params)

    @mock.patch("routing.services.planner.fetch_route", return_value=FAKE)
    def test_cross_country_plan(self, fetch, _nom):
        res = self.plan()
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        s = data["summary"]

        # Exactly one routing call.
        fetch.assert_called_once()
        self.assertEqual(data["meta"]["routing_api_calls"], 1)

        # ~2,500 mi starting full -> at least 4 stops, never more than 500 mi between fuel.
        self.assertGreaterEqual(s["fuel_stops"], 4)
        miles = [0.0] + [st["route_mile"] for st in data["fuel_stops"]] + [s["distance_miles"]]
        self.assertTrue(all(b - a <= 500.01 for a, b in zip(miles, miles[1:])))

        # Totals add up, gallons bought = gallons burned - starting tank (50 gal).
        self.assertAlmostEqual(sum(st["cost"] for st in data["fuel_stops"]), s["total_fuel_cost"], delta=0.05)
        self.assertAlmostEqual(s["gallons_purchased"], s["gallons_burned"] - 50, delta=0.05)
        self.assertGreaterEqual(s["savings_vs_average_price"], 0)
        # Default stop penalty: never more stops, at most a little dearer than the cheapest plan.
        self.assertLessEqual(s["fuel_stops"], s["cheapest_possible"]["fuel_stops"])
        self.assertGreaterEqual(s["total_fuel_cost"], s["cheapest_possible"]["total_fuel_cost"] - 0.01)

        # GeoJSON map: one route line + start, finish and one marker per stop.
        kinds = [f["properties"]["kind"] for f in data["map"]["features"]]
        self.assertEqual(kinds.count("route"), 1)
        self.assertEqual(kinds.count("fuel_stop"), s["fuel_stops"])

    @mock.patch("routing.services.planner.fetch_route", return_value=FAKE)
    def test_zero_penalty_gives_cheapest_plan(self, _fetch, _nom):
        s = self.plan(stop_penalty=0).json()["summary"]
        self.assertEqual(s["total_fuel_cost"], s["cheapest_possible"]["total_fuel_cost"])

    @mock.patch("routing.services.planner.fetch_route", return_value=FAKE)
    def test_repeat_request_uses_cache(self, fetch, _nom):
        self.plan()
        res = self.plan(method="post")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["meta"]["routing_api_calls"], 0)
        fetch.assert_called_once()

    @mock.patch("routing.services.planner.fetch_route", return_value=FAKE)
    def test_response_is_fast(self, _fetch, _nom):
        self.plan()  # warm the station index
        cache.clear()
        data = self.plan().json()
        self.assertLess(data["meta"]["timings_ms"]["total"], 500)

    @mock.patch("routing.services.planner.fetch_route", return_value=SHORT)
    def test_short_trip_has_no_stops(self, _fetch, _nom):
        data = self.plan(finish="Harrisburg, PA").json()
        self.assertEqual(data["fuel_stops"], [])
        self.assertEqual(data["summary"]["total_fuel_cost"], 0)

    @mock.patch("routing.services.planner.fetch_route", return_value=SHORT)
    def test_empty_tank_buys_fuel_at_start(self, _fetch, _nom):
        data = self.plan(finish="Harrisburg, PA", start_fuel_percent=5).json()
        self.assertGreaterEqual(len(data["fuel_stops"]), 1)
        self.assertGreater(data["summary"]["total_fuel_cost"], 0)

    def test_validation_errors(self, _nom):
        self.assertEqual(self.client.get("/api/route/", {"start": "Chicago, IL"}).status_code, 400)
        self.assertEqual(self.plan(start_fuel_percent=150).status_code, 400)
        res = self.plan(start="Nowhere, ZZ")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"], "location_not_found")
        self.assertEqual(self.plan(start="48.85,2.35").status_code, 400)  # Paris

    @mock.patch("routing.services.planner.fetch_route", side_effect=RoutingError("down"))
    def test_routing_failure_is_502(self, _fetch, _nom):
        self.assertEqual(self.plan().status_code, 502)

    def test_health_and_map_page(self, _nom):
        self.assertEqual(self.client.get("/api/health/").json()["fuel_stations"], 6626)
        self.assertContains(self.client.get("/"), "Fuel Route Planner")
