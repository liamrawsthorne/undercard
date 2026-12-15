"""Small helpers shared by every part of the pipeline: names, distances, HTTP."""

import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "Undercard/0.1 (small gig map; https://github.com/liamrawsthorne)"


def norm(text):
    """Fold a name to a comparable form: "The Hug & Pint" -> "hug and pint"."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    text = re.sub(r"^the ", "", text)
    return re.sub(r"\s+", " ", text)


def slug(text):
    return norm(text).replace(" ", "-")[:60] or "x"


def km_between(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def walk_minutes(km):
    """Streets are rarely straight: allow a quarter extra on the crow-flies distance, at 5 km/h."""
    return max(1, round(km * 1.25 / 5.0 * 60))


GEOHASH = "0123456789bcdefghjkmnpqrstuvwxyz"


def geohash(lat, lon, precision=9):
    lat_lo, lat_hi, lon_lo, lon_hi = -90.0, 90.0, -180.0, 180.0
    out, bits, ch, even = [], 0, 0, True
    while len(out) < precision:
        if even:
            mid = (lon_lo + lon_hi) / 2
            if lon > mid:
                ch, lon_lo = ch | (1 << (4 - bits)), mid
            else:
                lon_hi = mid
        else:
            mid = (lat_lo + lat_hi) / 2
            if lat > mid:
                ch, lat_lo = ch | (1 << (4 - bits)), mid
            else:
                lat_hi = mid
        even = not even
        if bits < 4:
            bits += 1
        else:
            out.append(GEOHASH[ch])
            bits, ch = 0, 0
    return "".join(out)


class FetchError(Exception):
    """An HTTP failure, described without the URL so API keys never reach a log."""


def get_json(url, params=None, headers=None, tries=3, timeout=40, data=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = data.encode("utf-8") if isinstance(data, str) else data
    for attempt in range(tries):
        req = urllib.request.Request(url, headers=hdrs, data=body)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8", "replace")
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                if attempt < tries - 1:
                    time.sleep(5 * (attempt + 1))
                    continue
                title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
                raise FetchError(f"not JSON ({len(text)} bytes" + (f", page title {title.group(1).strip()[:60]!r})" if title else ")")) from None
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise FetchError(f"HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            if attempt < tries - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise FetchError(type(exc).__name__) from None
    raise FetchError("gave up")


def money(value):
    """"£10.00" / "10" / 10 / "Free" -> 10.0 or 0.0; anything else -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower()
    if not text:
        return None
    if text.startswith("free"):
        return 0.0
    match = re.search(r"\d+(?:\.\d+)?", text.replace(",", ""))
    return float(match.group()) if match else None
