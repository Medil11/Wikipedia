"""Why did it jump? Quote the sentence of the article that is dated to the days of the jump."""
import re
from datetime import date, timedelta
from html import unescape
from pathlib import Path

import duckdb
import pandas as pd
import requests

from wiki_trends.ingest import ROOT
from wiki_trends.monthly import session

MARTS = ROOT / "data" / "marts"
TOP = 5  # jumps explained per day, month or year and language
BATCH = 10  # articles per request

MONTHS = {
    "en": "January February March April May June July August September October November December",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "it": "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre",
    "pt": "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
    # Russian months change their ending, so only the stem is fixed
    "ru": r"январ\w+ феврал\w+ март\w* апрел\w+ ма[йяе] июн\w+ июл\w+ август\w* сентябр\w+ октябр\w+ ноябр\w+ декабр\w+",
    "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر",
}
# Notes that can vanish from a sentence. Any other template leaves a hole, and we skip sentences with holes.
NOTES = r"(?:sfn|efn|refn?|r|rp|cn|cite|citation|webarchive|fact|as of|better source|when|who|clarify|update)\b"
HOLE = "\0"
CATEGORY = r"\s*:?(?:Category|Kategorie|Catégorie|Categoría|Categoria|Категория|تصنيف|分类|分類)\s*:"
# A sentence ends after a real word or a year, so not after "22." or an initial, nor before a bracket ("Jr. (1930")
SENTENCE_END = r"(?:(?<=[^\W\d]{2}[.!?])|(?<=\d{4}[.!?])|(?<=[)\"”»][.!?]))\s+(?=[^\s(a-z])|(?<=[。！？])"


def date_pattern(lang: str, year: int, month: int, day: int | None = None) -> str:
    """How this language writes a day, or any mention of a month."""
    if lang in ("ja", "zh"):
        return f"{year}年{month}月" + (f"{day}日" if day else "")
    name = MONTHS[lang].split()[month - 1]
    tail = rf"{name}\s(?:de\s|del\s)?{year}"
    if day is None:
        return rf"{tail}|{name}\s\d\d?,\s{year}"
    return rf"(?<!\d){day}(?:er|º|\.)?\s(?:de\s)?{tail}|{name}\s{day},\s{year}"


def plain_text(wikitext: str) -> str:
    text = re.sub(r"<!--.*?-->|<ref[^>]*/>|<ref.*?</ref>", "", wikitext, flags=re.S | re.I)
    text = re.sub(r"\{\{date[^|{}]*\|(\d+)(?:er)?\|([^|{}]+)\|(\d{4})[^{}]*\}\}", r"\1 \2 \3", text, flags=re.I)
    text = re.sub(r"\{\{date[^|{}]*\|(\d[^|{}]*\d{4})[^{}]*\}\}", r"\1", text, flags=re.I)  # the two French styles
    while (shorter := re.sub(
        r"\{\{\s*([^{}]*)\}\}", lambda m: "" if re.match(NOTES, m[1], re.I) else HOLE, text
    )) != text:
        text = shorter
    # [[page|label]] becomes label; files, with their options and captions, disappear
    while (shorter := re.sub(
        r"\[\[([^\[\]]*)\]\]", lambda m: "" if m[1].count("|") > 1 or re.match(CATEGORY, m[1], re.I) else m[1].split("|")[-1],
        text,
    )) != text:
        text = shorter
    text = re.sub(r"\[https?://\S+\s?([^\]]*)\]", r"\1", text)
    return unescape(re.sub(r"<[^>]*>|'{2,}|__\w+__", "", text)).replace("\xa0", " ")


def find_reason(text: str, patterns: list[str]) -> str | None:
    """The first full sentence that matches, trying the patterns in order."""
    sentences = [
        s.strip()
        for line in text.splitlines() if line.strip() and line.strip()[0] not in "|!{}*#:;="
        for s in re.split(SENTENCE_END, line)
    ]
    for pattern in patterns:
        for s in sentences:
            if HOLE not in s and 20 <= len(s) <= 400 and re.search(pattern, s, re.I):
                return re.sub(r"\s+", " ", re.sub(r"\s+([,.;:)])", r"\1", s))
    return None


