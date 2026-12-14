#!/usr/bin/env python3
"""Undercard: small gigs near you, on a map.

    python3 undercard.py update --config deploy/config.json     # fetch, size up, build site/
    python3 undercard.py sample --config deploy/config.json     # build site/ from made-up gigs

Keys come from the environment: TICKETMASTER_API_KEY, SKIDDLE_API_KEY (and GITHUB_TOKEN
to read gigs added through the issue form). A source with no key is skipped.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from sg import build, places, sample


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["update", "sample"])
    p.add_argument("--config", default="deploy/config.json")
    p.add_argument("--state", default="state", help="folder for caches kept between runs")
    p.add_argument("--out", default="site")
    p.add_argument("--web", default="web")
    args = p.parse_args(argv)
    config = json.loads(Path(args.config).read_text())
    if args.command == "update":
        build.run(config, args.state, args.out, args.web)
    else:
        now = datetime.now(timezone.utc)
        saved = build.load_json(Path(args.state) / "stations.json", {})
        stations = saved.get("stations") or [list(s) for s in places.FALLBACK_STATIONS]
        data = sample.make(config, now, stations)
        build.publish(data, args.out, args.web)
        print(f"Wrote {len(data['gigs'])} sample gigs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
