-- Silver layer: typed, cleaned and conformed data from the raw Inside Airbnb releases.

create schema if not exists silver;

-- One cleaned row per listing per release. Raw columns arrive as text so a
-- changed type in a new release never breaks the load.
create or replace table silver.listing_snapshots as
select
    snapshot_date::date                                              as snapshot_date,
    try_cast(id as bigint)                                           as listing_id,
    name                                                             as listing_name,
    listing_url,
    try_cast(host_id as bigint)                                      as host_id,
    try_cast(host_since as date)                                     as host_since,
    host_is_superhost = 't'                                          as is_superhost,
    try_cast(calculated_host_listings_count as int)                  as host_listing_count,
    try_cast(latitude as double)                                     as lat,
    try_cast(longitude as double)                                    as lon,
    neighbourhood_cleansed                                           as ward,
    room_type,
    property_type,
    try_cast(accommodates as int)                                    as accommodates,
    try_cast(bedrooms as int)                                        as bedrooms,
    try_cast(beds as int)                                            as beds,
    coalesce(
        try_cast(bathrooms as double),
        case when lower(bathrooms_text) like '%half%' then 0.5
             else try_cast(regexp_extract(bathrooms_text, '([0-9.]+)', 1) as double) end
    )                                                                as bathrooms,
    -- Prices are published as text like "$1,114.00"; the amounts are rand.
    try_cast(replace(replace(price, '$', ''), ',', '') as double)    as price_zar,
    try_cast(minimum_nights as int)                                  as minimum_nights,
    try_cast(availability_30 as int)                                 as availability_30,
    try_cast(availability_90 as int)                                 as availability_90,
    try_cast(availability_365 as int)                                as availability_365,
    try_cast(number_of_reviews as int)                               as reviews_total,
    try_cast(number_of_reviews_ltm as int)                           as reviews_ltm,
    try_cast(first_review as date)                                   as first_review,
    try_cast(last_review as date)                                    as last_review,
    try_cast(review_scores_rating as double)                         as rating,
    try_cast(review_scores_cleanliness as double)                    as rating_cleanliness,
    try_cast(review_scores_location as double)                       as rating_location,
    try_cast(review_scores_value as double)                          as rating_value,
    try_cast(estimated_occupancy_l365d as int)                       as est_nights_booked,
    try_cast(estimated_revenue_l365d as double)                      as est_revenue_zar,
    instant_bookable = 't'                                           as instant_bookable,
    nullif(trim(license), '') is not null                            as has_licence
from bronze.listings_raw
where try_cast(id as bigint) is not null;

-- Each listing is matched to the nearest named suburb from the GeoNames gazetteer.
create or replace table silver.listing_suburb as
with latest as (
    select listing_id, lat, lon
    from silver.listing_snapshots
    qualify row_number() over (partition by listing_id order by snapshot_date desc) = 1
),
dist as (
    select l.listing_id, p.name as suburb,
           2 * 6371 * asin(sqrt(
               pow(sin(radians(p.lat - l.lat) / 2), 2) +
               cos(radians(l.lat)) * cos(radians(p.lat)) * pow(sin(radians(p.lon - l.lon) / 2), 2)
           )) as km
    from latest l cross join ref.places p
)
select listing_id, arg_min(suburb, km) as suburb, round(min(km), 2) as km_to_suburb_centre
from dist
group by listing_id;

-- Latest state of every listing seen in the latest release.
create or replace table silver.listings as
select s.*, m.suburb, m.km_to_suburb_centre
from silver.listing_snapshots s
join silver.listing_suburb m using (listing_id)
where s.snapshot_date = (select max(snapshot_date) from silver.listing_snapshots);

-- Slowly changing dimension (type 2): a new version whenever a commercial
-- attribute changes between releases, and a closed record when a listing leaves.
create or replace table silver.listing_history as
with keyed as (
    select listing_id, snapshot_date, price_zar, room_type, accommodates, bedrooms,
           minimum_nights, host_id, has_licence,
           md5(concat_ws('|', price_zar, room_type, accommodates, bedrooms,
                         minimum_nights, host_id, has_licence)) as attr_hash
    from silver.listing_snapshots
),
releases as (
    select snapshot_date, lead(snapshot_date) over (order by snapshot_date) as next_release
    from (select distinct snapshot_date from silver.listing_snapshots)
),
versioned as (
    select *, sum(is_new::int) over (partition by listing_id order by snapshot_date) as version
    from (select *, attr_hash is distinct from lag(attr_hash) over (partition by listing_id order by snapshot_date) as is_new
          from keyed)
),
spans as (
    select listing_id, version, min(snapshot_date) as valid_from, max(snapshot_date) as last_seen,
           any_value(price_zar) as price_zar, any_value(room_type) as room_type,
           any_value(accommodates) as accommodates, any_value(bedrooms) as bedrooms,
           any_value(minimum_nights) as minimum_nights, any_value(host_id) as host_id,
           any_value(has_licence) as has_licence
    from versioned group by listing_id, version
)
select s.listing_id, s.version, s.valid_from,
       -- closed when the next version starts, or at the first release the listing was missing from
       coalesce(lead(s.valid_from) over (partition by s.listing_id order by s.version), r.next_release) as valid_to,
       s.price_zar, s.room_type, s.accommodates, s.bedrooms, s.minimum_nights, s.host_id, s.has_licence,
       coalesce(lead(s.valid_from) over (partition by s.listing_id order by s.version), r.next_release) is null as is_current
from spans s join releases r on r.snapshot_date = s.last_seen;

-- Forward calendar from the latest release: one row per listing per future night.
create or replace table silver.calendar as
select try_cast(listing_id as bigint) as listing_id,
       try_cast(date as date)         as night,
       available = 't'                as is_open,
       try_cast(minimum_nights as int) as minimum_nights
from bronze.calendar_latest;

-- Reviews without reviewer identities.
create or replace table silver.reviews as
select r.review_id, r.listing_id, r.review_date, r.comments, m.suburb
from bronze.reviews r
left join silver.listing_suburb m using (listing_id);
