{{ config(materialized='view') }}

-- One row per article and hour (UTC), with everything that is not an article removed.
select p.date, p.lang, p.title, p.hour, p.desktop, p.mobile
from {{ source('wikimedia', 'raw_pageviews') }} as p
where {{ is_article('p') }}
