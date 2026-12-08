"""In-memory spatial index of every truck stop, built once per process.

Finding the stations along a 2,800-mile route is a single KD-tree query
(sub-10 ms) instead of thousands of database or API lookups.
"""
import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from routing.models import FuelStation

from .geo import chord_to_miles, miles_to_chord, to_unit_xyz


@dataclass
class Candidate:
    index: int  # position in StationIndex arrays
    route_mile: float  # distance from the start, along the route, to the closest point
    detour_miles: float  # straight-line distance from the route to the station


class StationIndex:
    def __init__(self, stations):
        self.stations = list(stations)
        self.lat = np.array([s.latitude for s in self.stations], dtype=float)
        self.lon = np.array([s.longitude for s in self.stations], dtype=float)
        self.price = np.array([float(s.price) for s in self.stations], dtype=float)
        self.tree = cKDTree(to_unit_xyz(self.lat, self.lon)) if self.stations else None

    def __len__(self):
        return len(self.stations)

    def along_route(self, lat, lon, miles, max_detour_miles):
        """Stations within `max_detour_miles` of the (densely sampled) route points.

        `lat`, `lon`, `miles` describe route points sampled every ~0.5 mi.
        Each station is pinned to the route mile of its closest route point.
        """
        if self.tree is None or len(lat) == 0:
            return []
        route_tree = cKDTree(to_unit_xyz(lat, lon))
        pairs = route_tree.sparse_distance_matrix(
            self.tree, float(miles_to_chord(max_detour_miles)), output_type="ndarray"
        )
        if len(pairs) == 0:
            return []
        # pairs: (route_point_index, station_index, chord). Keep the closest route point per station.
        order = np.lexsort((pairs["v"], pairs["j"]))
        pairs = pairs[order]
        first = np.concatenate(([True], pairs["j"][1:] != pairs["j"][:-1]))
        best = pairs[first]
        return [
            Candidate(int(j), float(miles[i]), float(chord_to_miles(v)))
            for i, j, v in zip(best["i"], best["j"], best["v"])
        ]


_index = None
_lock = threading.Lock()


def get_index() -> StationIndex:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = StationIndex(FuelStation.objects.all().order_by("id"))
    return _index


def reset_index():
    global _index
    with _lock:
        _index = None
