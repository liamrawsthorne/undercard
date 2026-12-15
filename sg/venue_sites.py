"""Gigs from venues' own websites.

Many venue sites publish their listings as schema.org event data, for search engines.
Undercard reads that data for the venues listed in the config: only where the site's
robots.txt allows it, one request at a time with a pause, and every gig links back to
the venue's own page for tickets."""

import html as htmlmod
import json
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
from datetime import datetime, timedelta, timezone

from .common import USER_AGENT, FetchError, get_json, money, norm
from .sources import not_a_gig, performers_from_title, real_acts

try:
    from zoneinfo import ZoneInfo
    LONDON = ZoneInfo("Europe/London")
except Exception:
    LONDON = timezone.utc

PAUSE = 1.0  # seconds between requests to the same site

def get_text(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise FetchError(type(exc).__name__) from None


_robots = {}


def allowed(url):
    """Respect robots.txt. A site whose robots.txt can't be read is treated as allowing."""
    m = re.match(r"(https?://[^/]+)", url)
    root = m.group(1) if m else url
    if root not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(get_text(root + "/robots.txt").splitlines())
        except FetchError:
            rp.parse([])
        _robots[root] = rp
    return _robots[root].can_fetch(USER_AGENT, url)


def jsonld_blocks(html):
    out = []
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        stack = data if isinstance(data, list) else [data]
        for item in stack:
            if isinstance(item, dict) and isinstance(item.get("@graph"), list):
                out.extend(i for i in item["@graph"] if isinstance(i, dict))
            elif isinstance(item, dict):
                out.append(item)
    return out


def _types(item):
    t = item.get("@type")
    return t if isinstance(t, list) else [t]


def events_in(html):
    out = []
    for item in jsonld_blocks(html):
        if any(t in ("Event", "MusicEvent") for t in _types(item)):
            out.append(item)
        elif "ItemList" in _types(item):
            for el in item.get("itemListElement") or []:
                inner = el.get("item") if isinstance(el, dict) else None
                if isinstance(inner, dict) and any(t in ("Event", "MusicEvent") for t in _types(inner)):
                    out.append(inner)
    return out


def itemlist_urls(html):
    urls = []
    for item in jsonld_blocks(html):
        if "ItemList" in _types(item):
            for el in item.get("itemListElement") or []:
                url = el.get("url") if isinstance(el, dict) else None
                if url and url not in urls:
                    urls.append(url)
    return urls


def when(text):
    """"2027-1-8T22:00+0:00" or "2027-01-02T19:30:00.000Z" -> ("2027-01-08", "22:00") in UK time."""
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(Z|[+-]\d{1,2}:?\d{2})?)?",
                 str(text or "").strip())
    if not m:
        return None, None
    y, mo, d, hh, mm, tz = m.groups()
    if hh is None:
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}", None
    dt = datetime(int(y), int(mo), int(d), int(hh), int(mm))
    if tz:
        if tz == "Z":
            offset = timedelta(0)
        else:
            sign = -1 if tz[0] == "-" else 1
            hrs, mins = (tz[1:].split(":") + ["0"])[:2] if ":" in tz else (tz[1:-2], tz[-2:])
            offset = sign * timedelta(hours=int(hrs), minutes=int(mins))
        dt = (dt - offset).replace(tzinfo=timezone.utc).astimezone(LONDON)
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")


def _clean(text):
    text = htmlmod.unescape(htmlmod.unescape(str(text or ""))).replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip()


def _tidy_name(name):
    """Shouty listings ("MAKTHAVERSKAN") read better in title case."""
    if name.isupper() and len(name) > 3:
        return " ".join(w if len(w) <= 3 and w.isalpha() and w in ("DJ", "MC", "UK") else w.capitalize() for w in name.split())
    return name


