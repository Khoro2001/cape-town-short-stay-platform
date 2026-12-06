"""Bronze layer: keep every Cape Town release Inside Airbnb has published, exactly as published.

Inside Airbnb only keeps the latest release on its public page, so each one is archived here the
day it appears: the raw files, untouched, under snapshots/<release date>/, with a manifest that
records each file's size, SHA-256 and row count. Releases already archived are never downloaded
again, and a release is only archived if every file passes the contract checks.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from discover import PAGE, discover

BASE = "https://data.insideairbnb.com/south-africa/wc/cape-town/{date}/{file}"
FILES = ["data/listings.csv.gz", "data/calendar.csv.gz", "data/reviews.csv.gz", "visualisations/neighbourhoods.geojson"]
CONTRACT = {  # columns each file must have; extra columns are fine, missing ones stop the load
    "listings.csv.gz": {"id", "listing_url", "name", "neighbourhood_cleansed", "latitude", "longitude", "room_type",
                        "accommodates", "bedrooms", "bathrooms_text", "price", "minimum_nights", "availability_30",
                        "availability_365", "number_of_reviews", "reviews_per_month", "review_scores_rating",
                        "host_id", "calculated_host_listings_count", "last_review", "amenities", "property_type"},
    "calendar.csv.gz": {"listing_id", "date", "available"},
    "reviews.csv.gz": {"listing_id", "id", "date", "comments"},
}
MIN_ROWS = {"listings.csv.gz": 5_000, "calendar.csv.gz": 1_000_000, "reviews.csv.gz": 100_000}
UA = {"User-Agent": "cape-town-short-stay-platform (portfolio data project)"}


def fetch(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300).read()


def check(name: str, data: bytes) -> dict:
    info = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if name in CONTRACT:
        with gzip.open(io.BytesIO(data), "rt", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = set(next(reader))
            missing = CONTRACT[name] - header
            if missing:
                raise ValueError(f"{name}: missing columns {sorted(missing)}")
            rows = sum(1 for _ in reader)
        if rows < MIN_ROWS[name]:
            raise ValueError(f"{name}: only {rows} rows, expected at least {MIN_ROWS[name]}")
        info["rows"] = rows
    return info


def main(bronze: Path):
    html = urllib.request.urlopen(urllib.request.Request(PAGE, headers=UA), timeout=60).read().decode("utf-8", "replace")
    releases = discover(html)
    have = {p.name for p in (bronze / "snapshots").glob("*") if (p / "manifest.json").exists()}
    new = [d for d in releases if d not in have]
    print(json.dumps({"published": sorted(releases), "archived": sorted(have), "new": new}))
    for date in new:
        out = bronze / "snapshots" / date
        out.mkdir(parents=True, exist_ok=True)
        manifest = {"release": date, "source": PAGE, "archived_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "files": {}}
        blobs = {}
        for f in FILES:
            name = f.split("/")[-1]
            blobs[name] = fetch(BASE.format(date=date, file=f))
            manifest["files"][name] = check(name, blobs[name])
        for name, data in blobs.items():       # write only once every file has passed
            (out / name).write_bytes(data)
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
        print(json.dumps(manifest["files"]))
    return new


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "bronze"))
