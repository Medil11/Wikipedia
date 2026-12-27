{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/top_articles.parquet') }}

select
    date, lang, title, views,
    row_number() over (partition by date, lang order by views desc, title) as rank
from {{ ref('fct_article_daily') }}
where not is_suspected_bot
qualify rank <= 50
order by date, lang, rank
