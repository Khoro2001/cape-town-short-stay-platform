-- Gold layer: the business tables the web app and Power BI read.

create schema if not exists gold;

-- A listing counts as "active" when it has a price and a guest review in the 6 months before the
-- release. Listings with no recent guests are often paused or already removed from Airbnb.
create or replace view gold.active_listings as
select *,
       case when bedrooms is null or bedrooms <= 1 then '0-1'
            when bedrooms >= 5 then '5+' else bedrooms::varchar end as bed_band
from silver.listings
where price_zar between 150 and 100000 and reviews_ltm > 0
  and last_review >= snapshot_date - interval 6 month;

-- Forward 30 and 90 night position per listing (unavailable = booked or blocked by the host).
create or replace table gold.listing_forward as
with base as (
    select c.listing_id, c.night, c.is_open,
           c.night - (select min(night) from silver.calendar) as day_no
    from silver.calendar c
)
select listing_id,
       round(avg(case when day_no < 30 then (not is_open)::int end), 3) as unavailable_30,
       round(avg(case when day_no < 90 then (not is_open)::int end), 3) as unavailable_90,
       round(avg((not is_open)::int), 3)                                 as unavailable_365
from base group by listing_id;

-- Price statistics for comparable listings. For every suburb, room type and bedroom
-- band the tool uses the narrowest comp set with at least 8 listings: the suburb itself,
-- then suburbs whose centre is within 3 km, then the whole city.
create or replace table gold.suburb_centres as
select suburb, avg(lat) as lat, avg(lon) as lon, count(*) as listings
from silver.listings group by suburb;

create or replace table gold.suburb_neighbours as
select a.suburb, b.suburb as neighbour,
       2 * 6371 * asin(sqrt(pow(sin(radians(b.lat - a.lat) / 2), 2) +
           cos(radians(a.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - a.lon) / 2), 2))) as km
from gold.suburb_centres a cross join gold.suburb_centres b
where a.suburb = b.suburb
   or 2 * 6371 * asin(sqrt(pow(sin(radians(b.lat - a.lat) / 2), 2) +
           cos(radians(a.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - a.lon) / 2), 2))) <= 3;

create or replace table gold.comp_stats as
with sets as (
    select a.suburb, 1 as priority, 'suburb' as comp_level, a.* exclude (suburb)
    from gold.active_listings a
    union all
    select n.suburb, 2, 'within 3 km', a.* exclude (suburb)
    from gold.suburb_neighbours n join gold.active_listings a on a.suburb = n.neighbour
    union all
    select s.suburb, 3, 'city', a.* exclude (suburb)
    from gold.suburb_centres s cross join gold.active_listings a
    where a.room_type in ('Entire home/apt', 'Private room')
),
stats as (
    select suburb, room_type, bed_band, priority, comp_level,
           count(*)                              as comps,
           round(quantile_cont(price_zar, 0.25)) as p25,
           round(median(price_zar))              as p50,
           round(quantile_cont(price_zar, 0.75)) as p75,
           round(median(est_nights_booked))      as median_nights,
           round(median(est_revenue_zar))        as median_revenue,
           round(avg(rating), 2)                 as avg_rating
    from sets group by all
)
select * exclude (priority) from stats
where comps >= 8 or priority = 3
qualify row_number() over (partition by suburb, room_type, bed_band order by priority) = 1;

-- Every active listing priced against its comparable set.
create or replace table gold.listing_pricing as
select a.listing_id, a.suburb, a.room_type, a.bed_band, a.price_zar,
       c.comps, c.comp_level, c.p25 as comp_p25, c.p50 as comp_p50, c.p75 as comp_p75
from gold.active_listings a
left join gold.comp_stats c using (suburb, room_type, bed_band);

-- Suburb scorecard.
create or replace table gold.suburb_kpis as
with l as (select * from silver.listings where price_zar between 150 and 100000 or price_zar is null),
a as (select * from gold.active_listings),
f as (select m.suburb, avg(f.unavailable_90) as unavailable_90
      from gold.listing_forward f join silver.listing_suburb m using (listing_id) group by 1),
