# Undercard

Small gigs across Scotland on a map: near you or anywhere, matched to the music you like, with how to get there and home.

Grassroots venues sold 38.7% of the capacity at their ticketed shows in 2025. Gig apps alert you about acts already in your library. Undercard finds the small act you'd like but haven't heard yet, playing near you tonight.

## What it does

- **Every small gig on one map:** from small venues' own websites, Skiddle, and gigs that venues and artists add through an issue form. Gigs listed in more than one place are merged.
- **How small each act is:** fan counts from Deezer's free API. Under 20,000 fans is small, up to 100,000 is rising, and anything bigger (or a £60+ ticket) is a big show.
- **Matching your taste:** add artists you like, and the site highlights acts that Deezer lists as similar. The lookups run in your browser, and your list stays there.
- **A preview before you buy:** a 30-second clip from Deezer, fetched when you press play.
- **A profile for getting there and back:** save your postcode or town, how you get about (on foot, bike, train, bus, car or taxi) and your station. Each gig then shows the best way there and back, with routes that open in Google Maps. The profile stays in the browser; only the postcode or town is sent to postcodes.io, and only a location rounded to about 100 metres is kept.
- **Filters:** tonight, this week, all dates (up to three months ahead) or dates you pick; small, rising or everything; price; only your saved artists and venues.
- **Where:** any town, city or postcode in Scotland, your home or your current location, with a radius from 1 to 60 miles. The map draws the circle and each gig shows how far away it is.
- **Saves and accounts:** save artists and venues from any gig. Sign in by email to keep them on every device.

## How it runs

A GitHub Actions workflow (`.github/workflows/update.yml`) runs every three hours:

1. Reads the event listings that venues publish on their websites (schema.org JSON-LD, the data search engines read), for the venues in `venue_sites` in `deploy/config.json`. It obeys each site's robots.txt, waits a second between requests, leaves out nights that aren't gigs, and links every gig back to the venue's page. It also fetches Skiddle if there's a key, keeping the last good copy if a source fails.
2. Reads open issues labelled `approved` that were made with the "Add a gig" form.
3. Merges duplicates, sizes up each act on Deezer (cached for a fortnight), and finds each venue's nearest station from OpenStreetMap.
4. Writes `site/data/gigs.json`, saves the caches to the `data` branch, and publishes `site/` with GitHub Pages.

If no real gigs come in at all, it builds the site from made-up sample gigs and says so on the page.

To add a venue, add an entry to `venue_sites` with its listings page, postcode and area. Check its robots.txt and terms first, and leave it off (`"enabled": false`) if the site shows a bot check to GitHub's servers. Optional settings: `include` / `exclude` (title patterns), `strip` (a title prefix to remove), `latest_start` (drops late club nights), and `follow_list` (open each event page when the listings page only links to them).

## Setup

1. **Pages:** Settings > Pages > Build and deployment > Source: GitHub Actions.
2. **Keys (optional):** Settings > Secrets and variables > Actions > New repository secret:
   - `SKIDDLE_API_KEY`: free from [skiddle.com/api](https://www.skiddle.com/api/). Skiddle's API is for non-commercial use.
   - The code can also read Ticketmaster (`TICKETMASTER_API_KEY`), but Ticketmaster only gives keys to businesses.
3. **Labels:** Issues > Labels: create `approved` and `gig`.
4. **Accounts (optional):** see below. Without them, saves stay in each browser.
5. Run the workflow from the Actions tab, or push to `main`.

## Accounts

People can save artists and venues without an account; signing in by email keeps their saves, the artists they listen to and their travel profile on all their devices. Accounts use [Supabase](https://supabase.com) (free plan).

1. Create a Supabase project, in the London region.
2. SQL editor: run `supabase/schema.sql`. It creates one table with row-level security, so each person can only read and change their own row, and a function that lets people delete their account.
3. Authentication > URL configuration: set the Site URL and add a redirect URL, both `https://liamrawsthorne.github.io/undercard/`.
4. Authentication > Email templates: add the one-time code to the "Magic link" and "Confirm signup" emails, so people can type it in if the link opens in a different browser:
   `<p>Or type this code on the Undercard page: <strong>{{ .Token }}</strong></p>`
5. Project settings > API keys: copy the project URL and the publishable key into `accounts` in `deploy/config.json`. Both are meant to be public; row-level security does the protecting. Never use the secret (service role) key here.
6. For anyone outside your Supabase team to get sign-in emails, set up custom SMTP (Authentication > SMTP), for example with a sender on your own domain. Supabase's built-in email only reaches your team, a couple of times an hour.

## Run it locally

```
python3 undercard.py update                       # venue websites, no keys needed
SKIDDLE_API_KEY=... python3 undercard.py update    # plus Skiddle
python3 undercard.py sample                       # made-up gigs
cd site && python3 -m http.server                 # then open http://localhost:8000
python3 -m unittest discover -s tests             # tests
```

Python 3.9+ standard library only. The site is plain HTML, CSS and JavaScript with [Leaflet](https://leafletjs.com/) and OpenStreetMap tiles.

## Data and credits

Gig listings from venues' own websites (The Hug and Pint) and Skiddle. Act sizes, similar artists and previews from Deezer. Map data and stations © OpenStreetMap contributors. Postcodes from postcodes.io. Train times link to Realtime Trains.
