"""The whole run: fetch every source, merge into one list of gigs, size up the acts,
find the nearest stations, and write the site's data file."""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import artists as artists_mod
from . import places, sources, venue_sites
from .common import FetchError, norm, slug

try:
    from zoneinfo import ZoneInfo
    LONDON = ZoneInfo("Europe/London")
except Exception:  # no time zone data: UK time is UTC in winter
    LONDON = timezone.utc


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data, pretty=False):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1 if pretty else None,
                      separators=None if pretty else (",", ":"))
    Path(path).write_text(text)


# ---------------------------------------------------------------- fetching

def fetch_all(config, state, now, env=os.environ, log=print):
    """Raw gigs from every source, falling back to the last good copy when one fails."""
    start, end = sources.window(now, config["days_ahead"])
    areas = config["areas"]
    raw, status = [], {}
    jobs = [
        ("ticketmaster", env.get("TICKETMASTER_API_KEY"), sources.ticketmaster),
        ("skiddle", env.get("SKIDDLE_API_KEY"), sources.skiddle),
    ]
    for name, key, fetch in jobs:
        saved_path = Path(state) / f"raw_{name}.json"
        if not key:
            status[name] = {"state": "no key", "gigs": 0}
            continue
        try:
            got = []
            for area in areas:
                got += fetch(key, area, start, end, log=log)
            save_json(saved_path, {"checked": now.isoformat(), "gigs": got})
            status[name] = {"state": "ok", "gigs": len(got), "checked": now.isoformat()}
            raw += got
        except FetchError as exc:
            saved = load_json(saved_path, None)
            if saved and saved.get("checked", "") >= (now - timedelta(days=2)).isoformat():
                raw += saved["gigs"]
                status[name] = {"state": "stale", "gigs": len(saved["gigs"]), "checked": saved["checked"],
                                "error": str(exc)}
                log(f"  {name} failed ({exc}); using the copy from {saved['checked'][:16]}")
            else:
                status[name] = {"state": "failed", "gigs": 0, "error": str(exc)}
                log(f"  {name} failed ({exc}) and there's no recent copy")
    return raw, status


def fetch_added(config, venues, env=os.environ, log=print):
    repo = env.get("GITHUB_REPOSITORY") or config.get("repo")
    try:
        got = sources.added_gigs(repo, env.get("GITHUB_TOKEN"), config["areas"], venues.by_name(),
                                 label=config.get("approved_label", "approved"), log=log)
        return got, {"state": "ok", "gigs": len(got)}
    except FetchError as exc:
        log(f"  Couldn't read added gigs ({exc})")
        return [], {"state": "failed", "gigs": 0, "error": str(exc)}


# ---------------------------------------------------------------- merging

def in_coverage(gig, coverage):
    """Search circles near the border reach into England. Keep a venue only if its postcode is
    in the covered postcode areas; venues without a postcode are kept."""
    areas = set((coverage or {}).get("postcode_areas") or [])
    pc = re.sub(r"\s+", "", str((gig.get("venue") or {}).get("postcode") or "")).upper()
    if not areas or not re.match(r"^[A-Z]{1,2}\d", pc):
        return True
    district = re.match(r"^([A-Z]{1,2}\d[A-Z\d]?)(?=\d[A-Z]{2}$)", pc)
    if district and district.group(1) in set(coverage.get("not_postcode_districts") or []):
        return False
    return re.match(r"^[A-Z]{1,2}", pc).group(0) in areas


def unique_listings(raw):
    """Overlapping search circles return the same listing more than once."""
    seen, unique = set(), []
    for g in raw:
        key = (g["source"], g.get("source_id"))
        if g.get("source_id") and key in seen:
            continue
        seen.add(key)
        unique.append(g)
    return unique


def _same_gig(m, acts, title):
    """"Amadeus" and "Amadeus Headline live at Nice N Sleazys" on one night at one venue."""
    if {norm(a) for a in m["acts"]} & {norm(a) for a in acts}:
        return True
    first_a, first_b = norm(m["acts"][0]), norm(acts[0])
    title_a, title_b = norm(m["title"]) + " ", norm(title) + " "
    return (len(first_b) >= 4 and title_a.startswith(first_b + " ")) or (len(first_a) >= 4 and title_b.startswith(first_a + " "))


