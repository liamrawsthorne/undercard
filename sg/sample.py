"""Made-up gigs for trying the site before the API keys are in. Every act and venue here
is invented; the site shows a banner saying so."""

import random
from datetime import timedelta

from .build import LONDON, assemble
from .common import norm

VENUES = [
    # name, area, lat, lon, postcode
    ("Basement Bar", "glasgow", 55.8653, -4.2668, "G2 3JD"),
    ("The Long Room", "glasgow", 55.8592, -4.2449, "G1 1HL"),
    ("Kiln Rooms", "glasgow", 55.8661, -4.2858, "G3 8ND"),
    ("Low Tide", "glasgow", 55.8757, -4.2874, "G12 8AB"),
    ("Saltmarket Social", "glasgow", 55.8553, -4.2445, "G1 5LQ"),
    ("Wren Street Hall", "glasgow", 55.8318, -4.2831, "G41 3AA"),
    ("Cowgate Cellar", "edinburgh", 55.9487, -3.1872, "EH1 1JS"),
    ("The Signal Box", "edinburgh", 55.9641, -3.1768, "EH6 8NU"),
    ("Lantern Hall", "edinburgh", 55.9441, -3.2047, "EH3 9QG"),
    ("Pigeonhole", "edinburgh", 55.9497, -3.1925, "EH1 1RE"),
]

ACTS = [
    # name, fans, genre, similar real artists (for trying the "sounds like" matching)
    ("Hollow Saints", 2140, "Indie", ["Wet Leg", "Wolf Alice", "NewDad", "Hinds"]),
    ("Mara Lund", 640, "Folk", ["Phoebe Bridgers", "Julien Baker", "Big Thief"]),
    ("The Paper Gulls", 310, "Indie pop", ["Belle and Sebastian", "Camera Obscura", "Wet Leg"]),
    ("Tidewater", 8900, "Alternative", ["Fontaines D.C.", "Idles", "Shame"]),
    ("Glass Orchard", 1220, "Dream pop", ["Beach House", "Cocteau Twins", "Slowdive"]),
    ("Night Bus Choir", 45, "Punk", ["Idles", "Amyl and the Sniffers", "The Chats"]),
    ("Kestrel Low", 15400, "Electronic", ["Fred again..", "Jamie xx", "Four Tet"]),
    ("Saltire Static", 980, "Post-punk", ["Fontaines D.C.", "Squid", "Black Country, New Road"]),
    ("Juniper Fall", 3300, "Singer-songwriter", ["Lewis Capaldi", "Dean Lewis", "Tom Walker"]),
    ("Velvet Tram", 52000, "Rock", ["Arctic Monkeys", "The Snuts", "Courteeners"]),
    ("Moth & Lantern", 190, "Folk", ["Big Thief", "Adrianne Lenker", "Gregory Alan Isakov"]),
    ("Concrete Daisies", 2700, "Indie", ["The Snuts", "Wet Leg", "Sports Team"]),
    ("Static Hymns", None, "Experimental", []),
    ("Ellie Drummond", 760, "Soul", ["Celeste", "Olivia Dean", "Arlo Parks"]),
    ("The Mairi Lines", 4300, "Folk rock", ["Skerryvore", "Tide Lines", "Peat and Diesel"]),
    ("Ultraviolet Youth", 140000, "Pop", ["The 1975", "Wolf Alice", "Pale Waves"]),
    ("Northern Wires", 560, "Shoegaze", ["Slowdive", "My Bloody Valentine", "Ride"]),
    ("Brass Neck Club", 1900, "Jazz", ["Ezra Collective", "Nubya Garcia", "Kokoroko"]),
]


def make(config, now, stations):
    rng = random.Random(20261214)
    venue_items, gigs, cache = {}, [], {}
    for name, area, lat, lon, pc in VENUES:
        vid = norm(name).replace(" ", "-")
        venue_items[vid] = {"name": name, "lat": lat, "lon": lon, "address": None, "postcode": pc,
                            "city": "Glasgow" if area == "glasgow" else "Edinburgh", "area": area}
    for name, fans, genre, related in ACTS:
        cache[norm(name)] = {"name": name, "fans": fans, "deezer_id": None, "related": related,
                             "ambiguous": False}
    today = now.astimezone(LONDON).date()
    vids = list(venue_items)
    for day in range(config["days_ahead"]):
        date = today + timedelta(days=day)
        for _ in range(rng.choice([1, 2, 2, 3])):
            head = rng.choice(ACTS)
            support = rng.choice([a for a in ACTS if a[0] != head[0] and (a[1] or 0) < 20000])
            vid = rng.choice(vids)
            price = rng.choice([0, 6, 8, 8, 10, 12, 14, 15, 18, 22])
            if head[1] and head[1] >= 100000:
                price = rng.choice([35, 42, 65])
            hour = rng.choice(["19:00", "19:30", "20:00", "20:30", "21:00"])
            acts = [head[0]] + ([support[0]] if rng.random() < 0.6 else [])
            source = rng.choice(["ticketmaster", "skiddle", "skiddle", "added"])
            links = [{"source": source, "url": None}]
            if rng.random() < 0.3:
                links.append({"source": "ticketmaster" if source != "ticketmaster" else "skiddle", "url": None})
            gigs.append({
                "id": f"{vid}-{date.isoformat()}-{norm(head[0]).replace(' ', '-')}",
                "title": " + ".join(acts), "date": date.isoformat(), "time": hour, "doors": None,
                "venue": vid, "acts": acts, "price_min": float(price), "price_max": None,
                "genres": [head[2]], "links": links, "status": None,
            })
    gigs.sort(key=lambda g: (g["date"], g["time"]))
    seen = set()
    for g in gigs:
        base, n = g["id"], 2
        while g["id"] in seen:
            g["id"], n = f"{base}-{n}", n + 1
        seen.add(g["id"])
    status = {"ticketmaster": {"state": "sample", "gigs": 0}, "skiddle": {"state": "sample", "gigs": 0},
              "added": {"state": "sample", "gigs": 0}}
    return assemble(config, gigs, venue_items, cache, stations, status, now, sample=True)
