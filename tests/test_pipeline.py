"""End to end on tiny fake files: hourly .gz -> daily Parquet -> dbt build -> marts."""
import gzip
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from wiki_trends import ingest, monthly, reasons

DBT_DIR = ingest.ROOT / "dbt"
FIRST_DAY = date(2026, 1, 1)
DAYS = [FIRST_DAY + timedelta(days=i) for i in range(9)]


def test_file_names_mark_the_end_of_the_hour():
    assert ingest.hour_url(date(2026, 1, 1), 0).endswith("/2026/2026-01/pageviews-20260101-010000.gz")
    assert ingest.hour_url(date(2026, 12, 31), 23).endswith("/2027/2027-01/pageviews-20270101-000000.gz")


def fake_download(url: str, dest: Path) -> None:
    spike = "20260109" in url and not url.endswith("-000000.gz")
    lines = ["en Main_Page 900 0", "en.m Special:Search 500 0", "en Rare_page 1 0", "xx Other_wiki 999 0"]
    for lang in ingest.LANGS:
        lines += [f"{lang} Steady 100 0", f"{lang}.m Steady 300 0"]
    # The quote and the colon are both legal in titles and must survive parsing and filtering.
    views = 500 if spike else 5
    lines += [f'en Movie:_"The_Sequel" {views} 0', f'en.m Movie:_"The_Sequel" {views * 3} 0']
    lines += ["en Bot_target 4000 0"] if spike else []
    dest.write_bytes(gzip.compress("\n".join(lines).encode()))


def fake_top(lang: str, access: str, month: date) -> list[dict]:
    share = 1 if access == "all-access" else 0.8
    views = {"Main_Page": 9_000_000, "Steady": 5000, f"Deaths_in_{month.year}": 5000, "Lowest": 1000}
    if month == date(2025, 6, 1):
        views["Movie:_\"The_Sequel\""] = 30_000  # off the list, so under 1000, in every other month
    return [{"article": title, "views": int(v * share)} for title, v in views.items()]


def test_only_complete_months_are_fetched():
    assert monthly.complete_months(date(2024, 3, 31)) == [date(2024, 1, 1), date(2024, 2, 1)]
    assert monthly.complete_months(date(2024, 4, 1))[-1] == date(2024, 3, 1)


def test_false_not_found_is_retried_and_never_saved(tmp_path, monkeypatch):
    calls = []

    def flaky(lang, access, month):
        calls.append((lang, access, month))
        if (lang, access) == ("ar", "all-access") and calls.count(calls[-1]) == 1:
            raise ingest.NotPublishedYet("a false 404")
        return fake_top(lang, access, month)

    monkeypatch.setattr(monthly, "fetch_top", flaky)
    monkeypatch.setattr(monthly.time, "sleep", lambda seconds: None)
    january = tmp_path / "raw_monthly" / "monthly-2024-01.parquet"
    assert monthly.ingest_all_months(date(2024, 2, 1), tmp_path / "raw_monthly") == ["2024-01"]
    assert not january.exists()
    assert monthly.ingest_all_months(date(2024, 3, 1), tmp_path / "raw_monthly") == ["2024-02"]
    assert january.exists()
    assert calls.count(("en", "all-access", date(2024, 1, 1))) == 1  # lists we already have are not asked for again


