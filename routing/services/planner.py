"""Glue: locations -> one routing call -> stations on the route -> cheapest fuel plan."""
import hashlib
import logging
import time

import numpy as np
from django.conf import settings
from django.core.cache import cache

from . import geo
from .geocoding import geocode
from .optimizer import NoFeasiblePlan, StationOnRoute, choose_stops, plan_fuel_stops
from .osrm import Route, fetch_route
from .stations import get_index

logger = logging.getLogger(__name__)

SAMPLE_STEP_MILES = 0.5


def _route_cache_key(start, finish):
    raw = f"{start.lat:.5f},{start.lon:.5f};{finish.lat:.5f},{finish.lon:.5f}"
    return "route:v1:" + hashlib.sha1(raw.encode()).hexdigest()


def get_route(start, finish):
    """Route between two points; at most one call to the routing API per unique pair."""
    key = _route_cache_key(start, finish)
    cached = cache.get(key)
    if cached is not None:
        return cached, False
    route = fetch_route(start.lat, start.lon, finish.lat, finish.lon)
    cache.set(key, route)
    return route, True


def plan_trip(start_query, finish_query, start_fuel_percent=100.0, include_geometry=True, stop_penalty=None):
    cfg = settings.FUEL_ROUTE
    if stop_penalty is None:
        stop_penalty = cfg["STOP_PENALTY"]
    t0 = time.perf_counter()

    start = geocode(start_query)
    finish = geocode(finish_query)
    t_geo = time.perf_counter()

    route, called_api = get_route(start, finish)
    t_route = time.perf_counter()

    plan, cheapest, stations_on_route, route_info = _optimize(route, start_fuel_percent, stop_penalty, cfg)
    t_opt = time.perf_counter()

    result = _build_response(start, finish, route, plan, cheapest, stations_on_route, route_info,
                             cfg, include_geometry)
    result["meta"] = {
        "routing_api_calls": 1 if called_api else 0,
        "route_cache_hit": not called_api,
        "stations_considered": len(stations_on_route),
        "timings_ms": {
            "geocoding": round((t_geo - t0) * 1000, 1),
            "routing": round((t_route - t_geo) * 1000, 1),
            "optimization": round((t_opt - t_route) * 1000, 1),
            "total": round((time.perf_counter() - t0) * 1000, 1),
        },
        "assumptions": {
            "vehicle_range_miles": cfg["VEHICLE_RANGE_MILES"],
            "miles_per_gallon": cfg["MPG"],
            "tank_gallons": cfg["VEHICLE_RANGE_MILES"] / cfg["MPG"],
            "start_fuel_percent": start_fuel_percent,
            "stop_penalty_usd": stop_penalty,
            "max_detour_miles": cfg["MAX_DETOUR_MILES"],
        },
    }
    return result


def _optimize(route: Route, start_fuel_percent, stop_penalty, cfg):
    coords = np.asarray(route.coordinates, dtype=float)
    lon, lat = coords[:, 0], coords[:, 1]
    cum = geo.cumulative_miles(lat, lon)
    if cum[-1] > 0:
        cum *= route.distance_miles / cum[-1]  # align with the road distance OSRM reports

    s_lat, s_lon, s_miles = geo.resample(lat, lon, cum, SAMPLE_STEP_MILES)
    index = get_index()
    candidates = index.along_route(s_lat, s_lon, s_miles, cfg["MAX_DETOUR_MILES"])

    on_route = [StationOnRoute(c.index, c.route_mile, float(index.price[c.index])) for c in candidates]
    detours = {c.index: c.detour_miles for c in candidates}

    kwargs = dict(
        total_miles=route.distance_miles,
        range_miles=cfg["VEHICLE_RANGE_MILES"],
        mpg=cfg["MPG"],
        start_fuel_gallons=cfg["VEHICLE_RANGE_MILES"] / cfg["MPG"] * start_fuel_percent / 100.0,
    )
    # Cheapest possible plan, ignoring how many stops it takes.
    cheapest = plan_fuel_stops(on_route, **kwargs)
    plan = cheapest
    if stop_penalty > 0 and len(cheapest.purchases) > 1:
        # Same algorithm restricted to the stops worth making once each stop has a cost.
        try:
            plan = plan_fuel_stops(choose_stops(on_route, stop_penalty=stop_penalty, **kwargs), **kwargs)
        except NoFeasiblePlan:  # grid rounding at the very edge of the range: keep the exact plan
            plan = cheapest
        if plan.total_cost + stop_penalty * len(plan.purchases) > \
                cheapest.total_cost + stop_penalty * len(cheapest.purchases):
            plan = cheapest
    return plan, cheapest, on_route, {"lat": lat, "lon": lon, "detours": detours}


def _build_response(start, finish, route, plan, cheapest, on_route, info, cfg, include_geometry):
    index = get_index()
    mpg = cfg["MPG"]
    stops = []
    for n, p in enumerate(plan.purchases, start=1):
        s = index.stations[p.station.key]
        stops.append({
            "stop": n,
            "opis_id": s.opis_id,
            "name": s.name,
            "address": s.address,
            "city": s.city,
            "state": s.state,
            "lat": round(s.latitude, 5),
            "lon": round(s.longitude, 5),
            "price_per_gallon": round(p.station.price, 3),
            "route_mile": round(p.station.mile, 1),
            "detour_miles": round(info["detours"][p.station.key], 1),
            "fuel_on_arrival_gallons": round(p.fuel_on_arrival, 2),
            "gallons": round(p.gallons, 2),
            "cost": round(p.cost, 2),
        })

    total_gallons_burned = route.distance_miles / mpg
    avg_price = float(np.mean([s.price for s in on_route])) if on_route else None
    summary = {
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_seconds / 3600, 2),
        "fuel_stops": len(stops),
        "gallons_purchased": round(plan.total_gallons, 2),
        "total_fuel_cost": round(plan.total_cost, 2),
        "gallons_burned": round(total_gallons_burned, 2),
        "average_price_on_route": round(avg_price, 3) if avg_price else None,
        "savings_vs_average_price": (
            round(plan.total_gallons * avg_price - plan.total_cost, 2) if avg_price else None
        ),
        "cheapest_possible": {
            "fuel_stops": len(cheapest.purchases),
            "total_fuel_cost": round(cheapest.total_cost, 2),
        },
    }

    result = {
        "start": start.as_dict(),
        "finish": finish.as_dict(),
        "summary": summary,
        "fuel_stops": stops,
    }
    if include_geometry:
        keep = geo.simplify(info["lat"], info["lon"])
        line = [[round(float(info["lon"][i]), 5), round(float(info["lat"][i]), 5)] for i in keep]
        result["map"] = _geojson(start, finish, line, stops)
    return result


def _geojson(start, finish, line, stops):
    features = [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": line},
         "properties": {"kind": "route"}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [start.lon, start.lat]},
         "properties": {"kind": "start", "label": start.label}},
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [finish.lon, finish.lat]},
         "properties": {"kind": "finish", "label": finish.label}},
    ]
    for s in stops:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
            "properties": {"kind": "fuel_stop", "stop": s["stop"], "label": s["name"],
                           "price_per_gallon": s["price_per_gallon"], "gallons": s["gallons"],
                           "cost": s["cost"], "route_mile": s["route_mile"]},
        })
    return {"type": "FeatureCollection", "features": features}
