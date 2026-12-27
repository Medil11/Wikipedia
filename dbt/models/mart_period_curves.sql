{{ config(materialized='external', location=env_var('WIKI_DATA_DIR', '../data') ~ '/marts/period_curves.parquet') }}

-- Monthly views behind each spike: the 12 months ending with that month, or the months of that year.
-- under_floor marks months the article was not on the list, where views is only an upper limit.
select
    s.period, s.date, s.lang, s.title, m.month,
    coalesce(a.views, m.list_floor) as views,
    a.views is null as under_floor
from {{ ref('mart_period_spikes') }} as s
inner join (select distinct month, lang, list_floor from {{ ref('fct_article_monthly') }}) as m
    on m.lang = s.lang
    and case s.period
        when 'month' then m.month <= s.date and m.month > s.date - interval 12 month
        else date_trunc('year', m.month) = s.date
    end
left join {{ ref('fct_article_monthly') }} as a
    on a.month = m.month and a.lang = s.lang and a.title = s.title
order by s.period, s.date, s.lang, s.title, m.month
