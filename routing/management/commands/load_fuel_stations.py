"""Import the OPIS fuel price CSV and geocode every truck stop offline.

    python manage.py load_fuel_stations [--csv path/to/file.csv]

Geocoding happens here, once, so the API never geocodes stations at request time.
"""
import csv
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routing.models import FuelStation
from routing.services.geocoding import lookup_place
from routing.services.stations import reset_index
from routing.text import STATE_NAMES


class Command(BaseCommand):
    help = "Load and geocode truck stops from the fuel price CSV (replaces existing rows)."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(settings.FUEL_ROUTE["FUEL_CSV"]))

    def handle(self, *args, **opts):
        path = opts["csv"]
        try:
            f = open(path, newline="", encoding="utf-8-sig")
        except OSError as exc:
            raise CommandError(f"Cannot open {path}: {exc}")

        best = {}
        rows = skipped_foreign = skipped_bad = 0
        with f:
            for row in csv.DictReader(f):
                rows += 1
                state = (row.get("State") or "").strip().upper()
                if state not in STATE_NAMES:
                    skipped_foreign += 1  # Canadian provinces etc. The task is USA only.
                    continue
                try:
                    opis_id = int(row["OPIS Truckstop ID"])
                    price = Decimal(row["Retail Price"].strip())
                except (KeyError, ValueError, InvalidOperation):
                    skipped_bad += 1
                    continue
                # The file lists some stops several times with different prices: keep the lowest.
                if opis_id in best and best[opis_id]["price"] <= price:
                    continue
                best[opis_id] = {
                    "opis_id": opis_id,
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": row["City"].strip(),
                    "state": state,
                    "rack_id": int(row["Rack ID"]) if (row.get("Rack ID") or "").strip().isdigit() else None,
                    "price": price,
                }

        stations, unmatched = [], []
        for rec in best.values():
            hit = lookup_place(rec["city"], rec["state"])
            if not hit:
                unmatched.append(f'{rec["city"]}, {rec["state"]}')
                continue
            stations.append(FuelStation(latitude=hit[0], longitude=hit[1], **rec))

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
        reset_index()

        self.stdout.write(self.style.SUCCESS(
            f"Loaded {len(stations)} US truck stops from {rows} rows "
            f"({len(best) - len(stations)} not geocoded, {skipped_foreign} non-US, "
            f"{skipped_bad} malformed, duplicates merged at lowest price)."
        ))
        if unmatched:
            self.stdout.write(self.style.WARNING("Not geocoded: " + "; ".join(sorted(set(unmatched))[:50])))
