# Fuel Route Planner API

A Django REST API that takes a start and finish location in the USA and returns:

- the driving route as a map (GeoJSON, plus an interactive Leaflet page),
- the most cost-effective places to refuel, for a truck with a **500-mile range**,
- the **total money spent on fuel** at **10 miles per gallon**.

<img width="853" height="449" alt="image" src="https://github.com/user-attachments/assets/b58666ae-2ffa-42a2-a488-daafbf82935c" />


Fuel prices come from the provided OPIS file (`data/fuel-prices-for-be-assessment.csv`).
Routing uses the free, keyless [OSRM](https://project-osrm.org/) API, and **each request makes at most one routing call** (zero when the route is cached).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations                    # imports + geocodes 6,626 US truck stops (~1 s)
python manage.py runserver
```

- Interactive map: http://127.0.0.1:8000/
- API: http://127.0.0.1:8000/api/route/
- Postman collection: `postman/fuel-route-planner.postman_collection.json`
- Tests: `python manage.py test`

Requires Python 3.12+ (Django 6.1).

## API

### `POST /api/route/` (or `GET` with the same fields as query params)

```json
{
  "start": "New York, NY",
  "finish": "Los Angeles, CA",
  "start_fuel_percent": 100,
  "stop_penalty": 10,
  "include_geometry": true
}
```

| Field | Required | Description |
|---|---|---|
| `start`, `finish` | yes | `"City, ST"`, `"City State"`, a 5-digit ZIP, `"lat,lon"`, or a street address |
| `start_fuel_percent` | no | Tank level when leaving. Default `100` (full tank) |
| `stop_penalty` | no | Dollar cost charged per stop so the planner skips tiny top-ups. Default `10`. `0` = cheapest fuel regardless of stops |
| `include_geometry` | no | Include the GeoJSON map. Default `true` |

Real response for New York to Los Angeles (trimmed: 2 of 6 stops shown, `map` omitted):

```json
{
  "start":  {"query": "New York, NY", "label": "New York, NY", "lat": 40.7554, "lon": -73.98286, "resolved_by": "gazetteer"},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.05223, "lon": -118.24368, "resolved_by": "gazetteer"},
  "summary": {
    "distance_miles": 2795.6,
    "duration_hours": 49.72,
    "fuel_stops": 6,
    "gallons_purchased": 229.56,
    "total_fuel_cost": 700.89,
    "gallons_burned": 279.56,
    "average_price_on_route": 3.492,
    "savings_vs_average_price": 100.62,
    "cheapest_possible": {"fuel_stops": 16, "total_fuel_cost": 693.77}
  },
  "fuel_stops": [
    {"stop": 1, "opis_id": 72445, "name": "SHEETZ #639", "address": "I-80 Exit 223", "city": "Youngstown", "state": "OH",
     "lat": 41.09978, "lon": -80.64952, "price_per_gallon": 3.059, "route_mile": 392.0, "detour_miles": 3.7,
     "fuel_on_arrival_gallons": 10.8, "gallons": 35.4, "cost": 108.29},
    {"stop": 3, "opis_id": 68368, "name": "AKAL TRAVEL CENTER", "address": "I-80 EX 360", "city": "Waco", "state": "NE",
     "lat": 40.9198, "lon": -97.4534, "price_per_gallon": 2.799, "route_mile": 1336.0, "detour_miles": 6.8,
     "fuel_on_arrival_gallons": 0.0, "gallons": 50.0, "cost": 139.95}
  ],
  "map": {"type": "FeatureCollection", "features": ["route LineString, start, finish, one Point per fuel stop"]},
  "meta": {
    "routing_api_calls": 0,
    "route_cache_hit": true,
    "stations_considered": 454,
    "timings_ms": {"geocoding": 0.1, "routing": 10.9, "optimization": 52.4, "total": 63.6},
    "assumptions": {"vehicle_range_miles": 500.0, "miles_per_gallon": 10.0, "tank_gallons": 50.0,
                    "start_fuel_percent": 100.0, "stop_penalty_usd": 10.0, "max_detour_miles": 10.0}
  }
}
```

This was a repeat request, so the route came from cache (0 routing calls, 64 ms). The first request made 1 routing call and took about 1.2 s in total, almost all of it the OSRM call.

Errors: `400` invalid input or location not found / outside the USA, `422` no feasible fuel plan (a stretch longer than 500 miles with no station), `502` routing provider down.

`GET /api/health/` returns the number of loaded stations.

## How it works

```
request ─► geocode start/finish (offline, 0 API calls)
        ─► OSRM route (1 API call, cached 24 h)
        ─► stations within 10 mi of the route (in-memory KD-tree, ~5 ms)
        ─► cheapest refuelling plan (greedy + DP, ~10 ms)
        ─► JSON + GeoJSON
