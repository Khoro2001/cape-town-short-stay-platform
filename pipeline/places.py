"""Reference data: real Cape Town suburb names and locations from GeoNames.

Inside Airbnb places Cape Town listings in municipal wards ("Ward 54"), which mean little to a
property manager or an owner. GeoNames' South African gazetteer lists populated places and the
named sections within them (Sea Point, Camps Bay, Observatory...), with coordinates, so every
listing can be labelled with the suburb it is nearest to. GeoNames data is CC BY 4.0.
"""
from __future__ import annotations

import csv
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://download.geonames.org/export/dump/ZA.zip"
BBOX = (-34.40, 18.30, -33.45, 19.00)  # south, west, north, east: the City of Cape Town
CODES = {"PPL", "PPLX", "PPLA", "PPLA2", "PPLA3", "PPLC", "PPLL"}


def main(out: Path):
    req = urllib.request.Request(URL, headers={"User-Agent": "cape-town-short-stay-platform"})
    zf = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(req, timeout=180).read()))
    places = []
    with zf.open("ZA.txt") as fh:
        for row in csv.reader(io.TextIOWrapper(fh, "utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
            lat, lon, code = float(row[4]), float(row[5]), row[7]
            if code in CODES and BBOX[0] <= lat <= BBOX[2] and BBOX[1] <= lon <= BBOX[3]:
                places.append({"name": row[1], "kind": code, "lat": round(lat, 5), "lon": round(lon, 5),
                               "population": int(row[14] or 0), "geonameid": int(row[0])})
    places.sort(key=lambda p: p["name"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"source": "GeoNames (CC BY 4.0), https://www.geonames.org", "places": places}, indent=1))
    print(len(places), "places")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "seeds/places.json"))
