{{ config(materialized='incremental', incremental_strategy='delete+insert', unique_key='date') }}

-- Reloading a date replaces that whole date, so reruns and out-of-order backfills are safe.
select
    date,
    lang,
    title,
    sum(desktop + mobile)::bigint as views,
    sum(mobile) / sum(desktop + mobile) as mobile_share,
    arg_max(hour, desktop + mobile) as peak_hour,
    -- People use both desktop and mobile. Traffic that is almost purely one of them is usually a bot.
    mobile_share < 0.10 or mobile_share > 0.975 as is_suspected_bot
from {{ ref('stg_pageviews') }}
{% if is_incremental() and var('start_date', none) %}
where date between '{{ var("start_date") }}' and '{{ var("end_date") }}'
{% endif %}
group by date, lang, title
