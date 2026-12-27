select date, lang, count(distinct hour) as hours
from {{ source('wikimedia', 'raw_pageviews') }}
group by all
having hours <> 24
