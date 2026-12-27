{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/spike_hours.parquet') }}

-- Hour-by-hour views on the day of the spike: shows when the world noticed.
select date, lang, title, p.hour, (p.desktop + p.mobile)::bigint as views
from {{ ref('mart_spikes') }}
-- Raw, not stg_pageviews: these articles are already filtered, and refiltering all history is slow.
inner join {{ source('wikimedia', 'raw_pageviews') }} as p using (date, lang, title)
order by date, lang, title, hour
