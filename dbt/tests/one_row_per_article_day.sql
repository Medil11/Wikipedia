select date, lang, title
from {{ ref('fct_article_daily') }}
group by all
having count(*) > 1
