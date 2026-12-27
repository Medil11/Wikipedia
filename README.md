# Wikipedia trends pipeline

**What does the world read about, and what suddenly spikes?**

**[Open the live dashboard](https://wikipedia-trends.streamlit.app/)**

![How it works: Wikimedia files, daily Parquet, dbt and DuckDB, spike detection, Streamlit dashboard, run daily by Dagster](docs/how-it-works.svg)

A daily data pipeline over Wikimedia's hourly page-view files, about 1 GB a day covering every Wikipedia. It
keeps ten languages, removes everything that is not an article, and finds what suddenly spikes.

## What it found

[![Dashboard for 23 December 2026: Clint Eastwood at 390 times his usual views](docs/dashboard.jpg)](https://wikipedia-trends.streamlit.app/)

On 23 December 2026, English views of *Clint Eastwood* went from about 10,600 a day to 4.1 million, peaking
between 02:00 and 03:00 UTC. The articles about his family and films spiked with him, and so did his page in
most of the other languages.

Dagster runs all of it, one partition per UTC day. DuckDB is the warehouse and dbt holds the SQL.

## Run it

Needs Python 3.10 or newer (tested on 3.12) and about 1 GB of download per day of data.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1            # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]" -r dashboard/requirements.txt
$env:DAGSTER_HOME = "$PWD\.dagster"   # macOS/Linux: export DAGSTER_HOME="$PWD/.dagster"
dagster dev                           # http://localhost:3000
streamlit run dashboard/app.py        # in a second terminal, http://localhost:8501
```

In Dagster, turn on the `daily_trends` schedule to load each new day at 06:00 UTC.

**Load past dates (backfill).** In the UI, choose *Materialize* and a date range, or:

```powershell
dbt parse --project-dir dbt --profiles-dir dbt
dagster asset materialize -m wiki_trends.definitions --select "raw_pageviews,kind:dbt" --partition-range "2026-12-13...2026-12-26"
```

Allow about 2 minutes a day; Wikimedia limits each IP address to 3 connections. Spikes need at least
7 earlier days. To go back further than 1 December 2026, change `start_date` in `wiki_trends/definitions.py`.

Wikimedia asks clients to identify themselves: set `WIKI_USER_AGENT` to a name and contact of your choice.

## Decisions worth explaining

- **File names mark the end of the hour.** The `20261220-000000` file holds the last hour of 19 December.
  Reading names literally puts every day an hour out. I found this by comparing totals with Wikimedia's
  official API, and that comparison is now an automatic check on each run.
- **A spike is judged against the article's own median**, not its average, over up to 28 earlier days.
  An average would be dragged up by yesterday's spike and hide today's.
- **Backfills can run in any order.** Reloading a date replaces that date. Spikes are recalculated in full,
  because loading an old day changes the baseline of the days after it.
- **Late files are expected.** On 20 December 2026 files arrived about 15 hours late. A missing recent hour
  is retried every hour; a day is only written once all 24 hours are there.
- **Suspected bots are flagged, not deleted.** People read on phones and computers. An article read almost
  only on one of them (`.xxx` was 98% mobile) is kept in the warehouse but left out of the charts. This is a
  rule of thumb and will sometimes be wrong.
- **Special pages are removed using each wiki's own list of namespaces**, so `Special:Search` goes but
  `Avengers:_Doomsday` stays. `python scripts/refresh_seeds.py` updates the lists.

## Tests

- `pytest` runs the whole pipeline on tiny fake files, including a reload of one date and a missing hour.
- A dbt unit test covers the spike rules. dbt data tests check for duplicates, missing hours, unknown
  languages and sudden traffic drops. They run on every load and show up in Dagster.

## Known limits

- Ten languages. The same topic in two languages counts as two articles.
- Articles under 100 views in a day are not stored, so their level is treated as "at most 100".
- DuckDB allows one writer, so runs queue. That suits one machine, not a team.

## The live dashboard

[wikipedia-trends.streamlit.app](https://wikipedia-trends.streamlit.app/) runs `dashboard/app.py` on Streamlit Community Cloud. It reads only the
small files in `data/marts/`, so it shows the days in the latest commit and updates when new marts are pushed.

## Windows note

If Smart App Control blocks a DLL when dbt starts, run `pip uninstall sqlglotc`. It is an optional
speed-up and dbt works without it.

Data: [Wikimedia pageviews](https://dumps.wikimedia.org/other/pageviews/readme.html), CC0.
