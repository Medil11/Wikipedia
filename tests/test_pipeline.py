"""End to end on tiny fake files: hourly .gz -> daily Parquet -> dbt build -> marts."""
import gzip
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from wiki_trends import ingest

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


def test_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "download", fake_download)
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

    dbt_build()
    articles = {t for (t,) in query("select distinct title from fct_article_daily")}
    assert articles == {"Steady", 'Movie:_"The_Sequel"', "Bot_target"}

    spikes = duckdb.sql(f"select date, title, views, usual_views from '{tmp_path.as_posix()}/marts/spikes.parquet'").fetchall()
    assert spikes == [(DAYS[-1], 'Movie:_"The_Sequel"', 23 * 2000 + 20, 480)]

    # Reloading one date must replace it, not duplicate it or touch the others.
    before = query("select * from fct_article_daily order by all")
    dbt_build("--vars", '{"start_date": "2026-01-03", "end_date": "2026-01-03"}')
    assert query("select * from fct_article_daily order by all") == before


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