def event_gig(event, site, venue):
    """One schema.org event -> one gig, or None if it isn't a gig we want."""
    title = _clean(event.get("name"))
    if not title:
        return None
    date, time_ = when(event.get("startDate"))
    if not date:
        return None
    status = str(event.get("eventStatus") or "")
    if "Cancelled" in status or "Postponed" in status:
        return None
    if site.get("include") and not re.search(site["include"], title, re.I):
        return None
    if site.get("exclude") and re.search(site["exclude"], title, re.I):
        return None
    if site.get("latest_start") and time_ and time_ > site["latest_start"]:
        return None
    if site.get("strip"):
        title = re.sub(site["strip"], "", title, flags=re.I).strip()
    title = re.sub(r"\s+at\s+" + re.escape(site["name"]) + r".*$", "", title, flags=re.I)
    title = re.sub(r"^[^:]{2,30}:\s+(?=.*\+)", "", title)  # "First Footing: A + B" -> "A + B"
    performers = event.get("performer")
    names = []
    if isinstance(performers, list):
        for p in performers:
            n = p.get("name") if isinstance(p, dict) else p
            if isinstance(n, str) and n.strip() and n.strip() not in ("Organization", "Person"):
                names.append(_clean(n))
    elif isinstance(performers, dict) and performers.get("name"):
        names.append(_clean(performers["name"]))
    names = real_acts(names)
    if not_a_gig(title, _clean(event.get("description")), named_acts=bool(names)):
        return None
    names = [_tidy_name(n) for n in (names or performers_from_title(title))]
    if not names:
        return None
    offers = event.get("offers")
    offers = offers if isinstance(offers, list) else [offers] if isinstance(offers, dict) else []
    prices = [money(o.get("price")) for o in offers if isinstance(o, dict)]
    prices = [p for p in prices if p is not None]
    return {
        "source": "venue",
        "source_id": str(event.get("@id") or event.get("url") or f"{site['id']}-{date}-{norm(title)}"),
        "title": " + ".join(names),
        "date": date,
        "time": time_,
        "doors": None,
        "url": event.get("url") or site["url"],
        "price_min": min(prices) if prices else None,
        "price_max": max(prices) if len(prices) > 1 else None,
        "performers": names,
        "genres": [],
        "status": None,
        "area": site["area"],
        "venue": dict(venue),
    }


def venue_place(site, cache):
    """Where the venue is: from the postcode in the config, looked up once and cached."""
    pc = site["postcode"].replace(" ", "").upper()
    if pc not in cache:
        data = get_json("https://api.postcodes.io/postcodes/" + pc)
        r = data.get("result") or {}
        if not r.get("latitude"):
            raise FetchError(f"postcode {site['postcode']} not found")
        cache[pc] = [r["latitude"], r["longitude"]]
    lat, lon = cache[pc]
    return {"name": site["name"], "lat": lat, "lon": lon, "address": site.get("address"),
            "postcode": site["postcode"], "city": site.get("city")}


def fetch_site(site, state, today, log=print):
    venue = venue_place(site, state.setdefault("postcodes", {}))
    if not allowed(site["url"]):
        raise FetchError("robots.txt asks us not to")
    html = get_text(site["url"])
    events = events_in(html)
    if not events and not itemlist_urls(html):
        title = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        raise FetchError(f"no listings on the page ({len(html)} bytes, title {_clean(title.group(1))[:60] if title else 'none'!r})")
    if site.get("follow_list"):
        pages = state.setdefault("pages", {})
        fresh = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        for url in itemlist_urls(html)[: site.get("max_pages", 40)]:
            hit = pages.get(url)
            if hit and hit["checked"] >= fresh:
                events += hit["events"]
                continue
            if not allowed(url):
                continue
            time.sleep(PAUSE)
            try:
                found = events_in(get_text(url))
            except FetchError:
                continue
            pages[url] = {"checked": datetime.now(timezone.utc).isoformat(), "events": found}
            events += found
    gigs, seen = [], set()
    for event in events:
        gig = event_gig(event, site, venue)
        if gig and gig["date"] >= today and (gig["date"], norm(gig["title"])) not in seen:
            seen.add((gig["date"], norm(gig["title"])))
            gigs.append(gig)
    log(f"  {site['name']}: {len(gigs)} gigs from {len(events)} listings")
    return gigs


def fetch_all(config, state, today, log=print):
    """Every configured venue site; one failing doesn't stop the others."""
    gigs, problems = [], []
    last_good = state.setdefault("last_good", {})
    for site in [s for s in config.get("venue_sites") or [] if s.get("enabled", True)]:
        try:
            got = fetch_site(site, state, today, log=log)
            last_good[site["id"]] = {"checked": datetime.now(timezone.utc).isoformat(), "gigs": got}
            gigs += got
        except FetchError as exc:
            problems.append(f"{site['name']}: {exc}")
            keep = last_good.get(site["id"])
            if keep and keep["checked"] >= (datetime.now(timezone.utc) - timedelta(days=2)).isoformat():
                gigs += [g for g in keep["gigs"] if g["date"] >= today]
                log(f"  {site['name']} failed ({exc}); using the last good copy")
            else:
                log(f"  {site['name']} failed ({exc})")
        time.sleep(PAUSE)
    # Forget cached event pages for gigs that have passed.
    pages = state.get("pages", {})
    for url in list(pages):
        if not any((when(e.get("startDate"))[0] or "") >= today for e in pages[url]["events"]):
            del pages[url]
    return gigs, problems
