{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/period_top.parquet') }}

select
    period, date, lang, title, views,
    row_number() over (partition by period, date, lang order by views desc, title) as rank
from {{ ref('fct_article_periods') }}
where not is_suspected_bot
qualify rank <= 50
order by period, date, lang, rank
