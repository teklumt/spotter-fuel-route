"""Small text helpers shared by the geocoder and the data loaders."""

import re

STATE_NAMES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}
STATE_BY_NAME = {v.lower(): k for k, v in STATE_NAMES.items()}

_PREFIXES = [
    (r"^(saint|st\.?)\s+", "st "),
    (r"^(sainte|ste\.?)\s+", "ste "),
    (r"^(fort|ft\.?)\s+", "fort "),
    (r"^(mount|mt\.?)\s+", "mount "),
    (r"^(north|n\.?)\s+", "north "),
    (r"^(south|s\.?)\s+", "south "),
    (r"^(east|e\.?)\s+", "east "),
    (r"^(west|w\.?)\s+", "west "),
]


def normalize_place(name: str) -> str:
    """Canonical form for matching place names: 'St. Louis' == 'Saint Louis' == 'st louis'."""
    s = (name or "").lower().strip()
    for pattern, repl in _PREFIXES:
        s = re.sub(pattern, repl, s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def to_state_abbr(value: str):
    """'TX' / 'tx' / 'Texas' -> 'TX'; anything else -> None."""
    v = (value or "").strip()
    if v.upper() in STATE_NAMES:
        return v.upper()
    return STATE_BY_NAME.get(v.lower())
