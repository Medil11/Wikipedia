-- Rebuilt in full: loading an old day changes the baseline of the 28 days after it.
-- shortcut: fine for about a year of data, make it incremental over a 28-day window beyond that
with loaded_days as (
    select distinct date from {{ ref('fct_article_daily') }}
),

candidates as (
    select * from {{ ref('fct_article_daily') }}
    where views >= {{ var('min_spike_views') }} and not is_suspected_bot
),

baselines as (
    select
        c.date,
        c.lang,
        c.title,
        -- Median, so that yesterday's spike does not hide today's. A day without the article counts as 0.
        median(coalesce(h.views, 0)) as median_views,
        count(*) as history_days
    from candidates as c
    inner join loaded_days as d
        on d.date < c.date and d.date >= c.date - {{ var('baseline_days') }}
    left join {{ ref('fct_article_daily') }} as h
        on h.date = d.date and h.lang = c.lang and h.title = c.title
    group by c.date, c.lang, c.title
)

select
    c.date,
    c.lang,
    c.title,
    c.views,
    c.peak_hour,
    b.history_days,
    greatest(b.median_views, {{ var('baseline_floor') }})::bigint as usual_views,
    c.views - usual_views as extra_views,
    c.views / usual_views as multiplier
from candidates as c
inner join baselines as b using (date, lang, title)
where b.history_days >= {{ var('min_history_days') }}
    and c.views >= {{ var('spike_multiplier') }} * usual_views
