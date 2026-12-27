-- One row per month, language and article, from the official top-1000 lists.
with limits as (
    -- Below these numbers an article is not on the list: we only know it had fewer views than this.
    select month, lang, min(views) as list_floor, min(mobile_views) as mobile_floor
    from {{ source('wikimedia', 'raw_monthly_top') }}
    group by month, lang
)

select
    p.month,
    p.lang,
    p.title,
    p.views,
    l.list_floor,
    coalesce(p.mobile_views, l.mobile_floor) / p.views as mobile_share,
    mobile_share < 0.10 or mobile_share > 0.975 as is_suspected_bot
from {{ source('wikimedia', 'raw_monthly_top') }} as p
inner join limits as l using (month, lang)
where {{ is_article('p') }}
