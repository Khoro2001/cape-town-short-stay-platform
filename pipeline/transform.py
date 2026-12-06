"""Load the archived releases into DuckDB, build silver and gold, check quality, publish.

Raw releases come from the bronze branch (one folder per release). The warehouse is
kept between runs, so each release and each review is loaded only once.
"""
from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"
SEEDS = ROOT / "seeds"


def load_reference(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("create schema if not exists ref")
    places = json.loads((SEEDS / "places.json").read_text())["places"]
    aliases = json.loads((SEEDS / "place_aliases.json").read_text())
    rows, seen = [], set()
    for p in sorted(places, key=lambda p: -p["population"]):
        if p["name"] in aliases["drop"]:
            continue
        name = aliases["rename"].get(p["name"], p["name"])
        key = (name, round(p["lat"], 2), round(p["lon"], 2))
        if key in seen:
            continue
        seen.add(key)
        rows.append((name, p["lat"], p["lon"], p["population"]))
    con.execute("create or replace table ref.places (name varchar, lat double, lon double, population int)")
    con.executemany("insert into ref.places values (?, ?, ?, ?)", rows)

    # Live map data from OpenStreetMap (refreshed daily). An empty table keeps the build
    # working before the first fetch.
    con.execute("""create or replace table ref.osm_places (
        osm varchar, grp varchar, kind varchar, name varchar, lat double, lon double, stars varchar, rooms int)""")
    osm = ROOT / "docs/data/osm_places.json"
    if osm.exists():
        con.executemany("insert into ref.osm_places values (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(p["osm"], p["group"], p["kind"], p["name"], p["lat"], p["lon"], p["stars"], p["rooms"])
                         for p in json.loads(osm.read_text())["places"]])

    props = json.loads((SEEDS / "portfolio.json").read_text())["properties"]
    con.execute("""create or replace table ref.portfolio (
        id varchar, name varchar, suburb varchar, room_type varchar, bedrooms int,
        nightly_rate double, owner varchar, fee_pct double, since date, bed_band varchar)""")
    con.executemany(
        "insert into ref.portfolio values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(p["id"], p["name"], p["suburb"], p["room_type"], p["bedrooms"], p["nightly_rate"],
          p["owner"], p["fee_pct"], p["since"],
          "0-1" if p["bedrooms"] <= 1 else "5+" if p["bedrooms"] >= 5 else str(p["bedrooms"]))
         for p in props])


