# Fuel Route Planner API

Django API that takes a start and finish location in the USA and returns the route, the most cost-effective fuel stops for a truck with a 500-mile range, and the total fuel cost at 10 MPG.

<img width="853" height="449" alt="Fuel Route Planner" src="https://github.com/user-attachments/assets/b58666ae-2ffa-42a2-a488-daafbf82935c" />

Fuel prices come from the provided CSV. Routing uses the free [OSRM](https://project-osrm.org/) API, called once per trip.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations
python manage.py runserver
```

- Map page: http://127.0.0.1:8000/
- API: http://127.0.0.1:8000/api/route/
- Postman collection: `postman/fuel-route-planner.postman_collection.json`
- Tests: `python manage.py test`

## API

`POST /api/route/` (or `GET` with query params)

```json
{"start": "New York, NY", "finish": "Los Angeles, CA"}
```

Optional fields: `start_fuel_percent` (default 100), `stop_penalty` (default 10), `include_geometry` (default true).

Locations can be `City, ST`, a ZIP code, `lat,lon`, or a street address.

Response for New York to Los Angeles (trimmed):

```json
{
  "summary": {
    "distance_miles": 2795.6,
    "fuel_stops": 6,
    "gallons_purchased": 229.56,
    "total_fuel_cost": 700.89,
    "cheapest_possible": {"fuel_stops": 16, "total_fuel_cost": 693.77}
  },
  "fuel_stops": [
    {"stop": 1, "name": "SHEETZ #639", "city": "Youngstown", "state": "OH",
     "price_per_gallon": 3.059, "route_mile": 392.0, "gallons": 35.4, "cost": 108.29}
  ],
  "map": {"type": "FeatureCollection", "features": ["route line, start, finish, fuel stops"]},
  "meta": {"routing_api_calls": 1, "timings_ms": {"total": 1220}}
}
```

Errors: `400` bad input or location outside the USA, `422` no station within range on part of the route, `502` routing service down.

## How it works

1. **Stations are geocoded once.** The CSV has no coordinates, so `load_fuel_stations` matches each town to an offline US gazetteer and stores lat/lon. All 6,626 US stations match.
2. **User locations are resolved offline** too (City/ST, ZIP, lat/lon), so a request makes only one external call: the OSRM route. Repeat routes are cached and make none.
3. **Stations along the route** are found with an in-memory KD-tree: anything within 10 miles of the route, pinned to its mile marker.
4. **Fuel stops** use the greedy algorithm for the gas station problem: if a cheaper station is within range, buy just enough to reach it, otherwise fill up. It is optimal, and a test checks it against a linear programming solver.
5. **Fewer stops.** The cheapest plan often stops for a few gallons to save cents. A small dynamic program adds a cost per stop ($10 by default), which for New York to Los Angeles cuts 16 stops to 6 for $7 more. Set `stop_penalty` to 0 for the pure cheapest plan.

Everything after the OSRM call takes about 50 ms.

## Assumptions

- The truck starts with a full tank.
- Station locations are town-level, since the CSV has no coordinates.
- Duplicate stations keep their lowest price. Non-US rows are skipped.
