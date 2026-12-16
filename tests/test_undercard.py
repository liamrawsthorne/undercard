import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sg import artists, build, places, sample, sources, venue_sites  # noqa: E402
from sg.common import geohash, money, norm, walk_minutes  # noqa: E402

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "deploy" / "config.json").read_text())
AREA = CONFIG["areas"][0]


def tm(**over):
    event = {
        "name": "Hollow Saints", "id": "Z1", "url": "https://www.ticketmaster.co.uk/event/Z1",
        "dates": {"start": {"localDate": "2027-01-22", "localTime": "19:30:00"}, "status": {"code": "onsale"}},
        "priceRanges": [{"type": "standard", "currency": "GBP", "min": 12.5, "max": 15}],
        "classifications": [{"segment": {"name": "Music"}, "genre": {"name": "Rock"}, "subGenre": {"name": "Indie Rock"}}],
        "_embedded": {
            "venues": [{"name": "Basement Bar", "id": "V1", "city": {"name": "Glasgow"}, "address": {"line1": "1 Sauchiehall St"},
                        "postalCode": "G2 3JD", "location": {"latitude": "55.8653", "longitude": "-4.2668"}}],
            "attractions": [{"name": "Hollow Saints", "id": "A1"}, {"name": "Mara Lund", "id": "A2"}],
        },
    }
    event.update(over)
    return event


def sk(**over):
    event = {
        "id": "991", "eventname": "Hollow Saints + Mara Lund", "cancelled": "0", "date": "2027-01-22",
        "startdate": "2027-01-22T19:30:00+00:00", "link": "https://www.skiddle.com/e/991",
        "entryprice": "£12.50", "MinPrice": "12.50", "openingtimes": {"doorsopen": "19:00"},
        "venue": {"id": 5, "name": "The Basement Bar", "town": "Glasgow", "postcode": "G2 3JD",
                  "latitude": 55.86535, "longitude": -4.26685},
        "artists": [{"artistid": "1", "name": "Hollow Saints"}],
        "genres": [{"genreid": "3", "name": "Indie"}],
    }
    event.update(over)
    return event


