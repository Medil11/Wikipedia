{# True for real articles: no main page, no "title unknown" placeholder, no Special:, File: and so on. #}
{% macro is_article(p) %}
    {{ p }}.title <> '-'
    and not exists (
        select 1 from {{ ref('main_pages') }} as m
        where m.lang = {{ p }}.lang and m.title = {{ p }}.title
    )
    -- Match real namespaces only: "Avengers:_Doomsday" has a colon and is an article.
    and not exists (
        select 1 from {{ ref('non_article_prefixes') }} as n
        where n.lang = {{ p }}.lang
            and contains({{ p }}.title, ':')
            and n.prefix = lower(split_part({{ p }}.title, ':', 1))
    )
{% endmacro %}
