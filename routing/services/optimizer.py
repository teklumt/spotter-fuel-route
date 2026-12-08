"""Cheapest refuelling plan along a fixed route (the classic "gas station problem").

Greedy rule, which is optimal for a single fixed path with linear prices:

* At a station, look ahead as far as a full tank reaches.
* If a cheaper station is in reach, buy just enough fuel to get there.
* Otherwise fill the tank (or buy just enough to finish) and drive to the
  cheapest station in reach.

The start is a node where nothing can be bought: the truck drives on its
starting fuel to the cheapest station it can reach (or straight to the end).
"""
from dataclasses import dataclass, field

EPS = 1e-9


class NoFeasiblePlan(ValueError):
    """Some stretch of the route is longer than the vehicle's range with no station in between."""


@dataclass(frozen=True)
class StationOnRoute:
    key: int  # caller's identifier (index into the station list)
    mile: float
    price: float


@dataclass
class Purchase:
    station: StationOnRoute
    gallons: float
    cost: float
    fuel_on_arrival: float  # gallons in the tank when pulling in


@dataclass
class FuelPlan:
    purchases: list = field(default_factory=list)

    @property
    def total_cost(self):
        return sum(p.cost for p in self.purchases)

    @property
    def total_gallons(self):
        return sum(p.gallons for p in self.purchases)


def plan_fuel_stops(stations, total_miles, range_miles, mpg, start_fuel_gallons=None) -> FuelPlan:
    capacity = range_miles / mpg
    fuel = capacity if start_fuel_gallons is None else min(max(start_fuel_gallons, 0.0), capacity)
    stops = sorted((s for s in stations if 0 <= s.mile <= total_miles), key=lambda s: (s.mile, s.price))
    plan = FuelPlan()

    def reachable_from(idx, mile, miles_available):
        """Indices of stations strictly after `idx` within `miles_available` of `mile`."""
        out = []
        for k in range(idx + 1, len(stops)):
            if stops[k].mile - mile > miles_available + EPS:
                break
            out.append(k)
        return out

    def cheapest(indices):
        # Cheapest wins; among equal prices take the farthest one (fewer stops).
        return min(indices, key=lambda k: (stops[k].price, -stops[k].mile))

    def gap_error(mile):
        nxt = next((s.mile for s in stops if s.mile > mile + EPS), total_miles)
        return NoFeasiblePlan(
            f"No fuel station within range after mile {mile:.0f}: the next one is at mile {nxt:.0f} "
            f"({nxt - mile:.0f} mi away) but the range is {range_miles:.0f} mi."
        )

    # Leg from the start, on the fuel already in the tank.
    mile = 0.0
    if total_miles <= fuel * mpg + EPS:
        return plan
    options = reachable_from(-1, mile, fuel * mpg)
    if not options:
        raise gap_error(mile)
    cur = cheapest(options)
    fuel -= (stops[cur].mile - mile) / mpg
    mile = stops[cur].mile

    while True:
        here = stops[cur]
        ahead = reachable_from(cur, mile, range_miles)
        cheaper = next((k for k in ahead if stops[k].price < here.price - EPS), None)
        dest_in_reach = total_miles - mile <= range_miles + EPS

        if dest_in_reach and (cheaper is None or total_miles <= stops[cheaper].mile):
            need = (total_miles - mile) / mpg
            _buy(plan, here, need - fuel, fuel)
            return plan

        if cheaper is not None:
            need = (stops[cheaper].mile - mile) / mpg
            fuel = _buy(plan, here, need - fuel, fuel)
            nxt = cheaper
        else:
            if not ahead:
                raise gap_error(mile)
            fuel = _buy(plan, here, capacity - fuel, fuel)
            nxt = cheapest(ahead)

        fuel -= (stops[nxt].mile - mile) / mpg
        mile = stops[nxt].mile
        cur = nxt


def _buy(plan, station, gallons, fuel_on_arrival):
    """Record a purchase (if any) and return the new tank level."""
    if gallons > EPS:
        plan.purchases.append(Purchase(station, gallons, gallons * station.price, fuel_on_arrival))
        return fuel_on_arrival + gallons
    return fuel_on_arrival


def choose_stops(stations, total_miles, range_miles, mpg, start_fuel_gallons=None,
                 stop_penalty=0.0, resolution_gallons=0.05):
    """Pick which stations to use when every stop also has a fixed cost (time, hassle).

    Pure cost minimisation happily stops for 3 gallons to save 20 cents. This DP
    minimises  fuel cost + stop_penalty * number_of_stops  over a grid of tank
    levels (0.05 gal steps). Fuel use is measured from the start of the route, so
    rounding never accumulates across legs. The exact gallons are then computed by
    `plan_fuel_stops` on the chosen subset.

    Runs in O(stations x tank_levels) with numpy: a few ms for a cross-country route.
    """
    import numpy as np

    stops = sorted((s for s in stations if 0 <= s.mile <= total_miles), key=lambda s: (s.mile, s.price))
    if stop_penalty <= 0 or not stops:
        return stops

    capacity = range_miles / mpg
    levels = int(round(capacity / resolution_gallons))
    start = capacity if start_fuel_gallons is None else min(max(start_fuel_gallons, 0.0), capacity)
    grid = np.arange(levels + 1)
    inf = np.inf

    # Fuel used up to each point, in grid units, rounded on the absolute scale.
    marks = [0.0] + [s.mile for s in stops] + [total_miles]
    used = np.floor(np.asarray(marks) / mpg / resolution_gallons + 1e-9).astype(int)
    shifts = np.diff(used)  # shifts[i]: units burned on the leg arriving at node i+1

    def travel(cost, k):
        out = np.full(levels + 1, inf)
        if k <= levels:
            out[: levels + 1 - k] = cost[k:]
        return out

    cost = np.full(levels + 1, inf)
    cost[int(np.floor(start / resolution_gallons + 1e-9))] = 0.0
    decisions = []  # per station: (bought mask, source level)
    for i, s in enumerate(stops):
        cost = travel(cost, shifts[i])
        unit = s.price * resolution_gallons
        shifted = cost - grid * unit  # going from level f to g costs (g - f) * unit
        run_min = np.minimum.accumulate(shifted)
        src = np.maximum.accumulate(np.where(shifted == run_min, grid, 0))
        buy_cost = np.full(levels + 1, inf)
        buy_cost[1:] = run_min[:-1] + grid[1:] * unit + stop_penalty  # source strictly below g
        buy_src = np.zeros(levels + 1, dtype=int)
        buy_src[1:] = src[:-1]
        mask = buy_cost < cost
        cost = np.where(mask, buy_cost, cost)
        decisions.append((mask, buy_src))

    final = travel(cost, shifts[-1])
    if not np.isfinite(final).any():
        return stops  # let plan_fuel_stops raise a precise NoFeasiblePlan

    level = int(np.argmin(final)) + shifts[-1]  # tank level when leaving the last station
    chosen = []
    for i in range(len(stops) - 1, -1, -1):
        mask, src = decisions[i]
        if mask[level]:
            chosen.append(stops[i])
            level = int(src[level])
        level += shifts[i]
    return list(reversed(chosen))
