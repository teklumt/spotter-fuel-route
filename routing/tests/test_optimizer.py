import random

import numpy as np
from django.test import SimpleTestCase
from scipy.optimize import linprog

from itertools import combinations

from routing.services.optimizer import NoFeasiblePlan, StationOnRoute, choose_stops, plan_fuel_stops

RANGE, MPG = 500.0, 10.0
CAP = RANGE / MPG


def S(key, mile, price):
    return StationOnRoute(key, mile, price)


def lp_optimum(stations, total, start_fuel):
    """Exact minimum fuel cost via linear programming (ground truth for the greedy)."""
    st = sorted(stations, key=lambda s: s.mile)
    n = len(st)
    if n == 0:
        return 0.0 if total <= start_fuel * MPG else None
    c = np.array([s.price for s in st])
    A, b = [], []
    for k in range(n):
        # Tank level right after buying at k must not exceed capacity.
        A.append([1.0 if j <= k else 0.0 for j in range(n)])
        b.append(CAP - start_fuel + st[k].mile / MPG)
        # Must reach station k with fuel >= 0 (purchases before k only).
        A.append([-1.0 if j < k else 0.0 for j in range(n)])
        b.append(start_fuel - st[k].mile / MPG)
    A.append([-1.0] * n)  # reach the destination
    b.append(start_fuel - total / MPG)
    res = linprog(c, A_ub=A, b_ub=b, bounds=[(0, None)] * n, method="highs")
    return res.fun if res.status == 0 else None


class OptimizerTests(SimpleTestCase):
    def test_short_trip_needs_no_stop(self):
        plan = plan_fuel_stops([S(0, 100, 3.0)], 450, RANGE, MPG)
        self.assertEqual(plan.purchases, [])
        self.assertEqual(plan.total_cost, 0)

    def test_buys_only_what_is_needed_to_finish(self):
        # 700 mi, full tank: must stop once; cheapest in reach is the $3 one at mile 400.
        plan = plan_fuel_stops([S(0, 300, 4.0), S(1, 400, 3.0)], 700, RANGE, MPG)
        self.assertEqual([p.station.key for p in plan.purchases], [1])
        # Arrive with 10 gal, need 30 gal for the last 300 mi -> buy 20 gal.
        self.assertAlmostEqual(plan.purchases[0].gallons, 20.0)
        self.assertAlmostEqual(plan.total_cost, 60.0)

    def test_buys_a_little_then_fills_at_cheaper_station(self):
        stations = [S(0, 450, 5.0), S(1, 600, 3.0)]
        plan = plan_fuel_stops(stations, 1000, RANGE, MPG)
        self.assertEqual([p.station.key for p in plan.purchases], [0, 1])
        self.assertAlmostEqual(plan.purchases[0].gallons, 10.0)  # just enough to reach the $3 stop
        self.assertAlmostEqual(plan.purchases[1].gallons, 40.0)  # just enough to finish

    def test_gap_longer_than_range_is_reported(self):
        with self.assertRaises(NoFeasiblePlan):
            plan_fuel_stops([S(0, 100, 3.0), S(1, 700, 3.0)], 1000, RANGE, MPG)

    def test_empty_tank_without_station_at_start(self):
        with self.assertRaises(NoFeasiblePlan):
            plan_fuel_stops([S(0, 50, 3.0)], 300, RANGE, MPG, start_fuel_gallons=0)

    def test_matches_linear_programming_optimum_on_random_routes(self):
        rng = random.Random(42)
        checked = 0
        for _ in range(400):
            total = rng.uniform(300, 3000)
            n = rng.randint(1, 40)
            stations = [S(i, rng.uniform(0, total), round(rng.uniform(2.7, 5.5), 3)) for i in range(n)]
            start_fuel = rng.choice([CAP, CAP / 2, CAP / 5])
            expected = lp_optimum(stations, total, start_fuel)
            try:
                plan = plan_fuel_stops(stations, total, RANGE, MPG, start_fuel_gallons=start_fuel)
            except NoFeasiblePlan:
                self.assertIsNone(expected, "greedy said infeasible but LP found a plan")
                continue
            self.assertIsNotNone(expected)
            self.assertAlmostEqual(plan.total_cost, expected, places=4)
            self._assert_plan_is_valid(plan, stations, total, start_fuel)
            checked += 1
        self.assertGreater(checked, 100)

    def _assert_plan_is_valid(self, plan, stations, total, start_fuel):
        bought = {p.station.key: p.gallons for p in plan.purchases}
        fuel, mile = start_fuel, 0.0
        for s in sorted(stations, key=lambda s: s.mile):
            fuel -= (s.mile - mile) / MPG
            mile = s.mile
            self.assertGreaterEqual(fuel, -1e-6)
            fuel += bought.get(s.key, 0.0)
            self.assertLessEqual(fuel, CAP + 1e-6)
        self.assertGreaterEqual(fuel - (total - mile) / MPG, -1e-6)


class StopPenaltyTests(SimpleTestCase):
    def objective(self, plan, penalty):
        return plan.total_cost + penalty * len(plan.purchases)

    def best_by_brute_force(self, stations, total, start_fuel, penalty):
        best = None
        for r in range(len(stations) + 1):
            for subset in combinations(stations, r):
                try:
                    plan = plan_fuel_stops(subset, total, RANGE, MPG, start_fuel_gallons=start_fuel)
                except NoFeasiblePlan:
                    continue
                val = self.objective(plan, penalty)
                best = val if best is None else min(best, val)
        return best

    def test_avoids_tiny_top_ups(self):
        # Pure cost: buy 20 gal at mile 300, then 5 gal at mile 700 to save 10 cents/gal.
        stations = [S(0, 300, 3.00), S(1, 700, 2.90)]
        all_plan = plan_fuel_stops(stations, 750, RANGE, MPG)
        self.assertEqual([round(p.gallons, 6) for p in all_plan.purchases], [20, 5])
        self.assertAlmostEqual(all_plan.total_cost, 74.5)
        # With a $10 cost per stop, one 25 gal stop ($75) is the better plan.
        plan = plan_fuel_stops(choose_stops(stations, 750, RANGE, MPG, stop_penalty=10), 750, RANGE, MPG)
        self.assertEqual([p.station.key for p in plan.purchases], [0])
        self.assertAlmostEqual(plan.total_cost, 75.0)

    def test_matches_brute_force_on_small_routes(self):
        rng = random.Random(7)
        for _ in range(250):
            total = rng.uniform(400, 1600)
            stations = [S(i, rng.uniform(0, total), round(rng.uniform(2.8, 4.5), 3)) for i in range(rng.randint(2, 9))]
            start_fuel = rng.choice([CAP, CAP / 2, CAP / 5])
            penalty = rng.choice([2, 10, 40])
            expected = self.best_by_brute_force(stations, total, start_fuel, penalty)
            chosen = choose_stops(stations, total, RANGE, MPG, start_fuel, stop_penalty=penalty)
            try:
                plan = plan_fuel_stops(chosen, total, RANGE, MPG, start_fuel_gallons=start_fuel)
            except NoFeasiblePlan:
                self.assertIsNone(expected)
                continue
            got = self.objective(plan, penalty)
            # Fuel is discretised to 0.1 gal inside the DP, so allow a few cents of slack.
            self.assertLessEqual(got, expected + 0.25, (stations, total, start_fuel, penalty))
