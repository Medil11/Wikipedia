{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/spikes.parquet') }}

select
    *,
    row_number() over (partition by date, lang order by extra_views desc, title) as rank
from {{ ref('fct_spikes') }}
qualify rank <= 50
order by date, lang, rank
