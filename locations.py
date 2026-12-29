"""DatHost CS2 server location catalog grouped by Queued queue region.

DatHost location IDs are historical, not literal city names (for example
``dusseldorf`` is physically Frankfurt). City labels below follow DatHost's
official location mapping; DNS names follow ``<id with -> .dathost.net>``.
"""
from __future__ import annotations

# id, physical city label, country, Queued queue region
_RAW = [
    # North America
    ("dallas", "Dallas", "United States", "NA"),
    ("chicago", "Chicago", "United States", "NA"),
    ("new_york_city", "New York", "United States", "NA"),
    ("atlanta", "Atlanta", "United States", "NA"),
    ("miami", "Miami", "United States", "NA"),
    ("denver", "Denver", "United States", "NA"),
    ("los_angeles", "Los Angeles", "United States", "NA"),
    ("portland", "Seattle", "United States", "NA"),
    ("beauharnois", "Toronto", "Canada", "NA"),
    # Latin America (grouped with the NA queue region)
    ("sao_paulo", "São Paulo", "Brazil", "NA"),
    ("buenos_aires", "Buenos Aires", "Argentina", "NA"),
    ("santiago", "Santiago", "Chile", "NA"),
    # Europe
    ("dusseldorf", "Frankfurt", "Germany", "EU"),
    ("bristol", "London", "United Kingdom", "EU"),
    ("strasbourg", "Paris", "France", "EU"),
    ("amsterdam", "Amsterdam", "Netherlands", "EU"),
    ("stockholm", "Stockholm", "Sweden", "EU"),
    ("warsaw", "Warsaw", "Poland", "EU"),
    ("prague", "Prague", "Czechia", "EU"),
    ("copenhagen", "Copenhagen", "Denmark", "EU"),
    ("helsinki", "Helsinki", "Finland", "EU"),
    ("dublin", "Dublin", "Ireland", "EU"),
    ("milan", "Milan", "Italy", "EU"),
    ("barcelona", "Madrid", "Spain", "EU"),
    ("oslo", "Oslo", "Norway", "EU"),
    ("bucharest", "Bucharest", "Romania", "EU"),
    ("istanbul", "Istanbul", "Turkey", "EU"),
    ("dubai", "Dubai", "United Arab Emirates", "EU"),
    ("johannesburg", "Johannesburg", "South Africa", "EU"),
    # Asia-Pacific
    ("singapore", "Singapore", "Singapore", "ASIA"),
    ("tokyo", "Tokyo", "Japan", "ASIA"),
    ("seoul", "Seoul", "South Korea", "ASIA"),
    ("hong_kong", "Hong Kong", "Hong Kong", "ASIA"),
    ("sydney", "Sydney", "Australia", "ASIA"),
    ("perth", "Perth", "Australia", "ASIA"),
    ("mumbai", "Mumbai", "India", "ASIA"),
    ("auckland", "Auckland", "New Zealand", "ASIA"),
]

DEFAULTS = {
    "NA": ("DATHOST_LOCATION_NA", "dallas"),
    "EU": ("DATHOST_LOCATION_EU", "dusseldorf"),
    "ASIA": ("DATHOST_LOCATION_ASIA", "singapore"),
}

LOCATIONS = [
    {
        "id": loc_id,
        "city": city,
        "country": country,
        "region": region,
        "dns": loc_id.replace("_", "-") + ".dathost.net",
    }
    for loc_id, city, country, region in _RAW
]
BY_ID = {loc["id"]: loc for loc in LOCATIONS}


def default_location(region: str) -> str:
    from config import CFG
    key, fallback = DEFAULTS.get(str(region or "").upper(), DEFAULTS["NA"])
    return (CFG.get(key) or fallback).strip() or fallback


def all_locations(available=None) -> list[dict]:
    """All catalog locations; optionally keep only DatHost-available location IDs."""
    if available is None:
        return [dict(x) for x in LOCATIONS]
    allowed = {str(x) for x in available}
    return [dict(x) for x in LOCATIONS if x["id"] in allowed]


def for_region(region: str, available=None) -> list[dict]:
    region = str(region or "").upper()
    rows = all_locations(available=available)
    return [x for x in rows if x["region"] == region]


def valid_for_region(region: str, location_id: str, available=None) -> bool:
    return any(x["id"] == location_id for x in for_region(region, available=available))


def get(location_id: str) -> dict:
    row = BY_ID.get(str(location_id or ""))
    return dict(row) if row else {}


def label(location_id: str) -> str:
    row = get(location_id)
    return row.get("city") or str(location_id or "")