```

**1. Station geocoding happens once, at import.** The CSV has no coordinates, only highway exits and towns. `load_fuel_stations` matches every US town against an offline gazetteer (US ZIP centroids + GeoNames towns, bundled as two small files in `data/`) and stores lat/lon in the database. All 6,626 US stations match. Canadian rows are skipped (the task is USA only), and stations listed several times are merged at their lowest price.

**2. User locations are also resolved offline** for `City, ST`, ZIP and `lat,lon` inputs. Only a full street address falls back to Nominatim (OpenStreetMap). So a normal request makes exactly one external call: the OSRM route.

**3. Finding stations on the route.** The route is resampled every 0.5 mi. All stations live in a KD-tree (on 3D unit vectors, so distances are correct at any latitude), loaded once per process. One `sparse_distance_matrix` query returns every station within `MAX_DETOUR_MILES` of the route, pinned to the route mile of its closest point.

**4. Choosing fuel stops.** This is the classic *gas station problem*:

- `plan_fuel_stops` is the greedy algorithm that is provably optimal for a fixed route: at each station, if a cheaper one is within a full tank's reach, buy just enough to get there; otherwise fill up and go to the cheapest station in reach. A test checks it against an exact linear-programming solution on 400 random routes.
- Pure cost minimisation produces silly plans (stop for 3 gallons to save 20 cents). `choose_stops` is a dynamic program over tank levels that minimises `fuel cost + stop_penalty × stops`, then the greedy computes exact gallons on the chosen stations. For New York to Los Angeles, the default $10 per stop cuts the plan from 16 stops to 6 for $7.12 (1%) more fuel. The response shows both, so the trade-off is visible. A test checks the DP against brute force on 250 random routes.

**5. Speed.** Everything except the OSRM call takes about 50 to 60 ms for a cross-country trip (the OSRM call itself is about 1 s). Routes are cached by coordinates, so repeat requests make zero API calls and return in milliseconds.

## Assumptions

- The truck leaves with a full tank (change with `start_fuel_percent`). "Total money spent" is what is paid at the recommended stops.
- Station positions are town-level (the CSV has no coordinates), so `detour_miles` is approximate; stations up to 10 mi from the route count as on it. The extra miles of the detour itself are not added to fuel use.
- Prices are the CSV's retail price. No taxes or discounts.

## Configuration

Environment variables (see `.env.example`): `OSRM_URL` (point at a self-hosted OSRM in production; the public demo server is rate-limited), `VEHICLE_RANGE_MILES`, `VEHICLE_MPG`, `MAX_DETOUR_MILES`, `STOP_PENALTY_USD`, `ROUTE_CACHE_SECONDS`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`.

For production, swap the in-process cache for Redis so the route cache is shared across workers.

## Project layout

```
config/                     Django settings and URLs
routing/
  models.py                 FuelStation
  management/commands/      load_fuel_stations
  services/
    geocoding.py            offline gazetteer + Nominatim fallback
    osrm.py                 single routing call
    stations.py             in-memory KD-tree of stations
    optimizer.py            greedy optimal plan + stop-penalty DP
    planner.py              orchestration, caching, response
  views.py, serializers.py  DRF endpoint
  templates/routing/map.html  Leaflet demo page (Esri basemap, no key)
  tests/                    optimizer (LP + brute force), geocoding, API
data/                       fuel CSV + offline gazetteer
scripts/build_places.py     rebuilds the gazetteer files
postman/                    Postman collection
```

Data: OpenStreetMap / OSRM (ODbL), GeoNames (CC BY 4.0), US ZIP code centroids. Map tiles: Esri.
