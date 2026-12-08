"""Synthetic OSRM-like routes for offline tests: straight segments between real
interstate towns, densified like a real OSRM geometry."""
import numpy as np

from routing.services.geo import cumulative_miles
from routing.services.geocoding import lookup_place
from routing.services.osrm import Route

# Roughly I-78 / I-76 / I-70 / I-44 / I-40 from New York City to Los Angeles.
NYC_TO_LA = [
    ("New York", "NY"), ("Allentown", "PA"), ("Harrisburg", "PA"), ("Breezewood", "PA"),
    ("Wheeling", "WV"), ("Columbus", "OH"), ("Indianapolis", "IN"), ("Effingham", "IL"),
    ("St. Louis", "MO"), ("Rolla", "MO"), ("Springfield", "MO"), ("Joplin", "MO"),
    ("Tulsa", "OK"), ("Oklahoma City", "OK"), ("Amarillo", "TX"), ("Tucumcari", "NM"),
    ("Albuquerque", "NM"), ("Gallup", "NM"), ("Flagstaff", "AZ"), ("Kingman", "AZ"),
    ("Barstow", "CA"), ("Los Angeles", "CA"),
]


def build_route(waypoints=NYC_TO_LA, step_deg=0.01):
    pts = [lookup_place(c, s) for c, s in waypoints]
    lat, lon = [], []
    for (a_lat, a_lon), (b_lat, b_lon) in zip(pts, pts[1:]):
        n = max(2, int(max(abs(b_lat - a_lat), abs(b_lon - a_lon)) / step_deg))
        lat.extend(np.linspace(a_lat, b_lat, n, endpoint=False))
        lon.extend(np.linspace(a_lon, b_lon, n, endpoint=False))
    lat.append(pts[-1][0])
    lon.append(pts[-1][1])
    lat, lon = np.array(lat), np.array(lon)
    miles = cumulative_miles(lat, lon)[-1]
    return Route(coordinates=np.column_stack((lon, lat)).tolist(), distance_miles=float(miles),
                 duration_seconds=float(miles / 60 * 3600))
