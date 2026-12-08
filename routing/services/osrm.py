"""Thin client for the free OSRM routing API (one HTTP call per route)."""
import logging
from dataclasses import dataclass

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344


class RoutingError(RuntimeError):
    """The routing provider failed or found no drivable route."""


@dataclass
class Route:
    coordinates: list  # [[lon, lat], ...] as returned by OSRM (GeoJSON order)
    distance_miles: float
    duration_seconds: float


def fetch_route(start_lat, start_lon, end_lat, end_lon) -> Route:
    cfg = settings.FUEL_ROUTE
    url = (
        f'{cfg["OSRM_URL"]}/route/v1/driving/'
        f"{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}"
    )
    params = {"overview": "full", "geometries": "geojson", "alternatives": "false", "steps": "false"}
    try:
        resp = requests.get(url, params=params, headers={"User-Agent": cfg["USER_AGENT"]},
                            timeout=cfg["OSRM_TIMEOUT"])
        data = resp.json()
    except requests.RequestException as exc:
        raise RoutingError(f"Routing service unavailable: {exc}") from exc
    except ValueError as exc:
        raise RoutingError(f"Routing service returned invalid JSON (HTTP {resp.status_code}).") from exc

    if resp.status_code != 200 or data.get("code") != "Ok" or not data.get("routes"):
        msg = data.get("message") or data.get("code") or f"HTTP {resp.status_code}"
        raise RoutingError(f"No drivable route found: {msg}")

    route = data["routes"][0]
    logger.info("OSRM route: %.0f mi, %d points", route["distance"] / METERS_PER_MILE,
                len(route["geometry"]["coordinates"]))
    return Route(
        coordinates=route["geometry"]["coordinates"],
        distance_miles=route["distance"] / METERS_PER_MILE,
        duration_seconds=route["duration"],
    )
