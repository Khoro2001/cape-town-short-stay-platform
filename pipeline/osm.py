"""Live map data from the OpenStreetMap Overpass API.

Pulls the places that shape short-stay demand and competition around Cape Town:
hotels, guest houses and other accommodation (the competition), and beaches,
attractions, museums and viewpoints (the demand drivers). Several public Overpass
servers are tried in turn. If all fail, the last good file is kept so the pipeline
never publishes an empty map.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SERVERS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
BBOX = "-34.40,18.30,-33.45,19.00"
QUERY = f"""
[out:json][timeout:180];
(
  nwr["tourism"~"^(hotel|guest_house|hostel|motel|apartment|chalet)$"]({BBOX});
  nwr["tourism"~"^(attraction|museum|viewpoint|zoo|aquarium|theme_park)$"]({BBOX});
  nwr["natural"="beach"]({BBOX});
  nwr["leisure"="beach_resort"]({BBOX});
);
out center tags;
"""
KIND = {
    "hotel": ("accommodation", "Hotel"), "guest_house": ("accommodation", "Guest house"),
    "hostel": ("accommodation", "Hostel"), "motel": ("accommodation", "Motel"),
    "apartment": ("accommodation", "Serviced apartment"), "chalet": ("accommodation", "Chalet"),
    "attraction": ("attraction", "Attraction"), "museum": ("attraction", "Museum"),
    "viewpoint": ("attraction", "Viewpoint"), "zoo": ("attraction", "Zoo"),
    "aquarium": ("attraction", "Aquarium"), "theme_park": ("attraction", "Theme park"),
}


def fetch() -> dict:
    body = urllib.parse.urlencode({"data": QUERY}).encode()
    last = None
    for server in SERVERS:
        for attempt in range(2):
            try:
                req = urllib.request.Request(server, data=body, headers={
                    "User-Agent": "cape-town-short-stay-platform (github.com/Khoro2001)",
                    "Accept": "application/json"})
                raw = urllib.request.urlopen(req, timeout=240).read()
                data = json.loads(raw)
                if len(data.get("elements", [])) < 200:
                    raise ValueError(f"only {len(data.get('elements', []))} elements")
                print(f"{server}: {len(data['elements'])} elements")
                return data
            except Exception as e:  # try the next attempt or server
                last = e
                print(f"{server} attempt {attempt + 1} failed: {str(e)[:120]}")
                time.sleep(10)
    raise RuntimeError(f"all Overpass servers failed: {last}")


def tidy(data: dict) -> list[dict]:
    out, seen = [], set()
    for el in data["elements"]:
        t = el.get("tags", {})
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is None:
            continue
        if t.get("natural") == "beach" or t.get("leisure") == "beach_resort":
            group, label = "beach", "Beach"
        elif t.get("tourism") in KIND:
            group, label = KIND[t["tourism"]]
        else:
            continue
        name = t.get("name") or t.get("name:en")
        if group != "accommodation" and not name:
            continue  # unnamed beaches and viewpoints add noise
        key = (group, name, round(lat, 3), round(lon, 3))
        if key in seen:
            continue
        seen.add(key)
        rooms = t.get("rooms") or t.get("beds")
        out.append({
            "osm": f"{el['type'][0]}{el['id']}", "group": group, "kind": label, "name": name,
            "lat": round(lat, 5), "lon": round(lon, 5),
            "stars": t.get("stars"), "rooms": int(rooms) if str(rooms or "").isdigit() else None,
            "website": t.get("website") or t.get("contact:website"),
        })
    return out


def main(out: Path) -> int:
    try:
        places = tidy(fetch())
    except Exception as e:
        if out.exists():
            print(f"Keeping the last good map data: {e}")
            return 0
        raise
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "source": "OpenStreetMap contributors (ODbL), via the Overpass API",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "places": places}, separators=(",", ":"), ensure_ascii=False))
    counts = {}
    for p in places:
        counts[p["kind"]] = counts.get(p["kind"], 0) + 1
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/data/osm_places.json")))