def load_bronze(con: duckdb.DuckDBPyConnection, bronze: Path) -> dict:
    """Load every release not yet in the warehouse. Returns load statistics."""
    con.execute("create schema if not exists bronze")
    con.execute("""create table if not exists bronze.loads (
        snapshot_date date primary key, loaded_at timestamp, listings int, new_reviews int)""")
    done = {r[0].isoformat() for r in con.execute("select snapshot_date from bronze.loads").fetchall()}
    releases = sorted(p.name for p in (bronze / "snapshots").iterdir() if (p / "manifest.json").exists())
    stats = {"releases": releases, "loaded": []}

    for rel in releases:
        if rel in done:
            continue
        d = bronze / "snapshots" / rel
        src = f"read_csv('{d / 'listings.csv.gz'}', all_varchar=true, header=true)"
        exists = con.execute("select count(*) from information_schema.tables "
                             "where table_schema='bronze' and table_name='listings_raw'").fetchone()[0]
        if not exists:
            con.execute(f"create table bronze.listings_raw as select '{rel}' as snapshot_date, * from {src} limit 0")
        # A new release may add columns: add them as text before inserting by name.
        have = {r[0] for r in con.execute("select column_name from information_schema.columns "
                                          "where table_schema='bronze' and table_name='listings_raw'").fetchall()}
        for col in con.sql(f"select * from {src} limit 0").columns:
            if col not in have:
                con.execute(f'alter table bronze.listings_raw add column "{col}" varchar')
        con.execute(f"insert into bronze.listings_raw by name select '{rel}' as snapshot_date, * from {src}")
        n_listings = con.execute(f"select count(*) from bronze.listings_raw where snapshot_date='{rel}'").fetchone()[0]

        # Reviews are cumulative in every release: keep only ids we have not seen.
        con.execute("""create table if not exists bronze.reviews (
            review_id bigint primary key, listing_id bigint, review_date date, comments varchar, first_release date)""")
        before = con.execute("select count(*) from bronze.reviews").fetchone()[0]
        con.execute(f"""
            insert into bronze.reviews
            select try_cast(id as bigint), try_cast(listing_id as bigint), try_cast(date as date), comments, '{rel}'
            from read_csv('{d / 'reviews.csv.gz'}', all_varchar=true, header=true) r
            where try_cast(id as bigint) is not null
              and not exists (select 1 from bronze.reviews b where b.review_id = try_cast(r.id as bigint))
            qualify row_number() over (partition by id order by date) = 1""")
        new_reviews = con.execute("select count(*) from bronze.reviews").fetchone()[0] - before

        # Only the newest calendar matters: it is the forward view of the market.
        if rel == releases[-1]:
            con.execute(f"""create or replace table bronze.calendar_latest as
                select listing_id, date, available, minimum_nights
                from read_csv('{d / 'calendar.csv.gz'}', all_varchar=true, header=true)""")

        con.execute("insert into bronze.loads values (?, ?, ?, ?)",
                    [rel, datetime.now(timezone.utc).replace(tzinfo=None), n_listings, new_reviews])
        stats["loaded"].append({"release": rel, "listings": n_listings, "new_reviews": new_reviews})
    return stats


def build(con: duckdb.DuckDBPyConnection) -> list[dict]:
    for f in sorted(SQL.glob("*.sql")):
        con.execute(f.read_text())
    return [dict(zip(("rule", "severity", "failures"), r))
            for r in con.execute("select * from gold.quality").fetchall()]


def rows(con, sql: str) -> list[dict]:
    rel = con.execute(sql)
    cols = [c[0] for c in rel.description]
    out = []
    for r in rel.fetchall():
        out.append({c: (v.isoformat() if hasattr(v, "isoformat") else v) for c, v in zip(cols, r)})
    return out


