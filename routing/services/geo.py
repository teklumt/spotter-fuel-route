"""Vectorized geometry helpers (numpy only)."""
import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def to_unit_xyz(lat, lon):
    """Lat/lon in degrees -> points on the unit sphere (for KD-tree lookups)."""
    lat, lon = np.radians(lat), np.radians(lon)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles):
    """Great-circle distance in miles -> straight chord length on the unit sphere."""
    return 2 * np.sin(np.asarray(miles) / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0.0, 1.0))


def cumulative_miles(lat, lon):
    seg = haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    return np.concatenate(([0.0], np.cumsum(seg)))


def resample(lat, lon, cum, step_miles):
    """Points every `step_miles` along the polyline (plus the exact end point)."""
    total = cum[-1]
    stops = np.append(np.arange(0.0, total, step_miles), total)
    return np.interp(stops, cum, lat), np.interp(stops, cum, lon), stops


def simplify(lat, lon, tolerance_miles=0.03):
    """Ramer-Douglas-Peucker on a local equirectangular projection. Returns kept indices."""
    n = len(lat)
    if n < 3:
        return np.arange(n)
    k = 69.0  # miles per degree latitude
    y = lat * k
    x = lon * k * np.cos(np.radians(lat))
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        dx, dy = x[j] - x[i], y[j] - y[i]
        px, py = x[i + 1:j] - x[i], y[i + 1:j] - y[i]
        norm = np.hypot(dx, dy)
        if norm == 0:
            d = np.hypot(px, py)
        else:
            d = np.abs(dx * py - dy * px) / norm
        m = int(np.argmax(d))
        if d[m] > tolerance_miles:
            idx = i + 1 + m
            keep[idx] = True
            stack.append((i, idx))
            stack.append((idx, j))
    return np.flatnonzero(keep)