class Names(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(norm("The Hug & Pint"), "hug and pint")
        self.assertEqual(norm("Sigur Rós"), "sigur ros")
        self.assertEqual(norm("Nice 'N' Sleazy"), norm("Nice N Sleazy"))

    def test_money(self):
        self.assertEqual(money("£10.00"), 10.0)
        self.assertEqual(money("Free entry"), 0.0)
        self.assertIsNone(money("tbc"))
        self.assertEqual(money(7), 7.0)

    def test_performers_from_title(self):
        self.assertEqual(sources.performers_from_title("Hollow Saints + Mara Lund (Album Launch)"), ["Hollow Saints", "Mara Lund"])
        self.assertEqual(sources.performers_from_title("Tidewater w/ Night Bus Choir"), ["Tidewater", "Night Bus Choir"])
        self.assertEqual(sources.performers_from_title("Glass Orchard - The Long Way Home Tour"), ["Glass Orchard"])
        self.assertEqual(sources.performers_from_title("Mumford & Sons"), ["Mumford & Sons"])

    def test_geohash(self):
        self.assertEqual(geohash(57.64911, 10.40744, 11), "u4pruydqqvj")

    def test_walk(self):
        self.assertEqual(walk_minutes(1.0), 15)


class Sources(unittest.TestCase):
    def test_ticketmaster(self):
        g = sources.tm_event(tm(), "glasgow")
        self.assertEqual(g["performers"], ["Hollow Saints", "Mara Lund"])
        self.assertEqual(g["time"], "19:30")
        self.assertEqual(g["price_min"], 12.5)
        self.assertEqual(g["genres"], ["Rock", "Indie Rock"])
        self.assertAlmostEqual(g["venue"]["lat"], 55.8653)

    def test_ticketmaster_skips_junk_and_cancelled(self):
        self.assertIsNone(sources.tm_event(tm(name="Hollow Saints - Car Park"), "glasgow"))
        cancelled = tm()
        cancelled["dates"]["status"]["code"] = "cancelled"
        self.assertIsNone(sources.tm_event(cancelled, "glasgow"))

    def test_skiddle(self):
        g = sources.sk_event(sk(), "glasgow")
        self.assertEqual(g["performers"], ["Hollow Saints"])
        self.assertEqual(g["time"], "19:30")
        self.assertEqual(g["doors"], "19:00")
        self.assertEqual(g["price_min"], 12.5)
        self.assertIsNone(sources.sk_event(sk(cancelled="1"), "glasgow"))

    def test_skiddle_without_artists_reads_the_title(self):
        g = sources.sk_event(sk(artists=[]), "glasgow")
        self.assertEqual(g["performers"], ["Hollow Saints", "Mara Lund"])

    def test_issue_form(self):
        body = ("### Who is playing\n\nHollow Saints\nMara Lund\n\n### Venue\n\nBasement Bar\n\n"
                "### Venue postcode\n\nG2 3JD\n\n### Date\n\n2027-01-22\n\n### Start time\n\n20:00\n\n"
                "### Price\n\nFree\n\n### Ticket or info link\n\n_No response_\n\n### Genre\n\nIndie\n\n### You are\n\nThe venue")
        issue = {"number": 7, "body": body, "html_url": "https://github.com/x/y/issues/7"}
        g = sources.issue_gig(issue, CONFIG["areas"], {}, geocode=lambda pc: (55.8653, -4.2668))
        self.assertEqual(g["performers"], ["Hollow Saints", "Mara Lund"])
        self.assertEqual(g["price_min"], 0.0)
        self.assertEqual(g["url"], "https://github.com/x/y/issues/7")
        self.assertEqual(g["area"], "glasgow")
        far = sources.issue_gig(issue, CONFIG["areas"], {}, geocode=lambda pc: (51.5, -0.12))
        self.assertIsNone(far)


class Merging(unittest.TestCase):
    def test_same_gig_from_two_sources_merges(self):
        raw = [sources.tm_event(tm(), "glasgow"), sources.sk_event(sk(), "glasgow")]
        venues = places.Venues()
        gigs = build.merge(raw, venues, "2027-01-01")
        self.assertEqual(len(gigs), 1)
        self.assertEqual(len(venues.items), 1)
        self.assertEqual({l["source"] for l in gigs[0]["links"]}, {"ticketmaster", "skiddle"})
        self.assertEqual(gigs[0]["acts"], ["Hollow Saints", "Mara Lund"])

    def test_past_gigs_dropped(self):
        gigs = build.merge([sources.tm_event(tm(), "glasgow")], places.Venues(), "2027-02-01")
        self.assertEqual(gigs, [])

    def test_different_venues_stay_apart(self):
        a = {"name": "Basement Bar", "lat": 55.8653, "lon": -4.2668}
        b = {"name": "Basement Bar", "lat": 55.9487, "lon": -3.1872}
        c = {"name": "Kiln Rooms", "lat": 55.8654, "lon": -4.2669}
        self.assertFalse(places.same_venue(a, b))
        self.assertFalse(places.same_venue(a, c))


class Sizes(unittest.TestCase):
    S = CONFIG["sizes"]

    def test_junk_duplicates_are_not_rivals(self):
        def fake(path, params):
            if path == "/search/artist":
                return {"data": [{"id": 9, "name": "Wet Leg", "nb_fan": 1}, {"id": 8, "name": "Wet Leg", "nb_fan": 240000}]}
            return {"data": []}
        original = artists._deezer
        artists._deezer = fake
        try:
            e = artists.lookup("Wet Leg")
        finally:
            artists._deezer = original
        self.assertEqual((e["deezer_id"], e["fans"], e["ambiguous"]), (8, 240000, False))

    def test_sizes(self):
        self.assertEqual(artists.size_of([2140, 300], 8, self.S), "small")
        self.assertEqual(artists.size_of([45000], 15, self.S), "rising")
        self.assertEqual(artists.size_of([150000, 200], 25, self.S), "big")
        self.assertEqual(artists.size_of([None], 8, self.S), "unknown")
        self.assertEqual(artists.size_of([500], 75, self.S), "big")

    def test_lookup_takes_the_popular_match_and_flags_rivals(self):
        calls = []

        def fake(path, params):
            calls.append(path)
            if path == "/search/artist":
                return {"data": [{"id": 2, "name": "Ghost", "nb_fan": 310},
                                 {"id": 1, "name": "Ghost", "nb_fan": 900000},
                                 {"id": 4, "name": "Ghost", "nb_fan": 1},
                                 {"id": 3, "name": "Ghost Town", "nb_fan": 50}]}
            return {"data": [{"name": "Somebody"}]}
        original = artists._deezer
        artists._deezer = fake
        try:
            e = artists.lookup("Ghost")
        finally:
            artists._deezer = original
        self.assertEqual(e["deezer_id"], 1)
        self.assertTrue(e["ambiguous"])
        self.assertEqual(e["related"], ["Somebody"])


class Stations(unittest.TestCase):
    def test_nearest(self):
        s = places.nearest_station(55.8653, -4.2668, places.FALLBACK_STATIONS)
        self.assertEqual(s["crs"], "CHC")
        self.assertIsNone(places.nearest_station(60.0, -1.0, places.FALLBACK_STATIONS))


class Site(unittest.TestCase):
    def test_sample_site_builds(self):
        now = datetime(2027, 1, 18, 12, tzinfo=timezone.utc)
        data = sample.make(CONFIG, now, [list(s) for s in places.FALLBACK_STATIONS])
        self.assertTrue(data["sample"])
        self.assertGreater(len(data["gigs"]), 30)
        ids = [g["id"] for g in data["gigs"]]
        self.assertEqual(len(ids), len(set(ids)))
        for g in data["gigs"]:
            self.assertIn(g["venue"], data["venues"])
            for a in g["acts"]:
                self.assertIn(a, data["acts"])
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            build.publish(data, Path(tmp) / "site", root / "web")
            written = json.loads((Path(tmp) / "site" / "data" / "gigs.json").read_text())
            self.assertEqual(len(written["gigs"]), len(data["gigs"]))
            self.assertIn("style.css?v=", (Path(tmp) / "site" / "index.html").read_text())


SITE = {"id": "test-venue", "name": "The Test Room", "area": "glasgow", "url": "https://example.com/events"}
VENUE = {"name": "The Test Room", "lat": 55.86, "lon": -4.27}


def page(*events):
    return "<html><script type=\"application/ld+json\">" + json.dumps(list(events)) + "</script></html>"


class VenueSiteTests(unittest.TestCase):
    def test_dates_in_uk_time(self):
        self.assertEqual(venue_sites.when("2027-1-8T22:00+0:00"), ("2027-01-08", "22:00"))
        self.assertEqual(venue_sites.when("2027-06-02T18:30:00.000Z"), ("2027-06-02", "19:30"))  # BST
        self.assertEqual(venue_sites.when("2027-06-02"), ("2027-06-02", None))

    def test_reads_events_and_item_lists(self):
        html = page({"@type": "Event", "name": "Gig A", "startDate": "2027-01-01T20:00"},
                    {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "url": "https://example.com/e/1"}]})
        self.assertEqual([e["name"] for e in venue_sites.events_in(html)], ["Gig A"])
        self.assertEqual(venue_sites.itemlist_urls(html), ["https://example.com/e/1"])

    def test_gig_from_event(self):
        event = {"@type": "MusicEvent", "name": "Spite House at The Test Room, Glasgow on 20 Dec 2026",
                 "startDate": "2026-12-20T19:30:00.000Z", "url": "https://example.com/e/spite",
                 "performer": [{"name": "Spite House"}, {"name": "Prize Horse"}],
                 "offers": {"price": "12.50"}}
        gig = venue_sites.event_gig(event, SITE, VENUE)
        self.assertEqual(gig["performers"], ["Spite House", "Prize Horse"])
        self.assertEqual((gig["date"], gig["time"], gig["price_min"]), ("2026-12-20", "19:30", 12.5))
        self.assertEqual(gig["source"], "venue")
        self.assertEqual(gig["url"], "https://example.com/e/spite")

    def test_leaves_out_nights_that_are_not_gigs(self):
        for name in ("Rockeoke", "SLEAZYOKE", "THE SIMPLY SLEAZY&#8217;S OPEN MIC", "POTTERY - QUIZ OF THE YEAR",
                     "Electronic Music Society Social", "Space Cowboy - A Tribute to Jamiroquai", "SMC Xmas Party"):
            event = {"name": name, "startDate": "2027-01-08T20:00+0:00"}
            self.assertIsNone(venue_sites.event_gig(event, SITE, VENUE), name)

    def test_site_rules(self):
        site = dict(SITE, include=r"\bgig\b", strip=r"^(?:basement|upstairs)?\s*gig\s*[-:]\s*", latest_start="21:30")
        gig = venue_sites.event_gig({"name": "BASEMENT GIG &#8211; AMADEUS + SUPPORT", "startDate": "2026-12-19T19:30:00+00:00"}, site, VENUE)
        self.assertEqual(gig["performers"], ["Amadeus"])
        self.assertIsNone(venue_sites.event_gig({"name": "CLUB - SKID", "startDate": "2026-12-17T19:00:00+00:00"}, site, VENUE))
        self.assertIsNone(venue_sites.event_gig({"name": "LATE GIG - X", "startDate": "2026-12-17T23:00:00+00:00"}, site, VENUE))

    def test_cancelled_events_are_dropped(self):
        event = {"name": "Gig", "startDate": "2027-01-01T20:00", "eventStatus": "https://schema.org/EventCancelled"}
        self.assertIsNone(venue_sites.event_gig(event, SITE, VENUE))


