"""Build the offline US gazetteer used for geocoding (one-time, dev only).

Produces two small gzipped CSVs in data/:
  * us_places.csv.gz  -> normalized place name, state, lat, lon
  * us_zips.csv.gz    -> zip, lat, lon, city, state

Sources (both open data, bundled in pip packages, no network needed):
  * `zipcodes` package (US ZIP code centroids)
  * `reverse_geocoder` package (GeoNames cities1000, CC-BY 4.0)

Run:  pip install zipcodes reverse_geocoder && python scripts/build_places.py
"""

import csv
import gzip
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from routing.text import STATE_NAMES, normalize_place  # noqa: E402

import reverse_geocoder  # noqa: E402
import zipcodes  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
NAME_TO_ABBR = {v.lower(): k for k, v in STATE_NAMES.items()}


def main():
    sums = defaultdict(lambda: [0.0, 0.0, 0])
    zips = []
    for z in zipcodes.list_all():
        try:
            lat, lon = float(z["lat"]), float(z["long"])
        except (TypeError, ValueError):
            continue
        state = z["state"]
        if state not in STATE_NAMES:
            continue
        zips.append((z["zip_code"], lat, lon, z["city"], state))
        for name in {z["city"], *(z.get("acceptable_cities") or [])}:
            s = sums[(normalize_place(name), state)]
            s[0] += lat
            s[1] += lon
            s[2] += 1

    places = {k: (v[0] / v[2], v[1] / v[2]) for k, v in sums.items()}

    # GeoNames town centroids are more precise than averaged ZIP centroids,
    # so they win when both exist.
    gn = Path(reverse_geocoder.__file__).parent / "rg_cities1000.csv"
    with open(gn, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["cc"] != "US":
                continue
            state = NAME_TO_ABBR.get(row["admin1"].lower())
            if state:
                places[(normalize_place(row["name"]), state)] = (
                    float(row["lat"]),
                    float(row["lon"]),
                )

    with gzip.open(DATA / "us_places.csv.gz", "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "state", "lat", "lon"])
        for (name, state), (lat, lon) in sorted(places.items()):
            w.writerow([name, state, f"{lat:.5f}", f"{lon:.5f}"])

    with gzip.open(DATA / "us_zips.csv.gz", "wt", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["zip", "lat", "lon", "city", "state"])
        w.writerows(sorted(zips))

    print(f"{len(places)} places, {len(zips)} zips -> {DATA}")


if __name__ == "__main__":
    main()
