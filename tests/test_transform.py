"""Pipeline tests on a small two-release fixture shaped like Inside Airbnb's files."""
import csv
import gzip
import json
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import transform  # noqa: E402

COLS = ["id", "name", "listing_url", "host_id", "host_since", "host_is_superhost",
        "calculated_host_listings_count", "latitude", "longitude", "neighbourhood_cleansed",
        "room_type", "property_type", "accommodates", "bedrooms", "beds", "bathrooms",
        "bathrooms_text", "price", "minimum_nights", "availability_30", "availability_90",
        "availability_365", "number_of_reviews", "number_of_reviews_ltm", "first_review",
        "last_review", "review_scores_rating", "review_scores_cleanliness",
        "review_scores_location", "review_scores_value", "estimated_occupancy_l365d",
        "estimated_revenue_l365d", "instant_bookable", "license"]


def listing(i, price, lat=-33.918, lon=18.389, bedrooms=2):
    return {"id": i, "name": f"Flat {i}", "listing_url": f"https://www.airbnb.com/rooms/{i}",
            "host_id": 100 + i, "host_since": "2020-01-01", "host_is_superhost": "t",
            "calculated_host_listings_count": 1, "latitude": lat, "longitude": lon,
            "neighbourhood_cleansed": "Ward 54", "room_type": "Entire home/apt",
            "property_type": "Entire rental unit", "accommodates": 4, "bedrooms": bedrooms,
            "beds": 2, "bathrooms": "", "bathrooms_text": "1.5 baths", "price": price,
            "minimum_nights": 2, "availability_30": 10, "availability_90": 40,
            "availability_365": 200, "number_of_reviews": 30, "number_of_reviews_ltm": 8,
            "first_review": "2021-01-01", "last_review": "2026-03-01",
            "review_scores_rating": 4.8, "review_scores_cleanliness": 4.9,
            "review_scores_location": 4.9, "review_scores_value": 4.7,
            "estimated_occupancy_l365d": 120, "estimated_revenue_l365d": 150000,
            "instant_bookable": "f", "license": ""}


def write_gz(path, header, rows):
    with gzip.open(path, "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for r in rows:
            w.writerow([r[c] for c in header] if isinstance(r, dict) else r)


def release(root, date, listings, reviews, calendar):
    d = root / "snapshots" / date
    d.mkdir(parents=True)
    write_gz(d / "listings.csv.gz", COLS, listings)
    write_gz(d / "reviews.csv.gz", ["listing_id", "id", "date", "reviewer_id", "reviewer_name", "comments"], reviews)
    write_gz(d / "calendar.csv.gz", ["listing_id", "date", "available", "minimum_nights", "maximum_nights"], calendar)
    (d / "manifest.json").write_text(json.dumps({"release": date}))


@pytest.fixture()
def warehouse(tmp_path):
    bronze = tmp_path / "bronze"
    r1 = [(1, 11, "2026-01-02", 9, "Alice", "Spotless and great views"),
          (2, 12, "2026-01-03", 9, "Bob", "The flat was dirty and noisy")]
    release(bronze, "2026-01-01",
            [listing(1, "$1,000.00"), listing(2, "$800.00"), listing(3, "$600.00")], r1,
            [(1, "2026-01-02", "f", 2, 30)])
    release(bronze, "2026-04-01",
            [listing(1, "$1,000.00"), listing(2, "$950.00")],
            r1 + [(1, 13, "2026-03-20", 9, "Carol", "Power outage all night")],
            [(1, "2026-04-02", "f", 2, 30), (1, "2026-04-03", "t", 2, 30), (2, "2026-04-02", "t", 2, 30)])
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    transform.load_reference(con)
    stats = transform.load_bronze(con, bronze)
    quality = transform.build(con)
    return con, stats, quality, bronze


def test_prices_are_parsed_from_dollar_formatted_text(warehouse):
    con, *_ = warehouse
    assert con.execute("select price_zar from silver.listings where listing_id = 2").fetchone()[0] == 950.0
    assert con.execute("select bathrooms from silver.listings where listing_id = 2").fetchone()[0] == 1.5


def test_history_versions_price_changes_and_closes_delisted(warehouse):
    con, *_ = warehouse
    h = con.execute("select listing_id, version, valid_from::varchar, valid_to::varchar, price_zar, is_current "
                    "from silver.listing_history order by 1, 2").fetchall()
    assert h == [
        (1, 1, "2026-01-01", None, 1000.0, True),
        (2, 1, "2026-01-01", "2026-04-01", 800.0, False),
        (2, 2, "2026-04-01", None, 950.0, True),
        (3, 1, "2026-01-01", "2026-04-01", 600.0, False),
    ]


def test_reviews_load_once_and_drop_reviewer_identity(warehouse):
    con, stats, *_ = warehouse
    assert [r["new_reviews"] for r in stats["loaded"]] == [2, 1]
    cols = [c[0] for c in con.execute("select * from silver.reviews limit 0").description]
    assert "reviewer_name" not in cols and "reviewer_id" not in cols


def test_rerun_loads_nothing_new(warehouse):
    con, _, _, bronze = warehouse
    assert transform.load_bronze(con, bronze)["loaded"] == []
    assert con.execute("select count(*) from bronze.reviews").fetchone()[0] == 3


def test_listings_get_a_named_suburb(warehouse):
    con, *_ = warehouse
    assert con.execute("select suburb from silver.listings where listing_id = 1").fetchone()[0] == "Sea Point"


def test_forward_calendar_uses_latest_release_only(warehouse):
    con, *_ = warehouse
    assert con.execute("select count(*) from silver.calendar").fetchone()[0] == 3
    assert con.execute("select unavailable_30 from gold.listing_forward where listing_id = 1").fetchone()[0] == 0.5


def test_quality_gate_flags_a_market_too_small_to_publish(warehouse):
    _, _, quality, _ = warehouse
    failed = {q["rule"] for q in quality if q["failures"] and q["severity"] == "error"}
    assert failed == {"fewer than 5,000 active listings"}


def test_review_themes_count_complaints(warehouse):
    con, *_ = warehouse
    t = dict(con.execute("select theme, complaints from gold.review_themes where suburb is null").fetchall())
    assert t["Cleanliness"] == 1 and t["Noise"] == 1 and t["Power & load-shedding"] == 1