def merge(raw, venues, today):
    """One gig per act, venue and day, however many places list it."""
    merged = {}
    for g in raw:
        if not g.get("date") or g["date"] < today:
            continue
        vid = venues.add(g["venue"], g["area"])
        acts = [a for a in g.get("performers") or [] if norm(a)] or [g["title"]]
        key = (vid, g["date"], norm(acts[0]))
        if key not in merged:  # the same gig under a different name, on the same night at the same venue
            key = next((k for k, m in merged.items() if k[:2] == key[:2] and _same_gig(m, acts, g["title"])), key)
        link = {"source": g["source"], "url": g.get("url")}
        if key not in merged:
            merged[key] = {
                "id": f"{vid}-{g['date']}-{slug(acts[0])[:24]}",
                "title": g["title"], "date": g["date"], "time": g.get("time"), "doors": g.get("doors"),
                "venue": vid, "acts": list(acts), "price_min": g.get("price_min"),
                "price_max": g.get("price_max"), "genres": list(g.get("genres") or []),
                "links": [link], "status": g.get("status"),
            }
            continue
        m = merged[key]
        if g["source"] not in {l["source"] for l in m["links"]}:
            m["links"].append(link)
        # The venue's own line-up wins; otherwise the fuller one.
        if g["source"] == "venue" or (m["links"][0]["source"] != "venue" and len(acts) > len(m["acts"])):
            m["acts"], m["title"] = list(acts), g["title"]
        for field in ("time", "doors", "status"):
            if not m.get(field) and g.get(field):
                m[field] = g[field]
        if g.get("price_min") is not None:
            m["price_min"] = g["price_min"] if m["price_min"] is None else min(m["price_min"], g["price_min"])
        if g.get("price_max") is not None:
            m["price_max"] = max(m["price_max"] or 0, g["price_max"])
        for genre in g.get("genres") or []:
            if genre not in m["genres"]:
                m["genres"].append(genre)
    gigs = sorted(merged.values(), key=lambda x: (x["date"], x["time"] or "99", x["title"]))
    seen = set()
    for gig in gigs:  # ids must be unique even if two gigs collide on the short form
        base, n = gig["id"], 2
        while gig["id"] in seen:
            gig["id"], n = f"{base}-{n}", n + 1
        seen.add(gig["id"])
    return gigs


# ---------------------------------------------------------------- the run

def run(config, state, out, web, env=os.environ, now=None, log=print):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(LONDON).date().isoformat()
    state, out = Path(state), Path(out)
    log("Fetching gigs")
    raw, status = fetch_all(config, state, now, env=env, log=log)
    if config.get("venue_sites"):
        site_state = load_json(state / "venue_sites.json", {})
        got, problems = venue_sites.fetch_all(config, site_state, today, log=log)
        save_json(state / "venue_sites.json", site_state)
        last_day = (now.astimezone(LONDON).date() + timedelta(days=config["days_ahead"])).isoformat()
        got = [g for g in got if g["date"] <= last_day]
        raw = got + raw  # first, so the venue's own name for itself wins
        status["venue"] = {"state": "ok" if got or not problems else "failed", "gigs": len(got),
                           "sites": len([s for s in config["venue_sites"] if s.get("enabled", True)]),
                           "problems": problems}
    raw = [g for g in unique_listings(raw) if in_coverage(g, config.get("coverage"))]
    raw = [g for g in raw if not sources.not_a_gig(g.get("title"), named_acts=bool(g.get("performers")) and
                                                   norm(g["performers"][0]) != norm(g.get("title")))]
    venues = places.Venues()
    for g in raw:
        venues.add(g["venue"], g["area"])
    added, status["added"] = fetch_added(config, venues, env=env, log=log)
    last_day = (now.astimezone(LONDON).date() + timedelta(days=config["days_ahead"])).isoformat()
    gigs = merge([g for g in raw + added if g.get("date", "") <= last_day], venues, today)
    log(f"  {len(gigs)} gigs after merging")
    if not gigs:
        # Nothing real came in (no keys and every venue site failed): show the sample
        # gigs, with their banner, rather than an empty page.
        from . import sample
        log("  No real gigs found; publishing the sample gigs instead")
        stations = load_json(state / "stations.json", {}).get("stations") or [list(s) for s in places.FALLBACK_STATIONS]
        data = sample.make(config, now, stations)
        publish(data, out, web)
        return data

    log("Sizing up the acts")
    cache = load_json(state / "artists.json", {})
    names = [a for g in gigs for a in g["acts"]]
    artists_mod.enrich(names, cache, now=now, budget=config.get("deezer_budget", 700), log=log)
    save_json(state / "artists.json", cache)

    log("Finding stations")
    stations_file = load_json(state / "stations.json", {})
    if stations_file.get("from_osm") and stations_file.get("checked", "") >= (now - timedelta(days=7)).isoformat():
        stations = stations_file["stations"]
    else:
        stations, from_osm = places.fetch_stations(log=log)
        save_json(state / "stations.json", {"checked": now.isoformat(), "from_osm": from_osm, "stations": stations})

    data = assemble(config, gigs, venues.items, cache, stations, status, now)
    publish(data, out, web)
    log(f"Wrote {len(data['gigs'])} gigs at {len(data['venues'])} venues")
    return data


