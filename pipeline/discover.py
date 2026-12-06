"""Find every Cape Town release Inside Airbnb publishes (current and archived).

Inside Airbnb lists each city's snapshots on its "get the data" page. The page is read, every
Cape Town file link is collected, and the result is written as a manifest of release dates and
files. Nothing is hard-coded, so a new quarterly release is picked up the day it appears.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request

PAGE = "https://insideairbnb.com/get-the-data/"
PATTERN = re.compile(r"https://data\.insideairbnb\.com/south-africa/wc/cape-town/(\d{4}-\d{2}-\d{2})/(data|visualisations)/([\w.]+)")


def discover(html: str) -> dict[str, list[str]]:
    releases: dict[str, set[str]] = {}
    for date, folder, name in PATTERN.findall(html):
        releases.setdefault(date, set()).add(f"{folder}/{name}")
    return {d: sorted(f) for d, f in sorted(releases.items())}


def main(out: str):
    req = urllib.request.Request(PAGE, headers={"User-Agent": "cape-town-short-stay-platform (portfolio project)"})
    html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    releases = discover(html)
    if not releases:
        raise SystemExit("no Cape Town releases found on the page")
    json.dump({"source": PAGE, "releases": releases}, open(out, "w"), indent=2)
    print(json.dumps({d: len(f) for d, f in releases.items()}))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "manifest.json")
