"""Keep Wikimedia's official monthly top-1000 lists, one Parquet file per month."""
import json
import shutil
import time
from datetime import date, timedelta
from itertools import product
from pathlib import Path

import duckdb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from wiki_trends.ingest import LANGS, ROOT, USER_AGENT, NotPublishedYet

MONTHLY_DIR = ROOT / "data" / "raw_monthly"
FIRST_MONTH = date(2024, 1, 1)  # 2025 is the first year with a full year to compare against
API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/top"

session = requests.Session()
session.headers["User-Agent"] = USER_AGENT
session.mount("https://", HTTPAdapter(max_retries=Retry(total=8, backoff_factor=2, status_forcelist=[429, 502, 503, 504])))


def fetch_top(lang: str, access: str, month: date) -> list[dict]:
    time.sleep(1)  # the API refuses bursts of requests
    r = session.get(f"{API}/{lang}.wikipedia/{access}/{month:%Y/%m}/all-days", timeout=60)
    if r.status_code == 404:
        raise NotPublishedYet(r.url)
    r.raise_for_status()
    return r.json()["items"][0]["articles"]


def complete_months(today: date) -> list[date]:
    months, month = [], FIRST_MONTH
    while (following := (month + timedelta(days=32)).replace(day=1)) <= today:
        months.append(month)
        month = following
    return months


def ingest_month(month: date, out_dir: Path = MONTHLY_DIR) -> None:
    out = out_dir / f"monthly-{month:%Y-%m}.parquet"
    if out.exists():
        return
    # Each list is kept as it arrives, so a retry only asks for the ones still missing.
    work_dir = out_dir.parent / "tmp" / f"{month:%Y-%m}"
    work_dir.mkdir(parents=True, exist_ok=True)
    missing = None
    for lang, access in product(LANGS, ("all-access", "mobile-web")):
        saved = work_dir / f"{lang}-{access}.json"
        if saved.exists():
            continue
        try:
            articles = fetch_top(lang, access, month)
        except NotPublishedYet as error:
            missing = error
            continue
        rows = [{"lang": lang, "access": access, "title": a["article"], "views": a["views"]} for a in articles]
        partial = saved.with_suffix(".part")
        partial.write_text(json.dumps(rows), encoding="utf-8")
        partial.replace(saved)
    if missing:
        raise missing
    with duckdb.connect() as con:
        con.execute(
            f"""
            copy (
                select date '{month}' as month, lang, title,
                    max(views) filter (access = 'all-access') as views,
                    max(views) filter (access = 'mobile-web') as mobile_views
                from read_json('{work_dir.as_posix()}/*.json',
                    columns = {{'lang': 'varchar', 'access': 'varchar', 'title': 'varchar', 'views': 'bigint'}})
                group by all having views is not null
                order by lang, views desc
            ) to '{(work_dir / "top.parquet").as_posix()}' (format parquet, compression zstd)
            """
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "top.parquet").replace(out)
    shutil.rmtree(work_dir)


def ingest_all_months(today: date, out_dir: Path = MONTHLY_DIR) -> list[str]:
    """Fetch every complete month we lack and return the ones still missing; the next run retries those."""
    months = complete_months(today)
    for attempt in range(4):
        if attempt:
            time.sleep(660)  # the API sometimes says 404 for a list that exists, and caches that for 10 minutes
        missing = []
        for month in months:
            try:
                ingest_month(month, out_dir)
            except (NotPublishedYet, requests.RequestException) as error:  # never block the daily update
                print(f"Missing: {error}")
                missing.append(month)
        if not missing or missing == months[-1:]:  # the newest month may simply not be out yet
            break
    return [f"{month:%Y-%m}" for month in missing]
