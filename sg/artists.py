"""How big is each act? Deezer's free API gives a fan count and similar artists for
almost anyone who has released music, with no key. Answers are cached for a fortnight."""

import time
from datetime import datetime, timedelta, timezone

from .common import FetchError, get_json, norm

DEEZER = "https://api.deezer.com"
PAUSE = 0.13  # Deezer allows 50 requests every 5 seconds


def _deezer(path, params, tries=3):
    for attempt in range(tries):
        data = get_json(DEEZER + path, params)
        err = data.get("error") if isinstance(data, dict) else None
        if not err:
            time.sleep(PAUSE)
            return data
        if err.get("code") == 4 and attempt < tries - 1:  # quota: wait and retry
            time.sleep(5)
            continue
        raise FetchError(f"Deezer error {err.get('code')}")
    raise FetchError("Deezer gave up")


def lookup(name, now=None):
    """One act: exact-name matches on Deezer, the most likely one, and its similar artists."""
    key = norm(name)
    entry = {"name": name, "key": key, "deezer_id": None, "fans": None, "link": None,
             "related": [], "ambiguous": False}
    if len(key) < 2:
        return entry
    found = _deezer("/search/artist", {"q": name, "limit": 15}).get("data") or []
    exact = [a for a in found if norm(a.get("name")) == key]
    if not exact:
        return entry
    # Deezer has near-empty duplicate pages for many acts, so take the most popular match.
    # Only call it unsure when another act of the same name has a real following.
    exact.sort(key=lambda a: a.get("nb_fan") or 0, reverse=True)
    pick = exact[0]
    rivals = [a for a in exact[1:] if a.get("id") != pick.get("id") and (a.get("nb_fan") or 0) >= 200]
    entry.update(
        name=pick.get("name") or name,
        deezer_id=pick.get("id"),
        fans=pick.get("nb_fan"),
        link=pick.get("link"),
        ambiguous=bool(rivals),
    )
    related = _deezer(f"/artist/{pick['id']}/related", {"limit": 20}).get("data") or []
    entry["related"] = [a.get("name") for a in related if a.get("name")][:20]
    return entry


def enrich(names, cache, now=None, budget=700, stale_days=14, log=print):
    """Fill the cache for every act on the list, oldest answers first, within a call budget."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=stale_days)).isoformat()
    todo, seen = [], set()
    for name in names:
        key = norm(name)
        if not key or key in seen:
            continue
        seen.add(key)
        hit = cache.get(key)
        if not hit or hit.get("checked", "") < cutoff:
            todo.append((hit.get("checked", "") if hit else "", name))
    todo.sort()
    looked, failed = 0, 0
    for _, name in todo:
        if looked * 2 >= budget:
            break
        try:
            entry = lookup(name)
        except FetchError:
            failed += 1
            if failed >= 5:
                log("  Deezer is failing; stopping lookups for this run")
                break
            continue
        entry["checked"] = now.isoformat()
        cache[norm(name)] = entry
        looked += 1
    log(f"  Deezer: {looked} acts looked up, {len(todo) - looked} left for later, {len(seen)} in total")
    return cache


def size_of(fans_list, price_min, sizes):
    """Small, rising, big or unknown, from the biggest act on the bill and the cheapest ticket."""
    if price_min is not None and price_min >= sizes["big_min_price"]:
        return "big"
    known = [f for f in fans_list if f is not None]
    if not known:
        return "unknown"
    top = max(known)
    if top >= sizes["rising_max_fans"]:
        return "big"
    if top >= sizes["small_max_fans"]:
        return "rising"
    return "small"
