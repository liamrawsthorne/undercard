"""Where gigs come from: Ticketmaster, Skiddle, and gigs that venues and artists add
through the GitHub issue form. Each source returns gigs in one shared shape."""

import re
import time
from datetime import timedelta

from .common import FetchError, geohash, get_json, money, norm

JUNK_TITLE = re.compile(
    r"\b(parking|car park|hospitality|vip (?:package|upgrade|experience)|upgrade|meet (?:and|&) greet|"
    r"gift card|voucher|cloakroom|coach travel|merch bundle)\b",
    re.I,
)

# Nights that aren't gigs by original acts: karaoke, quizzes, club nights, tribute acts and the like.
NOT_A_GIG = re.compile(
    r"karaoke|\w+oke\b|\bquiz|open mic|open decks|\bsocial\b|bingo|comedy|workshop|\bmarket\b|"
    r"tribute|impersonat|by candlelight|the music of|the songs of|\ba night of\b|\bplays? the\b|"
    r"block party|christmas day|\bnye\b|hogmanay|ceilidh|spin class|pottery|messy mondays|club night|\bdj\b|"
    r"\bdrag\b|life drawing|film screening|brunch|scratchcard|burlesque|cabaret|rodeo|line danc|"
    r"\bcoach\b|bus trip|soir[eé]e|\bsessions\b|\bexperience\b|(?:afternoon|evening) of\b|magic of\b|"
    r"\b[1-9]0'?s\b|\b(?:uk|gb)\b\s*(?:@|-|\||$)|\bnight featuring\b|\bbon jovi night\b",
    re.I,
)
# Titles that name an occasion rather than the acts. Kept only when the listing names the acts.
VAGUE = re.compile(r"\bparty\b|fundraiser|showcase|presents\b", re.I)
# Placeholder "acts".
NOT_AN_ACT = re.compile(r"^(?:\+\s*)?(?:support|supports|support acts?|special guests?|guests?|tba|tbc|"
                        r"more tba|more tbc|and more|\+ more|more)$", re.I)


def not_a_gig(title, description="", named_acts=False):
    """True for listings Undercard leaves out. The description only counts for tribute acts."""
    if NOT_A_GIG.search(title or ""):
        return True
    if not named_acts and VAGUE.search(title or ""):
        return True
    return bool(re.search(r"tribute (?:act|band|show|to)|impersonat", description or "", re.I))


def real_acts(names):
    return [n for n in names if n and not NOT_AN_ACT.match(n.strip())]


# How the name of a gig usually lists more than one act.
SPLITTERS = re.compile(
    r"\s+(?:\+|/|w/|with special guests?|with guests?|special guests?|supported by|support from|"
    r"plus guests|plus|ft\.?|feat\.?|featuring|x)\s+",
    re.I,
)
NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*(?:sold out|tour|live|album|launch|show|matinee|early|late|18\+|14\+|all ages|"
    r"rescheduled|new date|moved)[^\)\]]*[\)\]]\s*",
    re.I,
)
TOUR = re.compile(r"\s+(?:-|–|—|:|\|)\s+.*$")


def performers_from_title(title):
    """"Hollow Saints + Mara Lund (Album Launch)" -> ["Hollow Saints", "Mara Lund"]."""
    if not title:
        return []
    text = NOISE.sub(" ", title)
    text = re.sub(r"\s+(?:@|live at|live @|at the|headlin\w*)\s.*$|\s+headlin\w*\s*$", "", text, flags=re.I)
    text = re.sub(r"\s+(?:with\s+)?(?:special\s+)?guests?!?\s*$", "", text, flags=re.I)
    text = re.sub(r"\b(?:sold out|live in (?:glasgow|edinburgh)|live)\s*$", "", text, flags=re.I)
    text = TOUR.sub("", text).strip(" -:|")
    parts = [p.strip(" ,-:") for p in SPLITTERS.split(text)]
    out = []
    for part in parts:
        for piece in re.split(r",\s+(?=[A-Z0-9])", part):
            piece = piece.strip()
            if piece and len(piece) <= 60 and not NOT_AN_ACT.match(piece) and norm(piece) not in {norm(p) for p in out}:
                out.append(piece)
    return out[:6]


def _stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- Ticketmaster

TM_URL = "https://app.ticketmaster.com/discovery/v2/events.json"


