"""Reference data: real Cape Town suburb names and locations from OpenStreetMap.

Inside Airbnb places Cape Town listings in municipal wards ("Ward 54"), which mean little to a
property manager or an owner. Suburb and neighbourhood points are pulled from OpenStreetMap
(Overpass API) so every listing can be labelled with the suburb it is in, e.g. Sea Point or
Camps Bay. Data (c) OpenStreetMap contributors, ODbL.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BBOX = (-34.40, 18.30, -33.45, 19.00)  # south, west, north, east: the City of Cape Town
QUERY = f"""[out:json][timeout:90];
node["place"~"^(suburb|neighbourhood|quarter|town|village)$"]["name"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
out body;"""
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def main(out: Path):
    body = urllib.parse.urlencode({"data": QUERY}).encode()
    last = None
    for url in ENDPOINTS:
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": "cape-town-short-stay-platform"})
            data = json.loads(urllib.request.urlopen(req, timeout=120).read())
            break
        except Exception as e:  # try the mirror
            last = e
    else:
        raise SystemExit(f"Overpass unavailable: {last}")
    places = sorted(({"name": e["tags"]["name"], "kind": e["tags"]["place"], "lat": round(e["lat"], 5), "lon": round(e["lon"], 5)}
                     for e in data["elements"]), key=lambda p: p["name"])
    out.write_text(json.dumps({"source": "OpenStreetMap contributors (ODbL), via the Overpass API", "places": places}, indent=1))
    print(len(places), "places")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "seeds/places.json"))
