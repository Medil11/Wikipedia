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

Dagster runs the steps, one partition per UTC day. DuckDB is the warehouse and dbt holds the SQL. GitHub Actions
starts it every day, so nothing depends on a computer being left on.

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

The dashboard shows the published data until you have loaded some of your own into `data/`.

**Load past dates (backfill).** In the UI, choose *Materialize* and a date range, or:

```powershell
dbt parse --project-dir dbt --profiles-dir dbt
dagster asset materialize -m wiki_trends.definitions --select "raw_pageviews,raw_monthly_top,kind:dbt,reasons" --partition-range "2026-12-13...2026-12-26"
```

Allow about 2 minutes a day; Wikimedia limits each IP address to 3 connections. The first run also takes about
half an hour to collect the monthly lists, because that API refuses fast requests. Spikes need at least
7 earlier days. To go back further than 1 December 2026, change `start_date` in `wiki_trends/definitions.py`.

Wikimedia asks clients to identify themselves: set `WIKI_USER_AGENT` to a name and contact of your choice.

## Decisions worth explaining

- **File names mark the end of the hour.** The `20261220-000000` file holds the last hour of 19 December.
  Reading names literally puts every day an hour out. I found this by comparing totals with Wikimedia's
  official API, and that comparison is now an automatic check on each run.
- **A spike is judged against the article's own median**, not its average, over up to 28 earlier days.
  An average would be dragged up by yesterday's spike and hide today's.
- **Months and years use a second source.** Hourly files for two years would be about 700 GB, so these views use
  Wikimedia's official monthly top-1000 lists since 2024. A month is compared with the median of the 12 months before
  it, and a year with the same months of the year before, so an unfinished year is compared fairly.
- **Unknown numbers are shown as limits.** An article outside a month's top 1000 has no published number in that list,
  only a ceiling. The dashboard then says "at least 24 times" or "under 224,570 views" instead of guessing.
  A year adds up only the months an article was listed, so its total can be slightly low.
- **Yearly pages are compared with last year's page.** "Deaths in 2026" is a new title but not news, so its usual level
  comes from "Deaths in 2025".
- **A "not found" is not trusted.** Wikimedia's monthly API sometimes answers 404 for a list that exists, so the
  pipeline retries and never saves an incomplete month. A month still missing is left out on both sides of a comparison.
- **The "why" is a quote, not a guess.** For the five biggest jumps, the pipeline looks in the Wikipedia article for a
  sentence dated to that day or the two days before (for months and years: to the month with the most views) and shows
  it as a quote. The sentence may not be the real cause, and when there is none the page says nothing.
- **Backfills can run in any order.** Reloading a date replaces that date. Spikes are recalculated in full,
  because loading an old day changes the baseline of the days after it.
- **Late files are expected.** On 20 December 2026 files arrived about 15 hours late. A missing recent hour
  is retried later; a day is only written once all 24 hours are there.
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

## How it stays up to date

[`daily.yml`](.github/workflows/daily.yml) runs on GitHub Actions at 04:17, 10:17 and 16:17 UTC. If yesterday is already
published, or Wikimedia is late, it stops within a minute or two. Otherwise it:

1. restores the days it already has from the [`data` release](https://github.com/Medil11/Wikipedia/releases/tag/data)
   and downloads only the missing ones from Wikimedia, plus last month's top list once it is out
2. rebuilds the warehouse from the last 42 days and runs every test
3. publishes the dashboard's files, unless a test failed (the API comparison and the traffic-drop test only warn)

The runner keeps nothing between runs, so every result can be rebuilt from the raw days in the release. Data lives
in a release rather than in commits because rewriting binary files daily would bloat the repository.

The [live dashboard](https://wikipedia-trends.streamlit.app/) runs `dashboard/app.py` on Streamlit Community Cloud
and reads those published files, so it shows the last 42 days, and every month and year since January 2025.

## Windows note

If Smart App Control blocks a DLL when dbt starts, run `pip uninstall sqlglotc`. It is an optional
speed-up and dbt works without it.

Data: [Wikimedia pageviews](https://dumps.wikimedia.org/other/pageviews/readme.html), CC0.