rv as (select suburb, count(*) as reviews_12m from silver.reviews
       where review_date > (select max(snapshot_date) from silver.listings) - interval 12 month group by 1)
select l.suburb,
       count(*)                                                      as listings,
       count(*) filter (where l.reviews_ltm > 0)                     as active_listings,
       round(avg((l.room_type = 'Entire home/apt')::int), 3)         as entire_home_share,
       (select round(median(price_zar)) from a where a.suburb = l.suburb)                as median_price,
       (select round(median(est_nights_booked)) from a where a.suburb = l.suburb)        as median_nights_booked,
       round(sum(l.est_revenue_zar))                                 as est_revenue_zar,
       round(avg(l.rating), 2)                                       as avg_rating,
       round(avg(l.has_licence::int), 3)                             as licensed_share,
       round(avg((l.host_listing_count > 1)::int), 3)                as multi_listing_host_share,
       round(any_value(f.unavailable_90), 3)                         as forward_unavailable_90,
       coalesce(any_value(rv.reviews_12m), 0)                        as reviews_12m,
       round(avg(l.lat), 5) as lat, round(avg(l.lon), 5) as lon
from l left join f using (suburb) left join rv using (suburb)
group by l.suburb;

-- Live map context per suburb from OpenStreetMap: competing hotels and guest houses
-- nearby, attractions within 2 km, and the distance to the nearest named beach.
create or replace table gold.suburb_map_context as
with d as (
    select c.suburb, o.grp, o.kind,
           2 * 6371 * asin(sqrt(pow(sin(radians(o.lat - c.lat) / 2), 2) +
               cos(radians(c.lat)) * cos(radians(o.lat)) * pow(sin(radians(o.lon - c.lon) / 2), 2))) as km
    from gold.suburb_centres c cross join ref.osm_places o
)
select c.suburb,
       count(*) filter (where d.grp = 'accommodation' and d.kind = 'Hotel' and d.km <= 2)           as hotels_2km,
       count(*) filter (where d.grp = 'accommodation' and d.kind <> 'Hotel' and d.km <= 2)          as guest_houses_2km,
       count(*) filter (where d.grp = 'attraction' and d.km <= 2)                                    as attractions_2km,
       round(min(d.km) filter (where d.grp = 'beach'), 1)                                            as km_to_beach
from gold.suburb_centres c left join d using (suburb)
group by c.suburb;

-- Monthly demand: reviews are left after a stay, so their count per month tracks stays.
create or replace table gold.monthly_reviews as
select date_trunc('month', review_date)::date as month, count(*) as reviews,
       count(distinct listing_id) as listings_reviewed
from silver.reviews
where review_date >= date_trunc('month', (select max(review_date) from silver.reviews)) - interval 60 month
  and review_date < date_trunc('month', (select max(review_date) from silver.reviews))
group by 1;

-- Forward calendar by month (share of nights already unavailable), city and top suburbs.
create or replace table gold.forward_by_month as
select date_trunc('month', c.night)::date as month, m.suburb,
       count(*) as nights, round(avg((not c.is_open)::int), 3) as unavailable_share
from silver.calendar c join silver.listing_suburb m using (listing_id)
group by grouping sets ((1), (1, 2));

-- Hosts by portfolio size: who controls supply.
create or replace table gold.host_segments as
with h as (select host_id, count(*) as n, sum(est_revenue_zar) as rev from silver.listings group by 1)
select case when n = 1 then '1 listing' when n <= 5 then '2-5' when n <= 20 then '6-20' else '21+' end as segment,
       min(n) as sort_key, count(*) as hosts, sum(n) as listings, round(sum(rev)) as est_revenue_zar
from h group by 1;