def assemble(config, gigs, venue_items, cache, stations, status, now, sample=False):
    used_venues, acts_out = {}, {}
    for gig in gigs:
        fans = []
        for name in gig["acts"]:
            info = cache.get(norm(name)) or {"name": name}
            acts_out[norm(name)] = {
                "name": info.get("name") or name,
                "fans": info.get("fans"),
                "deezer": info.get("deezer_id"),
                "related": (info.get("related") or [])[:15],
                "unsure": bool(info.get("ambiguous")),
            }
            # A famous name on a cheap ticket is probably a smaller act with the same name.
            cheap = gig.get("price_min") is not None and gig["price_min"] < 20
            fans.append(None if info.get("ambiguous") and cheap else info.get("fans"))
        gig["acts"] = [norm(a) for a in gig["acts"]]
        gig["size"] = artists_mod.size_of(fans, gig.get("price_min"), config["sizes"])
        if any(b in norm(venue_items[gig["venue"]]["name"]) for b in config.get("big_venues", [])):
            gig["size"] = "big"  # arenas, theatres and big halls are never small gigs
        used_venues[gig["venue"]] = venue_items[gig["venue"]]
    for vid, v in used_venues.items():
        v["station"] = places.nearest_station(v["lat"], v["lon"], stations)
    counts = {}
    for gig in gigs:
        n = len({l["source"] for l in gig["links"]})
        counts[n] = counts.get(n, 0) + 1
    return {
        "name": config["name"],
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sample": sample,
        "repo": config.get("repo"),
        "days_ahead": config["days_ahead"],
        "accounts": accounts_config(config),
        "areas": [{k: a[k] for k in ("id", "name", "lat", "lon")} for a in config["areas"]],
        "coverage": {k: v for k, v in (config.get("coverage") or {"name": "Glasgow and Edinburgh", "bounds": None}).items()
                     if k in ("name", "bounds")},
        "sizes": config["sizes"],
        "sources": status,
        "listed_in": {str(k): v for k, v in sorted(counts.items())},
        "venues": used_venues,
        "acts": acts_out,
        "gigs": gigs,
        "stations": sorted([s[0], s[1], round(s[2], 4), round(s[3], 4)] for s in stations),
    }


def accounts_config(config):
    """The Supabase project's URL and publishable key. Both are public by design: what each
    signed-in person can read or change is limited by the row-level security in supabase/schema.sql."""
    acc = config.get("accounts") or {}
    if acc.get("supabase_url") and acc.get("supabase_key"):
        return {"url": acc["supabase_url"], "key": acc["supabase_key"]}
    return None


def publish(data, out, web):
    out, web = Path(out), Path(web)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(web, out)
    save_json(out / "data" / "gigs.json", data)
    stamp_assets(out)


def stamp_assets(site):
    """Add ?v=<commit> to CSS and JS links so phones fetch the new files after an update."""
    try:
        version = subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], capture_output=True,
                                 text=True, check=True).stdout.strip()
    except Exception:
        version = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    for page in Path(site).glob("*.html"):
        html = page.read_text()
        html = re.sub(r'((?:href|src)="(?!https?:)[^"?]+\.(?:css|js))"', rf'\1?v={version}"', html)
        page.write_text(html)
