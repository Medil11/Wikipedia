{{ config(severity='warn') }}
-- A language at under half its median daily traffic usually means a broken source file.
with daily as (
    select date, lang, sum(views) as views from {{ ref('fct_article_daily') }} group by all
)

select *, median(views) over (partition by lang) as usual
from daily
qualify views < 0.5 * usual
