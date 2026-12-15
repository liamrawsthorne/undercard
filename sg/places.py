"""Venues and stations: one entry per real venue, and the nearest station to each."""

import re

from .common import FetchError, get_json, km_between, norm, slug, walk_minutes

OVERPASS = "https://overpass-api.de/api/interpreter"
STATIONS_QUERY = """
[out:json][timeout:90];
area["ISO3166-2"="GB-SCT"]->.sct;
(
  node["railway"="station"]["ref:crs"](area.sct);
  node["railway"="station"]["ref:crs"](54.6,-3.6,55.1,-1.4);
);
out tags center;
"""

# Used when OpenStreetMap can't be reached, so the site still says which station is near.
FALLBACK_STATIONS = [
    ("Glasgow Central", "GLC", 55.8591, -4.2581), ("Glasgow Queen Street", "GLQ", 55.8622, -4.2514),
    ("Argyle Street", "AGS", 55.8574, -4.2507), ("Charing Cross (Glasgow)", "CHC", 55.8646, -4.2698),
    ("High Street (Glasgow)", "HST", 55.8598, -4.2401), ("Partick", "PTK", 55.8699, -4.3085),
    ("Exhibition Centre", "EXG", 55.8615, -4.2836), ("Edinburgh Waverley", "EDB", 55.9521, -3.1893),
    ("Haymarket", "HYM", 55.9457, -3.2184), ("Edinburgh Park", "EDP", 55.9274, -3.3075),
    ("Stirling", "STG", 56.1196, -3.9356), ("Perth", "PTH", 56.3920, -3.4392),
    ("Dundee", "DEE", 56.4565, -2.9711), ("Aberdeen", "ABD", 57.1435, -2.0983),
    ("Inverness", "INV", 57.4799, -4.2235), ("Paisley Gilmour Street", "PYG", 55.8473, -4.4244),
    ("Motherwell", "MTH", 55.7917, -3.9940), ("Hamilton Central", "HNC", 55.7731, -4.0390),
    ("Kilmarnock", "KMK", 55.6117, -4.4989), ("Ayr", "AYR", 55.4580, -4.6255),
    ("Falkirk High", "FKK", 55.9918, -3.7920), ("Livingston North", "LSN", 55.9010, -3.5440),
    ("Kirkcaldy", "KDY", 56.1121, -3.1672), ("Carlisle", "CAR", 54.8906, -2.9332),
    ("Newcastle", "NCL", 54.9683, -1.6172),
]


def fetch_stations(log=print):
    try:
        data = get_json(OVERPASS, data="data=" + STATIONS_QUERY.replace("\n", " "), timeout=120,
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
    except FetchError as exc:
        log(f"  OpenStreetMap stations unavailable ({exc}); using the built-in list")
        return [list(s) for s in FALLBACK_STATIONS], False
    out = {}
    for el in data.get("elements") or []:
        tags = el.get("tags") or {}
        crs = (tags.get("ref:crs") or "").strip().upper()
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if len(crs) == 3 and lat and lon and tags.get("name"):
            out[crs] = [tags["name"], crs, round(lat, 5), round(lon, 5)]
    if len(out) < 50:
        log(f"  OpenStreetMap returned only {len(out)} stations; using the built-in list")
        return [list(s) for s in FALLBACK_STATIONS], False
    log(f"  OpenStreetMap: {len(out)} stations")
    return sorted(out.values()), True


def nearest_station(lat, lon, stations):
    best = None
    for name, crs, slat, slon in stations:
        km = km_between(lat, lon, slat, slon)
        if best is None or km < best[0]:
            best = (km, name, crs)
    if not best or best[0] > 2.0:  # beyond about half an hour's walk it isn't the way home
        return None
    return {"name": best[1], "crs": best[2], "km": round(best[0], 2), "walk_min": walk_minutes(best[0])}


def _tokens(name):
    drop = {"glasgow", "edinburgh", "the", "bar", "venue", "club", "live", "music", "and"}
    return {t for t in norm(name).split() if t not in drop} or set(norm(name).split())


def _street(address):
    """"151 West George Street, Glasgow" -> "151 west george street"."""
    first = norm((address or "").split(",")[0])
    return first if re.match(r"\d+\w? \w+", first) else None


def same_venue(a, b):
    """Two listings of one venue: close together and sharing most of the name or the street address.
    Listing sites place the same venue up to a few hundred metres apart."""
    km = km_between(a["lat"], a["lon"], b["lat"], b["lon"])
    if km > 1.0:
        return False
    squash_a, squash_b = norm(a["name"]).replace(" ", ""), norm(b["name"]).replace(" ", "")
    if squash_a and squash_b and (squash_a == squash_b or (km <= 0.35 and (squash_a in squash_b or squash_b in squash_a))):
        return True
    if _street(a.get("address")) and _street(a.get("address")) == _street(b.get("address")):
        return True
    if km > 0.35:
        return False
    ta, tb = _tokens(a["name"]), _tokens(b["name"])
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / min(len(ta), len(tb))
    return overlap >= 0.6 or norm(a["name"]) in norm(b["name"]) or norm(b["name"]) in norm(a["name"])


class Venues:
    """Collects venues as gigs arrive and hands back one id per real place."""

    def __init__(self):
        self.items = {}

    def add(self, v, area_id):
        for vid, known in self.items.items():
            if same_venue(known, v):
                for field in ("address", "postcode", "city"):
                    if not known.get(field) and v.get(field):
                        known[field] = v[field]
                return vid
        vid = slug(v["name"])
        n = 2
        while vid in self.items:
            vid, n = f"{slug(v['name'])}-{n}", n + 1
        self.items[vid] = {
            "name": v["name"], "lat": round(v["lat"], 5), "lon": round(v["lon"], 5),
            "address": v.get("address"), "postcode": v.get("postcode"),
            "city": v.get("city"), "area": area_id,
        }
        return vid

    def by_name(self):
        return {norm(v["name"]): v for v in self.items.values()}