-- Review themes from the last 24 months: how often guests raise a topic and how
-- often they raise it as a complaint. Patterns are deliberately literal.
create or replace table gold.review_themes as
with r as (
    select suburb, lower(comments) as t from silver.reviews
    where review_date > (select max(review_date) from silver.reviews) - interval 24 month
),
themes(theme, mention, complaint) as (values
    ('Cleanliness',     'clean|spotless|tidy|dirty|stain',                'dirty|not clean|wasn''t clean|unclean|stain|dusty|mould|mold'),
    ('Location',        'location|walking distance|close to|central',    'far from|unsafe area|not safe|dodgy'),
    ('Host communication','communicat|responsive|respond|helpful',       'unresponsive|no response|didn''t respond|did not respond|hard to reach'),
    ('Check-in',        'check-in|check in|checkin|key',                 'couldn''t get in|could not get in|locked out|late check|wait(ed)? for'),
    ('Views',           'view',                                          'no view'),
    ('Power & load-shedding','load ?shedding|power cut|power outage|outage|inverter|generator|backup power', 'power cut|power outage|outage|no power|no electricity'),
    ('Wi-Fi',           'wifi|wi-fi|internet',                           'slow (wifi|wi-fi|internet)|no (wifi|wi-fi|internet)|(wifi|wi-fi|internet) (was|is) (slow|poor|bad|not working)'),
    ('Noise',           'noise|noisy|quiet|loud',                        'noisy|too loud|loud music|street noise|traffic noise|construction noise|noise from|hear everything'),
    ('Safety & security','safe|secure|security',                         'unsafe|not safe|break-in|broken into|stolen|theft'),
    ('Parking',         'parking|garage',                                'no parking|parking (was|is) (difficult|hard|a problem)'),
    ('Value',           'value|price|worth',                             'overpriced|not worth|expensive'),
    ('Water',           'water|shower|geyser|hot water',                 'no hot water|cold shower|no water|water (was|is) (cold|off)')
)
select th.theme, r.suburb,
       count(*) filter (where regexp_matches(r.t, th.mention))   as mentions,
       count(*) filter (where regexp_matches(r.t, th.complaint)) as complaints,
       count(*)                                                   as reviews
from r cross join themes th
group by grouping sets ((th.theme), (th.theme, r.suburb));

-- Owner-acquisition leads: active single-listing hosts whose listing is priced well
-- below its comps or rated below 4.6 in a suburb with strong forward demand.
create or replace table gold.opportunities as
select a.listing_id, a.listing_url, a.listing_name, a.suburb, a.room_type, a.bedrooms,
       a.price_zar, p.comp_p50,
       round(a.price_zar / nullif(p.comp_p50, 0), 2) as price_index,
       a.rating, a.reviews_ltm, a.est_nights_booked, a.est_revenue_zar,
       f.unavailable_90, k.forward_unavailable_90 as suburb_unavailable_90,
       a.lat, a.lon, a.last_review,
       round(greatest(p.comp_p50 - a.price_zar, 0) * coalesce(a.est_nights_booked, 0)) as revenue_gap_zar,
       concat_ws(', ',
         case when a.price_zar < p.comp_p25 then 'priced below comps' end,
         case when a.rating < 4.6 then 'rating below 4.6' end,
         case when not a.instant_bookable then 'no instant book' end,
         case when not a.is_superhost then 'not a Superhost' end) as reasons
from gold.active_listings a
join gold.listing_pricing p using (listing_id)
left join gold.listing_forward f using (listing_id)
join gold.suburb_kpis k on k.suburb = a.suburb
where a.host_listing_count = 1
  -- live leads only: a guest review in the 90 days before the release and a calendar that is not fully blocked
  and a.last_review >= a.snapshot_date - interval 90 day
  and coalesce(f.unavailable_365, 0) < 0.95
  and (a.price_zar < p.comp_p25 or a.rating < 4.6)
  -- far below comps usually means a different product, not a mispriced one
  and a.price_zar >= 0.5 * p.comp_p50
  and k.forward_unavailable_90 >= (select median(forward_unavailable_90) from gold.suburb_kpis)
  and a.room_type = 'Entire home/apt';

-- The managed portfolio (fictional properties) priced against the real market.
create or replace table gold.portfolio_pricing as
select pf.*, c.comps, c.comp_level, c.p25 as comp_p25, c.p50 as comp_p50, c.p75 as comp_p75,
       c.median_nights as comp_nights, k.forward_unavailable_90
from ref.portfolio pf
left join gold.comp_stats c using (suburb, room_type, bed_band)
left join gold.suburb_kpis k on k.suburb = pf.suburb;