class ListingQualityTests(unittest.TestCase):
    def test_not_a_gig(self):
        for t in ("Vivaldi Four Seasons at Christmas by Candlelight", "Happy Bus Coach: Rush at OVO Hydro",
                  "Dignity - The Deacon Blue Experience", "Open Mic by Michelle Elli", "Festive Drag Bingo"):
            self.assertTrue(sources.not_a_gig(t, named_acts=True), t)
        self.assertTrue(sources.not_a_gig("Fleetwood Max", "The UK's finest Fleetwood Mac tribute band"))
        self.assertTrue(sources.not_a_gig("SMC Xmas Party"))
        for t in ("Spite House + Prize Horse", "UK Subs", "The Menzingers"):
            self.assertFalse(sources.not_a_gig(t, named_acts=True), t)

    def test_titles_lose_venue_and_headline_words(self):
        self.assertEqual(sources.performers_from_title("Amadeus Headline live at Nice N Sleazys"), ["Amadeus"])
        self.assertEqual(sources.performers_from_title("HAINT with special guests!"), ["HAINT"])
        self.assertEqual(sources.performers_from_title("Bruiser / Josh Starritt / more TBC"), ["Bruiser", "Josh Starritt"])

    def test_one_venue_under_different_names(self):
        a = {"name": "Bluedog", "lat": 55.86235, "lon": -4.25748, "address": "151 West George Street"}
        b = {"name": "Blue Dog", "lat": 55.86073, "lon": -4.25079, "address": "151 WEst George Street"}
        c = {"name": "The Blue Dog", "lat": 55.86223, "lon": -4.25724}
        self.assertTrue(places.same_venue(a, b))
        self.assertTrue(places.same_venue(a, c))
        self.assertFalse(places.same_venue(a, {"name": "Bluedog", "lat": 55.95, "lon": -3.19}))

    def test_one_gig_under_different_names(self):
        venue = {"name": "Nice N Sleazy", "lat": 55.86595, "lon": -4.26929}
        base = {"date": "2099-12-19", "time": "19:30", "area": "glasgow", "venue": venue, "price_min": None, "price_max": None}
        raw = [dict(base, source="venue", title="Amadeus", performers=["Amadeus"], url="https://v/1"),
               dict(base, source="skiddle", title="Amadeus Headline live at Nice N Sleazys", performers=[], url="https://s/1")]
        gigs = build.merge(raw, places.Venues(), "2099-01-01")
        self.assertEqual(len(gigs), 1)
        self.assertEqual(gigs[0]["acts"], ["Amadeus"])
        self.assertEqual({l["source"] for l in gigs[0]["links"]}, {"venue", "skiddle"})


