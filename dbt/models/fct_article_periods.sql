-- Months and years side by side, each compared with its own "usual":
--   month: the median of the 12 months before it
--   year:  the same months of the year before, so an unfinished year is compared fairly
-- "Deaths in 2026" is also compared with "Deaths in 2025", or every yearly page would look like a jump.
-- An article missing from a month's list counts as the list's lowest entry. The usual level is then
-- a ceiling and the multiplier a minimum, which is_minimum says.
with listed as (
    select month, lang, title, views from {{ ref('fct_article_monthly') }}
    union all
    -- The same views again under next year's title, for titles that contain their year
    select month, lang, replace(title, year(month)::varchar, (year(month) + 1)::varchar), views
    from {{ ref('fct_article_monthly') }}
    where contains(title, year(month)::varchar)
),

history as (
    select month, lang, title, max(views) as views from listed group by all
),

months as (
    select distinct month, lang, list_floor from {{ ref('fct_article_monthly') }}
),

month_usual as (
    select
        a.month, a.lang, a.title,
        median(coalesce(h.views, m.list_floor)) as usual_views,
        bool_or(h.views is null) as is_minimum
    from {{ ref('fct_article_monthly') }} as a
    inner join months as m
        on m.lang = a.lang and m.month < a.month and m.month >= a.month - interval 12 month
    left join history as h
        on h.month = m.month and h.lang = a.lang and h.title = a.title
    where a.month >= (select min(month) + interval 12 month from months)
    group by a.month, a.lang, a.title
    having count(*) >= 10  -- a month can be missing until a later run gets it
),

years as (
    select
        date_trunc('year', month)::date as year, lang, title,
        sum(views)::bigint as views,
        sum(views) filter (is_suspected_bot) > 0.5 * sum(views) as is_suspected_bot
    from {{ ref('fct_article_monthly') }}
    group by all
),

year_usual as (
    select
        y.year, y.lang, y.title,
        sum(coalesce(h.views, m.list_floor)) as usual_views,
        -- Only months that exist in both years, so a gap in one year cannot look like growth
        coalesce(sum(a.views), 0) as comparable_views,
        bool_or(h.views is null or a.views is null) as is_minimum
    from years as y
    -- Every loaded month of this year that also has its counterpart one year earlier
    inner join months as this_year
        on this_year.lang = y.lang and date_trunc('year', this_year.month) = y.year
    inner join months as m
        on m.lang = y.lang and m.month = this_year.month - interval 1 year
    left join history as h
        on h.month = m.month and h.lang = y.lang and h.title = y.title
    left join {{ ref('fct_article_monthly') }} as a
        on a.month = this_year.month and a.lang = y.lang and a.title = y.title
    group by y.year, y.lang, y.title
)

select
    'month' as period, a.month as date, a.lang, a.title, a.views,
    coalesce(a.is_suspected_bot, false) as is_suspected_bot,
    u.usual_views::bigint as usual_views, u.is_minimum,
    a.views - u.usual_views::bigint as extra_views, a.views / u.usual_views as multiplier
from {{ ref('fct_article_monthly') }} as a
inner join month_usual as u using (month, lang, title)
union all by name
select
    'year' as period, y.year as date, y.lang, y.title, y.views,
    coalesce(y.is_suspected_bot, false) as is_suspected_bot,
    u.usual_views::bigint as usual_views, u.is_minimum,
    (u.comparable_views - u.usual_views)::bigint as extra_views, u.comparable_views / u.usual_views as multiplier
from years as y
inner join year_usual as u using (year, lang, title)