def test_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "download", fake_download)
    monkeypatch.setattr(monthly, "fetch_top", fake_top)
    for month in monthly.complete_months(date(2025, 8, 1)):  # January 2024 to July 2025
        if month != date(2024, 2, 1):
            monthly.ingest_month(month, tmp_path / "raw_monthly")
    for day in DAYS:
        ingest.ingest_day(day, tmp_path / "raw")
    (tmp_path / "marts").mkdir()

    def dbt_build(*args):
        dbt = Path(sys.executable).with_name("dbt")
        r = subprocess.run(
            [str(dbt), "build", "--target-path", str(tmp_path / "target"), *args], cwd=DBT_DIR,
            env={**os.environ, "WIKI_DATA_DIR": tmp_path.as_posix(), "DBT_PROFILES_DIR": str(DBT_DIR)},
            capture_output=True, text=True, encoding="utf-8",
        )
        assert r.returncode == 0, r.stdout

    def query(sql):
        with duckdb.connect(str(tmp_path / "warehouse.duckdb"), read_only=True) as con:
            return con.execute(sql).fetchall()

    small_lists = ("--vars", '{"min_list_size": 3}')
    dbt_build(*small_lists)
    articles = {t for (t,) in query("select distinct title from fct_article_daily")}
    assert articles == {"Steady", 'Movie:_"The_Sequel"', "Bot_target"}

    spikes = duckdb.sql(f"select date, title, views, usual_views from '{tmp_path.as_posix()}/marts/spikes.parquet'").fetchall()
    assert spikes == [(DAYS[-1], 'Movie:_"The_Sequel"', 23 * 2000 + 20, 480)]

    # "Usual" is the list floor of 1000: a year ago for the month, and the same 6 loaded months for the year so far.
    jumps = duckdb.connect().execute(
        "select period, date, views, usual_views, is_minimum "
        f"from '{tmp_path.as_posix()}/marts/period_spikes.parquet' where lang = 'en' order by period"
    ).fetchall()
    assert jumps == [("month", date(2025, 6, 1), 30_000, 1000, True), ("year", date(2025, 1, 1), 30_000, 6000, True)]

    # February 2024 is missing, so the year is compared over 6 months and "Steady" must not look like growth.
    steady = query("select views, usual_views, multiplier from fct_article_periods "
                   "where period = 'year' and lang = 'ar' and title = 'Steady'")
    assert steady == [(35_000, 30_000, 1.0)]

    # Reloading one date must replace it, not duplicate it or touch the others.
    before = query("select * from fct_article_daily order by all")
    dbt_build("--vars", '{"start_date": "2026-01-03", "end_date": "2026-01-03", "min_list_size": 3}')
    assert query("select * from fct_article_daily order by all") == before

    # The jumps are explained by the dated sentence of their article, and a second run keeps the answers.
    monkeypatch.setattr(reasons, "fetch_articles", lambda lang, titles: {t: "It came out in June 2025. It was a hit." for t in titles})
    first = reasons.update_reasons(tmp_path / "marts")
    assert first["explained"] >= 2 and first["looked_up"] == first["jumps"]
    second = reasons.update_reasons(tmp_path / "marts")
    assert second["jumps"] == first["jumps"] and second["looked_up"] < first["looked_up"]


def test_failed_hour_leaves_no_partial_day(tmp_path, monkeypatch):
    def missing_last_hour(url, dest):
        if url.endswith("20260102-000000.gz"):
            raise ingest.NotPublishedYet(url)
        fake_download(url, dest)

    monkeypatch.setattr(ingest, "download", missing_last_hour)
    with pytest.raises(ingest.NotPublishedYet):
        ingest.ingest_day(FIRST_DAY, tmp_path / "raw")
    assert not list((tmp_path / "raw").rglob("*.parquet"))

    monkeypatch.setattr(ingest, "download", fake_download)
    assert ingest.ingest_day(FIRST_DAY, tmp_path / "raw")["rows"] > 0


ARTICLE = """{{Infobox person|died={{Death date|2026|12|22}}}}
[[File:Portrait.jpg|thumb|Seen on 22 December 2026 in [[Paris]].]]
'''John Doe Jr.''' (May 31, 1930 – December 22, 2026) was an [[actor|American actor]].<ref>{{cite web|date=22 December 2026}}</ref>
He lived for {{age|1930}} years until 22 December 2026.
[[Category:Deaths on 22 December 2026]]"""


def test_reason_is_a_whole_clean_sentence():
    text = reasons.plain_text(ARTICLE)
    day = [reasons.date_pattern("en", 2026, 12, 22)]
    assert reasons.find_reason(text, day) == "John Doe Jr. (May 31, 1930 – December 22, 2026) was an American actor."
    assert reasons.find_reason(text, [reasons.date_pattern("en", 2026, 12, 2)]) is None  # not part of "22"


@pytest.mark.parametrize("lang, sentence", [
    ("de", "Er starb am 22. Dezember 2026 in Berlin."), ("fr", "Il est mort le 22 décembre 2026 à Paris."),
    ("es", "Murió el 22 de diciembre de 2026 en Madrid."), ("it", "È morto il 22 dicembre 2026 a Roma."),
    ("pt", "Morreu em 22 de dezembro de 2026 em Lisboa."), ("ru", "Он умер 22 декабря 2026 года в Москве."),
    ("ja", "彼は2026年12月22日に東京都内の病院で死去したと発表された。"), ("zh", "他于2026年12月22日在北京的一家医院逝世，享年九十六岁。"),
    ("ar", "توفي في 22 ديسمبر 2026 في القاهرة."),
])
def test_dates_are_found_in_every_language(lang, sentence):
    assert reasons.find_reason(sentence, [reasons.date_pattern(lang, 2026, 12, 22)]) == sentence
    assert reasons.find_reason(sentence, [reasons.date_pattern(lang, 2026, 12)]) == sentence
