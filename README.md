# Cape Town Short-Stay Platform

A data platform and CRM for a short-term rental management company in Cape Town. It is built on real, raw market data: every Airbnb listing, calendar night and guest review in the city, published by [Inside Airbnb](https://insideairbnb.com). Daily rand exchange rates come from the European Central Bank, and live map data (hotels, guest houses, beaches and attractions) comes from the OpenStreetMap API.

**Live app:** https://khoro2001.github.io/cape-town-short-stay-platform/

![Market overview](docs/images/overview.png)

## The business problem

Cape Town is South Africa's biggest short-stay market. The latest release has 27,760 listings, and Inside Airbnb estimates their revenue at about R2.9 billion a year. Management companies run listings for owners and take a fee of 15–20%. They face three questions every week:

1. **Are our properties priced right?** An owner who charges R3,600 a night in a suburb where similar homes go for R11,000 loses money every night. An owner who charges far above the market loses bookings.
2. **Which owners should we sign next?** Most supply comes from people with a single listing. 10,418 hosts run exactly one. Some of them are underpriced or poorly rated in suburbs where demand is strong. Those owners stand to gain the most from professional management.
3. **What do guests actually complain about?** Noise, power cuts, check-in and cleanliness all show up in reviews. Knowing the local pattern tells a manager what to fix before it costs a rating.

The platform answers all three from the raw data and keeps the answers current. When Inside Airbnb publishes a new release, the pipeline loads it on its own and the app updates.

## What the app does

The demo company is **Table Bay Stays**. Its 30 properties and their owners are fictional. Every market number they are compared with is real.

| Screen | What it does |
| --- | --- |
| Market overview | Active listings, market revenue, stays by month (from reviews), nights already booked for each coming month, and who supplies the market |
| Suburb map | 258 suburbs on a map, coloured by price, forward bookings, nights booked or multi-listing hosts, with live layers of hotels, guest houses, beaches and attractions from OpenStreetMap. Each suburb has a scorecard with comp prices by bedroom count, the competing hotels and attractions within 2 km, the distance to the nearest beach and its top guest complaints |
| Pricing tool | Takes a suburb, type, size and rate. Shows where the rate sits against comparable active listings (25th, median, 75th percentile), the revenue at typical occupancy, and the real listings behind the comparison |
| Portfolio | Checks each managed property against its comps. Flags it as underpriced, overpriced or in range, and works out the revenue left on the table. Rates can be edited |
| Owner leads | A Kanban pipeline (New → Contacted → Proposal sent → Signed / Lost) of the top 400 real listings run by single-listing hosts that are priced below their comps or rated under 4.6, in suburbs that are filling up fast. Only listings with a guest review in the 90 days before the release and an open calendar count, so dormant listings that hosts have since removed are left out. Each card shows the revenue gap a year. Cards have notes and can become tasks |
| Tasks | Follow-ups linked to properties and leads, with due dates and overdue flags |
| Guest insights | Topics guests mention, and how often each is a complaint, from 338,000 reviews in the last 24 months, citywide or per suburb |
| Owner report | A printable report for each owner: rates against the market, recommendations and local guest themes |
| Data & quality | Pipeline lineage, the latest quality checks, the exchange-rate history, price changes tracked between releases, and sources |

Prices can be shown in rand, dollars, euros or pounds using that day's rates. CRM state (lead stages, notes, tasks, edited rates) is saved in the browser.

| Portfolio against the market | Pricing tool | Owner leads |
| --- | --- | --- |
| ![Portfolio](docs/images/portfolio.png) | ![Pricing](docs/images/pricing.png) | ![Leads](docs/images/leads.png) |

## The data pipeline

```
Inside Airbnb ──► discover ──► bronze (raw, contract-checked, archived) ──► silver (DuckDB) ──► gold ──► quality gate ──► app + Power BI
GeoNames ───────► suburb reference data ─────────────────────────────────┘
ECB via Frankfurter ──► daily rand exchange rates ─────────────────────────────────────────────────────────► app
OpenStreetMap Overpass API ──► hotels, guest houses, beaches, attractions ──► gold (suburb map context) ──► app + Power BI
```

**Discover and ingest (daily).** `discover.py` reads the Inside Airbnb download page and finds every Cape Town release. `ingest.py` downloads any release not yet archived. Before anything is kept, each file is checked against a contract: required columns and a minimum row count. The raw files are then committed, with byte counts, SHA-256 checksums and row counts, to an orphan `bronze` branch. That gives a permanent, auditable archive of every release, including releases that Inside Airbnb later takes off its site.

**Silver (DuckDB).** `transform.py` loads each new release into a DuckDB warehouse. Raw columns arrive as text, so a type change in a future release cannot break the load, and new columns are added automatically. The SQL in `sql/01_silver.sql` then does the cleaning:
- types and cleans every listing (prices such as `"$1,114.00"` are rand amounts stored as text);
- places each listing in its nearest named suburb from the GeoNames gazetteer, instead of Inside Airbnb's numbered wards;
- builds a **type 2 slowly changing dimension** of listing history: a new version whenever price, type, size, minimum stay, host or licence changes between releases, and a closed record when a listing disappears;
- keeps the forward calendar from the newest release (10.1 million listing-nights);
- loads reviews **incrementally**: each release contains every review ever written, so only review ids not yet seen are inserted. Reviewer names and ids are never loaded.

The warehouse is cached between runs, so a release is only processed once.

**Gold.** `sql/02_gold.sql` builds the business tables:
- **Active listings.** A listing only counts as active with a guest review in the six months before the release, so paused or removed listings don't distort prices.
- **Comparable sets.** For every suburb, room type and bedroom band, the narrowest set with at least 8 active listings is used: the suburb itself, then suburbs within 3 km, then the whole city.
- **Pricing.** Each listing and each managed property is priced against its comparable set.
- **Suburb scorecards.**
- **Forward bookings** by month.
- **Monthly stays.**
- **Host segments.**
- **Review themes.** Mentions and complaints are counted with literal, readable patterns.
- **Owner leads.**

**Quality gate.** `sql/03_quality.sql` runs 12 rules, including:
- unique ids;
- coordinates inside Cape Town;
- every listing mapped to a suburb;
- ratings in range;
- no calendar nights or reviews for unknown listings or from the future;
- exactly one current version per listing in the history;
- a minimum market size.

If any error-level rule fails, nothing is published. Warnings, such as listings without a price, are published and shown in the app.

**Live data.** On weekdays the workflow fetches the European Central Bank's reference rates for the rand against the dollar, euro and pound, and appends them to a year of history. On every run `osm.py` queries the OpenStreetMap Overpass API for about 1,000 hotels, guest houses, hostels, serviced apartments, beaches, attractions, museums and viewpoints in Cape Town. It tries several public Overpass servers in turn and keeps the last good file if all of them fail. Gold then counts the competing hotels and guest houses and the attractions within 2 km of each suburb, and the distance to the nearest named beach.

**Orchestration.** GitHub Actions runs the whole pipeline:
- `ingest.yml` checks daily for new releases.
- `pipeline.yml` runs after every ingest and on weekdays. It runs the tests, updates exchange rates, transforms, checks quality, and commits the refreshed data that the app and Power BI read.
- `reference.yml` refreshes the suburb gazetteer monthly.

## Power BI

`powerbi/CapeTownShortStay.pbip` is a Power BI Project written as code by `powerbi/build_pbip.py`. The semantic model is in TMDL and the report pages are in PBIR JSON. It reads the gold tables that the pipeline publishes to `powerbi/data/`, so the report refreshes with each run. It has six pages:
- **Market:** KPIs, stays by month, forward bookings, a suburb map and host segments.
- **Suburbs:** the suburb scorecard.
- **Portfolio:** properties against comps, and the revenue upside.
- **Owner leads.**
- **Guests:** topic mention and complaint rates.
- **Data quality.**

## Tech stack

- **Python 3.12**: ingestion, orchestration and the Power BI generator
- **DuckDB**: warehouse and all silver and gold transforms, in SQL
- **GitHub Actions**: scheduled pipeline, warehouse cache and tests
- **Git (`bronze` branch)**: raw data archive with checksums
- **pytest**: pipeline tests on a two-release fixture (price parsing, SCD2 history, incremental reviews, suburb mapping, forward calendar, quality gate, review themes)
- **HTML, CSS and JavaScript, Chart.js, Leaflet**: the CRM web app on GitHub Pages
- **Power BI (PBIP: TMDL and PBIR)**: report as code
- **Data:** Inside Airbnb, GeoNames, European Central Bank rates via Frankfurter, and the OpenStreetMap Overpass API

## Folder structure

```
cape-town-short-stay-platform/
├── .github/workflows/
│   ├── ingest.yml            daily: discover and archive new Inside Airbnb releases to the bronze branch
│   ├── pipeline.yml          after each ingest and on weekdays: tests, FX, transform, quality gate, publish
│   └── reference.yml         monthly: refresh the Cape Town suburb gazetteer
├── pipeline/
│   ├── discover.py           finds Cape Town releases on the Inside Airbnb site
│   ├── ingest.py             downloads, contract-checks and archives raw releases
│   ├── places.py             builds the suburb reference from GeoNames
│   ├── fx.py                 daily rand exchange rates with a year of history
│   ├── osm.py                live map data from the OpenStreetMap Overpass API
│   └── transform.py          loads bronze into DuckDB, runs the SQL, quality gate, publishes
├── sql/
│   ├── 01_silver.sql         cleaned listings, suburb mapping, SCD2 history, calendar, reviews
│   ├── 02_gold.sql           comps, pricing, scorecards, forward bookings, themes, leads, portfolio
│   └── 03_quality.sql        data-quality rules
├── seeds/
│   ├── places.json           Cape Town suburbs from GeoNames
│   ├── place_aliases.json    spelling fixes and places outside the metro
│   └── portfolio.json        the fictional managed portfolio
├── tests/test_transform.py   pipeline tests
├── docs/
│   ├── index.html            the CRM web app
│   ├── data/                 gold tables published by the pipeline (JSON)
│   └── images/               screenshots
├── powerbi/
│   ├── CapeTownShortStay.pbip
│   ├── CapeTownShortStay.SemanticModel/   TMDL model
│   ├── CapeTownShortStay.Report/          PBIR report
│   ├── build_pbip.py         generates the project
│   ├── theme.json
│   └── data/                 gold tables published by the pipeline (CSV)
└── warehouse/                DuckDB file (cached in CI, not in Git)
```

The `bronze` branch holds `snapshots/<release date>/` with the raw `listings.csv.gz`, `calendar.csv.gz`, `reviews.csv.gz`, `neighbourhoods.geojson` and a `manifest.json` for each release.

## Notes on the data

- **Occupancy and revenue.** These are Inside Airbnb's estimates, based on reviews, minimum stays and prices. They are not actual bookings.
- **Forward calendar.** "Booked ahead" counts nights that are unavailable in the calendar. That covers both real bookings and nights the host has blocked.
- **Review topics.** These are found with plain word patterns and should be read as signals, not exact counts.
- **Price history.** History starts with the first archived release. Price changes appear from the next release onwards.
- **Fictional data.** The Table Bay Stays properties, owners, rates and fees are invented. The leads are real public listings, shown without host names.

## Data sources and licences

- Listings, calendar and reviews: [Inside Airbnb](https://insideairbnb.com/get-the-data/), Cape Town, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- Suburb names and locations: [GeoNames](https://www.geonames.org), licensed under CC BY 4.0
- Exchange rates: European Central Bank reference rates via [Frankfurter](https://frankfurter.dev)
- Hotels, guest houses, beaches and attractions: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, licensed under the ODbL, via the Overpass API
- Map tiles: © OpenStreetMap contributors
