-- Each list is Wikimedia's top 1000; far fewer rows means a broken download.
select month, lang, count(*) as articles
from {{ source('wikimedia', 'raw_monthly_top') }}
group by all
having articles < {{ var('min_list_size') }}
