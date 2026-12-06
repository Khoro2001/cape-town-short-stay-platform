-- Data-quality checks. Each row is one rule; a failed rule with severity 'error' stops the publish.

create or replace table gold.quality as
select * from (values
    ('listing ids unique in latest release', 'error',
        (select count(*) - count(distinct listing_id) from silver.listings)),
    ('listings with coordinates outside Cape Town', 'error',
        (select count(*) from silver.listings where lat not between -34.40 and -33.45 or lon not between 18.30 and 19.00)),
    ('listings without a suburb', 'error',
        (select count(*) from silver.listings where suburb is null)),
    ('listings more than 8 km from their suburb centre', 'warn',
        (select count(*) from silver.listings where km_to_suburb_centre > 8)),
    ('listings without a price', 'warn',
        (select count(*) from silver.listings where price_zar is null)),
    ('prices outside R150 to R100,000 a night (excluded from stats)', 'warn',
        (select count(*) from silver.listings where price_zar not between 150 and 100000)),
    ('ratings outside 0 to 5', 'error',
        (select count(*) from silver.listings where rating not between 0 and 5)),
    ('calendar nights for unknown listings', 'error',
        (select count(*) from silver.calendar c where not exists (select 1 from silver.listings l where l.listing_id = c.listing_id))),
    ('reviews for listings never seen', 'warn',
        (select count(*) from silver.reviews where suburb is null)),
    ('reviews dated after the release', 'error',
        (select count(*) from silver.reviews where review_date > (select max(snapshot_date) from silver.listings) + interval 7 day)),
    ('more than one current version per listing', 'error',
        (select count(*) from (select listing_id from silver.listing_history where is_current group by 1 having count(*) > 1))),
    ('fewer than 5,000 active listings', 'error',
        (select case when count(*) < 5000 then 1 else 0 end from gold.active_listings))
) t(rule, severity, failures);