class AccountsConfigTests(unittest.TestCase):
    def test_accounts_only_when_configured(self):
        self.assertIsNone(build.accounts_config({"accounts": {"supabase_url": "", "supabase_key": ""}}))
        self.assertIsNone(build.accounts_config({}))
        self.assertEqual(build.accounts_config({"accounts": {"supabase_url": "https://x.supabase.co", "supabase_key": "sb_publishable_x"}}),
                         {"url": "https://x.supabase.co", "key": "sb_publishable_x"})


class CoverageTests(unittest.TestCase):
    def test_overlapping_areas_list_a_gig_once(self):
        a = {"source": "skiddle", "source_id": "123", "title": "X"}
        b = {"source": "skiddle", "source_id": "123", "title": "X"}
        c = {"source": "venue", "source_id": "123", "title": "X"}
        self.assertEqual(len(build.unique_listings([a, b, c])), 2)

    def test_only_scottish_venues(self):
        cov = CONFIG["coverage"]
        gig = lambda pc: {"venue": {"postcode": pc}}
        for pc, keep in [("G4 9AW", True), ("EH1 1JG", True), ("DG1 1BW", True), ("ZE1 0AA", True), ("CA3 8RN", False),
                         ("NE1 4AA", False), ("TD15 1AA", False), ("TD1 1SP", True), ("", True), (None, True)]:
            self.assertEqual(build.in_coverage(gig(pc), cov), keep, pc)

    def test_config_covers_scotland(self):
        config = CONFIG
        ids = {a["id"] for a in config["areas"]}
        self.assertTrue({"glasgow", "edinburgh", "aberdeen", "inverness", "shetland"} <= ids)
        for town, lat, lon in [("Fort William", 56.82, -5.11), ("Kirkwall", 58.98, -2.96), ("Stranraer", 54.90, -5.02),
                               ("Wick", 58.44, -3.09), ("Oban", 56.41, -5.47), ("Peebles", 55.65, -3.19)]:
            self.assertIsNotNone(sources.nearest_area(lat, lon, config["areas"]), town)


if __name__ == "__main__":
    unittest.main()