def fetch_articles(lang: str, titles: list[str]) -> dict[str, str]:
    """Current text of each title, following redirects."""
    r = session.get(f"https://{lang}.wikipedia.org/w/api.php", timeout=60, params={
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(titles),
        "prop": "revisions", "rvprop": "content", "rvslots": "main",
    })
    r.raise_for_status()
    query = r.json()["query"]
    renamed = {x["from"]: x["to"] for key in ("normalized", "redirects") for x in query.get(key, [])}
    pages = {p["title"]: p["revisions"][0]["slots"]["main"]["content"] for p in query["pages"] if "revisions" in p}
    found = {}
    for title in titles:
        name = title
        for _ in range(2):  # first normalized, then redirected
            name = renamed.get(name, name)
        if name in pages:
            found[title] = pages[name]
    return found


def jumps(marts: Path) -> pd.DataFrame:
    """The biggest jumps, each with the day or month in which to look for a cause."""
    return duckdb.connect().execute(
        f"""
        select 'day' as period, date::date as date, lang, title, date::date as look_at
        from '{marts.as_posix()}/spikes.parquet' where rank <= {TOP}
        union all
        select s.period, s.date::date, s.lang, s.title,
            case s.period when 'month' then s.date else arg_max(c.month, c.views) end::date
        from '{marts.as_posix()}/period_spikes.parquet' as s
        inner join '{marts.as_posix()}/period_curves.parquet' as c using (period, date, lang, title)
        where s.rank <= {TOP}
        group by s.period, s.date, s.lang, s.title
        """
    ).df()


def update_reasons(marts: Path = MARTS) -> dict[str, int]:
    out, key = marts / "reasons.parquet", ["period", "date", "lang", "title"]
    todo = jumps(marts)
    if out.exists():
        # Keep what we know. Look again at years, whose peak can move, and at new jumps an editor may still explain.
        known = pd.read_parquet(out)
        recent = known["date"] >= todo.loc[todo["period"] == "day", "date"].max() - timedelta(days=3)
        known = known[(known["period"] != "year") & ~(known["reason"].isna() & recent)]
        known = known.merge(todo[key], on=key)
        todo = todo.merge(known[key], on=key, how="left", indicator=True).query("_merge == 'left_only'")
    else:
        known = pd.DataFrame(columns=[*key, "reason"])

    rows, refused = [], False
    for lang, group in todo.groupby("lang"):
        titles = sorted(group["title"].unique())
        texts = {}
        for i in range(0, len(titles), BATCH):
            if refused:
                break
            try:
                texts |= {t: plain_text(w) for t, w in fetch_articles(lang, titles[i:i + BATCH]).items()}
            except (requests.RequestException, KeyError) as error:
                # Never block the daily update: keep what we have, and the next run looks up the rest
                print(f"Stopped at {lang}: {error}")
                refused = True
        for r in group.itertuples():
            if r.title in texts:
                look_at = pd.Timestamp(r.look_at).date()
                # News often breaks a day or two before the views peak
                days = [look_at - timedelta(days=back) for back in range(3)]
                patterns = (
                    [date_pattern(lang, d.year, d.month, d.day) for d in days] if r.period == "day"
                    else [date_pattern(lang, look_at.year, look_at.month)]
                )
                rows.append([r.period, r.date, lang, r.title, find_reason(texts[r.title], patterns)])
    new = pd.DataFrame(rows, columns=[*key, "reason"])
    result = pd.concat([df for df in (known, new) if len(df)] or [new])
    result["reason"] = result["reason"].astype("string")
    result.to_parquet(out, index=False)
    return {"jumps": len(result), "explained": int(result["reason"].notna().sum()), "looked_up": len(todo)}
