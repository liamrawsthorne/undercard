# Undercard

Small gigs in Glasgow and Edinburgh on a map, matched to the music you like, with how to get there and home.

Grassroots venues sold 38.7% of the capacity at their ticketed shows in 2025. Gig apps alert you about acts already in your library. Undercard finds the small act you'd like but haven't heard yet, playing near you tonight.

## What it does

- **Every small gig on one map:** from Ticketmaster, Skiddle, and gigs that venues and artists add through an issue form. Gigs listed in more than one place are merged.
- **How small each act is:** fan counts from Deezer's free API. Under 20,000 fans is small, up to 100,000 is rising, and anything bigger (or a £60+ ticket) is a big show.
- **Matching your taste:** add artists you like, and the site highlights acts that Deezer lists as similar. The lookups run in your browser, and your list stays there.
- **A preview before you buy:** a 30-second clip from Deezer, fetched when you press play.
- **A profile for getting there and back:** save your postcode or town, how you get about (on foot, bike, train, bus, car or taxi) and your station. Each gig then shows the best way there and back, with routes that open in Google Maps. The profile stays in the browser; only the postcode or town is sent to postcodes.io, and only a location rounded to about 100 metres is kept.
- **Filters:** tonight, this week or the next 30 days; small, rising or everything; price; within a 20-minute walk.

## How it runs

A GitHub Actions workflow (`.github/workflows/update.yml`) runs every three hours:

1. Fetches gigs from each source with a key, keeping the last good copy if a source fails.
2. Reads open issues labelled `approved` that were made with the "Add a gig" form.
3. Merges duplicates, sizes up each act on Deezer (cached for a fortnight), and finds each venue's nearest station from OpenStreetMap.
4. Writes `site/data/gigs.json`, saves the caches to the `data` branch, and publishes `site/` with GitHub Pages.

With no keys set, it builds the site from made-up sample gigs and says so on the page.

## Setup

1. **Pages:** Settings > Pages > Build and deployment > Source: GitHub Actions.
2. **Keys:** Settings > Secrets and variables > Actions > New repository secret:
   - `TICKETMASTER_API_KEY`: free and instant from [developer.ticketmaster.com](https://developer.ticketmaster.com/) (the "Consumer Key").
   - `SKIDDLE_API_KEY`: free from [skiddle.com/api](https://www.skiddle.com/api/). Skiddle's API is for non-commercial use.
3. **Labels:** Issues > Labels: create `approved` and `gig`.
4. Run the workflow from the Actions tab, or push to `main`.

## Run it locally

```
python3 undercard.py sample                       # made-up gigs, no keys needed
TICKETMASTER_API_KEY=... python3 undercard.py update
cd site && python3 -m http.server                 # then open http://localhost:8000
python3 -m unittest discover -s tests             # tests
```

Python 3.9+ standard library only. The site is plain HTML, CSS and JavaScript with [Leaflet](https://leafletjs.com/) and OpenStreetMap tiles.

## Data and credits

Gig listings from Ticketmaster and Skiddle. Act sizes, similar artists and previews from Deezer. Map data and stations © OpenStreetMap contributors. Postcodes from postcodes.io. Train times link to Realtime Trains.
