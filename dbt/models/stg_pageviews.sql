{{ config(materialized='view') }}

-- One row per article and hour (UTC), with everything that is not an article removed.
select p.date, p.lang, p.title, p.hour, p.desktop, p.mobile
from {{ source('wikimedia', 'raw_pageviews') }} as p
where p.title <> '-'  -- Wikimedia's placeholder for "title unknown"
    and not exists (
        select 1 from {{ ref('main_pages') }} as m
        where m.lang = p.lang and m.title = p.title
    )
    -- Match real namespaces only: "Avengers:_Doomsday" has a colon and is an article.
    and not exists (
        select 1 from {{ ref('non_article_prefixes') }} as n
        where n.lang = p.lang
            and contains(p.title, ':')
            and n.prefix = lower(split_part(p.title, ':', 1))
    )