def publish(con, out: Path, csv_out: Path, quality: list[dict], stats: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    csv_out.mkdir(parents=True, exist_ok=True)

    def dump(name: str, data) -> None:
        (out / f"{name}.json").write_text(json.dumps(data, separators=(",", ":"), default=str))

    # Listings as column arrays: about a third of the size of an array of objects.
    cols = ["listing_id", "suburb", "ward", "room_type", "bedrooms", "accommodates", "price_zar",
            "rating", "reviews_ltm", "est_nights_booked", "est_revenue_zar", "lat", "lon",
            "unavailable_90", "is_superhost", "has_licence", "host_listing_count", "property_type"]
    data = con.execute(f"""
        select l.listing_id, l.suburb, l.ward, l.room_type, l.bedrooms, l.accommodates,
               l.price_zar, l.rating, l.reviews_ltm, l.est_nights_booked, l.est_revenue_zar,
               round(l.lat, 5), round(l.lon, 5), f.unavailable_90, l.is_superhost, l.has_licence,
               l.host_listing_count, l.property_type
        from silver.listings l left join gold.listing_forward f using (listing_id)
        order by l.listing_id""").fetchall()
    dump("listings", {"columns": cols, "rows": [list(r) for r in data]})

    tables = {
        "suburbs": "select k.*, m.* exclude (suburb) from gold.suburb_kpis k "
                   "left join gold.suburb_map_context m using (suburb) order by k.listings desc",
        "map_places": "select osm, grp as group_name, kind, name, lat, lon, stars, rooms from ref.osm_places",
        "comp_stats": "select * from gold.comp_stats order by suburb, room_type, bed_band",
        "monthly_reviews": "select * from gold.monthly_reviews order by month",
        "forward_by_month": "select * from gold.forward_by_month order by month, suburb nulls first",
        "host_segments": "select * from gold.host_segments order by sort_key",
        "review_themes": "select * from gold.review_themes order by theme, suburb nulls first",
        "opportunities": "select * from gold.opportunities order by revenue_gap_zar desc limit 400",
        "portfolio": "select * from gold.portfolio_pricing order by id",
        "listing_history": """select h.* from silver.listing_history h
                              where listing_id in (select listing_id from silver.listing_history where version > 1)
                              order by listing_id, version""",
    }
    for name, sql in tables.items():
        data = rows(con, sql)
        if name != "map_places":  # the map file is published as fetched
            dump(name, data)
        if data:
            with open(csv_out / f"{name}.csv", "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(data[0]))
                w.writeheader()
                w.writerows(data)

    con.execute(f"""copy (select l.listing_id, l.suburb, l.ward, l.room_type, l.property_type, l.bedrooms,
                                 l.accommodates, l.price_zar, l.rating, l.reviews_ltm, l.est_nights_booked,
                                 l.est_revenue_zar, l.lat, l.lon, f.unavailable_30, f.unavailable_90,
                                 l.is_superhost, l.has_licence, l.host_listing_count, l.instant_bookable,
                                 p.comp_p50, p.comp_level
                          from silver.listings l
                          left join gold.listing_forward f using (listing_id)
                          left join gold.listing_pricing p using (listing_id))
                    to '{csv_out / "listings.csv"}' (header)""")
    with open(csv_out / "quality.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["rule", "severity", "failures"])
        w.writeheader()
        w.writerows(quality)

    meta = con.execute("""select max(snapshot_date), (select count(*) from silver.listings),
                                 (select count(*) from gold.active_listings),
                                 (select count(*) from silver.reviews),
                                 (select count(*) from silver.calendar),
                                 (select min(night) from silver.calendar), (select max(night) from silver.calendar),
                                 (select count(distinct snapshot_date) from silver.listing_snapshots),
                                 (select count(*) from silver.listing_history where version > 1)
                          from silver.listing_snapshots""").fetchone()
    dump("meta", {
        "release": meta[0].isoformat(),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "listings": meta[1], "active_listings": meta[2], "reviews": meta[3],
        "calendar_nights": meta[4], "calendar_from": meta[5].isoformat(), "calendar_to": meta[6].isoformat(),
        "releases_loaded": meta[7], "price_changes_tracked": meta[8],
        "releases_available": stats["releases"], "loaded_this_run": stats["loaded"],
        "quality": quality,
        "sources": {
            "listings": "Inside Airbnb, Cape Town (CC BY 4.0), https://insideairbnb.com",
            "suburbs": "GeoNames (CC BY 4.0), https://www.geonames.org",
            "fx": "Frankfurter (European Central Bank reference rates), https://frankfurter.dev",
            "map": "OpenStreetMap contributors (ODbL), via the Overpass API",
        },
    })


def main(bronze: Path, warehouse: Path, out: Path, csv_out: Path) -> int:
    warehouse.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(warehouse))
    load_reference(con)
    stats = load_bronze(con, bronze)
    quality = build(con)
    for q in quality:
        print(f"{'FAIL' if q['failures'] else 'ok  '} [{q['severity']}] {q['rule']}: {q['failures']}")
    if any(q["failures"] and q["severity"] == "error" for q in quality):
        print("Quality gate failed: nothing published.")
        return 1
    publish(con, out, csv_out, quality, stats)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:] + [None] * 4
    sys.exit(main(Path(a[0] or "../bronze"), Path(a[1] or ROOT / "warehouse/ct.duckdb"),
                  Path(a[2] or ROOT / "docs/data"), Path(a[3] or ROOT / "powerbi/data")))