def ticketmaster(key, area, start, end, log=print):
    """Music events within the area's radius. The API stops paging at the 1,000th event."""
    gigs, page, pages = [], 0, 1
    while page < pages and page * 200 < 1000:
        data = get_json(TM_URL, {
            "apikey": key,
            "geoPoint": geohash(area["lat"], area["lon"], 7),
            "radius": area["radius_miles"],
            "unit": "miles",
            "classificationName": "music",
            "countryCode": "GB",
            "startDateTime": _stamp(start),
            "endDateTime": _stamp(end),
            "size": 200,
            "page": page,
            "sort": "date,asc",
        })
        pages = int((data.get("page") or {}).get("totalPages") or 0)
        for event in (data.get("_embedded") or {}).get("events") or []:
            gig = tm_event(event, area["id"])
            if gig:
                gigs.append(gig)
        page += 1
        time.sleep(0.25)  # 5 requests a second at most
    log(f"  Ticketmaster, {area['name']}: {len(gigs)} gigs")
    return gigs


def tm_event(event, area_id):
    title = event.get("name") or ""
    if JUNK_TITLE.search(title) or not_a_gig(title, named_acts=True):
        return None
    dates = event.get("dates") or {}
    start = dates.get("start") or {}
    if start.get("dateTBD") or start.get("dateTBA") or not start.get("localDate"):
        return None
    status = ((dates.get("status") or {}).get("code") or "").lower()
    if status in ("cancelled", "canceled"):
        return None
    venues = (event.get("_embedded") or {}).get("venues") or []
    if not venues:
        return None
    v = venues[0]
    loc = v.get("location") or {}
    try:
        lat, lon = float(loc["latitude"]), float(loc["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    prices = [p for p in event.get("priceRanges") or [] if p.get("min") is not None]
    attractions = (event.get("_embedded") or {}).get("attractions") or []
    performers = [a.get("name") for a in attractions if a.get("name")] or performers_from_title(title)
    genres = []
    for c in event.get("classifications") or []:
        for part in ("genre", "subGenre"):
            name = (c.get(part) or {}).get("name")
            if name and name.lower() not in ("undefined", "other") and name not in genres:
                genres.append(name)
    return {
        "source": "ticketmaster",
        "source_id": event.get("id"),
        "title": title,
        "date": start.get("localDate"),
        "time": (start.get("localTime") or "")[:5] or None,
        "doors": None,
        "url": event.get("url"),
        "price_min": min((money(p.get("min")) for p in prices), default=None),
        "price_max": max((money(p.get("max")) for p in prices if p.get("max") is not None), default=None),
        "performers": performers,
        "genres": genres,
        "status": status or None,
        "area": area_id,
        "venue": {
            "name": v.get("name"),
            "lat": lat,
            "lon": lon,
            "address": (v.get("address") or {}).get("line1"),
            "postcode": v.get("postalCode"),
            "city": (v.get("city") or {}).get("name"),
        },
    }


# ---------------------------------------------------------------- Skiddle

SK_URL = "https://www.skiddle.com/api/v1/events/search/"


def skiddle(key, area, start, end, log=print):
    gigs, offset, total = [], 0, None
    while total is None or offset < min(total, 1000):
        data = get_json(SK_URL, {
            "api_key": key,
            "latitude": area["lat"],
            "longitude": area["lon"],
            "radius": area["radius_miles"],
            "eventcode": "LIVE",
            "minDate": start.strftime("%Y-%m-%d"),
            "maxDate": end.strftime("%Y-%m-%d"),
            "order": "date",
            "description": 1,
            "limit": 100,
            "offset": offset,
        })
        if str(data.get("error", "0")) not in ("0", "False", "false", ""):
            raise FetchError(f"Skiddle error {data.get('error')}: {data.get('errormessage', '')}"[:120])
        results = data.get("results") or []
        total = int(data.get("totalcount") or len(results))
        for event in results:
            gig = sk_event(event, area["id"])
            if gig:
                gigs.append(gig)
        if not results:
            break
        offset += len(results)
        time.sleep(0.3)
    log(f"  Skiddle, {area['name']}: {len(gigs)} gigs")
    return gigs


def sk_event(event, area_id):
    title = event.get("eventname") or event.get("name") or ""
    if JUNK_TITLE.search(title) or str(event.get("cancelled", "0")) in ("1", "true", "True"):
        return None
    v = event.get("venue") or {}
    try:
        lat, lon = float(v.get("latitude")), float(v.get("longitude"))
    except (TypeError, ValueError):
        return None
    when = event.get("startdate") or event.get("date") or ""
    date = when[:10]
    if not re.match(r"\d{4}-\d{2}-\d{2}$", date):
        return None
    time_ = when[11:16] if len(when) >= 16 and when[11:16] != "00:00" else None
    opening = event.get("openingtimes") or {}
    artists = real_acts([a.get("name") for a in event.get("artists") or [] if isinstance(a, dict) and a.get("name")])
    if not_a_gig(title, event.get("description") or "", named_acts=bool(artists)):
        return None
    genres = [g.get("name") for g in event.get("genres") or [] if isinstance(g, dict) and g.get("name")]
    low = money(event.get("MinPrice"))
    if low is None:
        low = money(event.get("entryprice"))
    return {
        "source": "skiddle",
        "source_id": str(event.get("id")),
        "title": title,
        "date": date,
        "time": time_ or (opening.get("doorsopen") or None),
        "doors": opening.get("doorsopen") or None,
        "url": event.get("link"),
        "price_min": low,
        "price_max": money(event.get("MaxPrice")),
        "performers": artists or performers_from_title(title),
        "genres": genres,
        "status": None,
        "area": area_id,
        "venue": {
            "name": v.get("name"),
            "lat": lat,
            "lon": lon,
            "address": v.get("address"),
            "postcode": v.get("postcode"),
            "city": v.get("town"),
        },
    }


# ---------------------------------------------------------------- Added by venues and artists

FIELD = re.compile(r"^###\s+(.+?)\s*$")


def issue_fields(body):
    """Read the answers out of a GitHub issue form: "### Venue\\n\\nThe Hug and Pint"."""
    fields, current, lines = {}, None, []
    for line in (body or "").splitlines():
        m = FIELD.match(line)
        if m:
            if current:
                fields[current] = "\n".join(lines).strip()
            current, lines = norm(m.group(1)), []
        else:
            lines.append(line)
    if current:
        fields[current] = "\n".join(lines).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


def _field(fields, *names):
    for name in names:
        for key, value in fields.items():
            if key.startswith(norm(name)) and value:
                return value
    return ""


def added_gigs(repo, token, areas, known_venues, label="approved", log=print):
    """Open issues made with the "Add a gig" form and labelled as approved."""
    if not repo:
        return []
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    issues = get_json(f"https://api.github.com/repos/{repo}/issues",
                      {"labels": label, "state": "open", "per_page": 100}, headers=headers)
    gigs = []
    for issue in issues:
        if issue.get("pull_request"):
            continue
        gig = issue_gig(issue, areas, known_venues)
        if gig:
            gigs.append(gig)
    log(f"  Added through the form: {len(gigs)} gigs")
    return gigs


def issue_gig(issue, areas, known_venues, geocode=None):
    f = issue_fields(issue.get("body"))
    acts = _field(f, "who is playing", "artist", "acts")
    venue_name = _field(f, "venue")
    date = _field(f, "date")
    if not (acts and venue_name and re.match(r"\d{4}-\d{2}-\d{2}$", date.strip())):
        return None
    postcode = _field(f, "venue postcode", "postcode")
    venue = known_venues.get(norm(venue_name))
    if venue:
        lat, lon = venue["lat"], venue["lon"]
    else:
        point = (geocode or postcode_point)(postcode) if postcode else None
        if not point:
            return None
        lat, lon = point
    area = nearest_area(lat, lon, areas)
    if not area:
        return None
    performers = [p.strip() for p in re.split(r"\n|,|\s\+\s", acts) if p.strip()][:6]
    start_time = _field(f, "start time", "time").strip()
    return {
        "source": "added",
        "source_id": str(issue.get("number")),
        "title": " + ".join(performers),
        "date": date.strip(),
        "time": start_time[:5] if re.match(r"\d{1,2}:\d{2}", start_time) else None,
        "doors": None,
        "url": _field(f, "ticket", "link").strip() or issue.get("html_url"),
        "price_min": money(_field(f, "price")),
        "price_max": None,
        "performers": performers,
        "genres": [g.strip() for g in _field(f, "genre").split(",") if g.strip()],
        "status": None,
        "area": area["id"],
        "venue": {
            "name": venue_name.strip(),
            "lat": lat,
            "lon": lon,
            "address": None,
            "postcode": postcode or None,
            "city": area["name"],
        },
    }


def postcode_point(postcode):
    try:
        data = get_json("https://api.postcodes.io/postcodes/" + postcode.replace(" ", ""))
        r = data.get("result") or {}
        return (r["latitude"], r["longitude"]) if r.get("latitude") else None
    except (FetchError, KeyError):
        return None


def nearest_area(lat, lon, areas):
    from .common import km_between
    best = None
    for area in areas:
        km = km_between(lat, lon, area["lat"], area["lon"])
        if km <= area["radius_miles"] * 1.609 * 1.5 and (best is None or km < best[0]):
            best = (km, area)
    return best[1] if best else None


def window(now, days):
    return now, now + timedelta(days=days)
