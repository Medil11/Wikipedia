{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/period_spikes.parquet') }}

select
    period, date, lang, title, views, usual_views, is_minimum, extra_views, multiplier,
    row_number() over (partition by period, date, lang order by extra_views desc, title) as rank
from {{ ref('fct_article_periods') }}
where not is_suspected_bot and multiplier >= {{ var('period_multiplier') }}
qualify rank <= 50
order by period, date, lang, rank
