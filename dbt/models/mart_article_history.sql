{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/article_history.parquet') }}

-- Daily views, before and after, for every article the dashboard can show.
select date, lang, title, views
from {{ ref('fct_article_daily') }}
where (lang, title) in (
    select (lang, title) from {{ ref('mart_top_articles') }}
    union
    select (lang, title) from {{ ref('mart_spikes') }}
)
order by lang, title, date
