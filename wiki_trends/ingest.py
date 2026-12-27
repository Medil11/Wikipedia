"""Download Wikipedia's hourly page-view files and keep one compact Parquet file per day."""
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from pathlib import Path

import duckdb
import requests

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
BASE_URL = "https://dumps.wikimedia.org/other/pageviews"
# Wikimedia asks for a User-Agent that identifies you; set WIKI_USER_AGENT to add a contact.
USER_AGENT = os.environ.get("WIKI_USER_AGENT", "wiki-trends-pipeline/0.1")
MAX_CONNECTIONS = 3  # Wikimedia's cap per IP address

LANGS = ("en", "de", "fr", "es", "ja", "ru", "it", "pt", "ar", "zh")
# Articles below this many views in a day are dropped: a huge long tail, none of the trends.
MIN_DAILY_VIEWS = 100


class NotPublishedYet(Exception):
    """An hourly file is missing. Wikimedia sometimes publishes many hours late."""


def hour_url(day: date, hour: int) -> str:
    # File names carry the END of the hour, so 23:00-24:00 is in the next day's 00 file.
    end = datetime.combine(day, time(hour)) + timedelta(hours=1)
    return f"{BASE_URL}/{end:%Y/%Y-%m}/pageviews-{end:%Y%m%d-%H}0000.gz"


def download(url: str, dest: Path) -> None:
    with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=60) as r:
        if r.status_code == 404:
            raise NotPublishedYet(url)
        r.raise_for_status()
        with dest.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        if dest.stat().st_size != int(r.headers["Content-Length"]):
            raise OSError(f"Truncated download: {url}")


def fetch_hour(day: date, hour: int, work_dir: Path) -> None:
    """Hourly .gz -> Parquet with only our languages, desktop and mobile side by side."""
    out = work_dir / f"{hour:02d}.parquet"
    if out.exists():  # left over from an attempt that failed on a later hour
        return
    gz, part = out.with_suffix(".gz"), out.with_suffix(".part")
    download(hour_url(day, hour), gz)
    codes = [c for lang in LANGS for c in (lang, f"{lang}.m")]
    with duckdb.connect() as con:
        con.execute("set enable_progress_bar = false")
        con.execute(
            f"""
            copy (
                select split_part(code, '.', 1) as lang, title, {hour} as hour,
                    coalesce(sum(views) filter (code not like '%.m'), 0)::bigint as desktop,
                    coalesce(sum(views) filter (code like '%.m'), 0)::bigint as mobile
                from read_csv('{gz.as_posix()}', auto_detect = false, header = false,
                    delim = ' ', quote = '', escape = '',
                    columns = {{'code': 'varchar', 'title': 'varchar',
                                'views': 'bigint', 'bytes': 'bigint'}})
                where code in ({", ".join(f"'{c}'" for c in codes)})
                group by all
            ) to '{part.as_posix()}' (format parquet)
            """
        )
    part.replace(out)
    gz.unlink()


def ingest_day(day: date, raw_dir: Path = RAW_DIR) -> dict:
    """Build raw/date=YYYY-MM-DD/pageviews.parquet, or raise without leaving a partial day."""
    out = raw_dir / f"date={day}" / "pageviews.parquet"
    if not out.exists():  # published files never change, so a finished day is final
        work_dir = raw_dir.parent / "tmp" / str(day)
        work_dir.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(MAX_CONNECTIONS) as pool:
            list(pool.map(lambda h: fetch_hour(day, h, work_dir), range(24)))
        part = work_dir / "day.part"
        with duckdb.connect() as con:
            con.execute("set enable_progress_bar = false")
            con.execute(
                f"""
                copy (
                    select * from '{work_dir.as_posix()}/*.parquet'
                    where (lang, title) in (
                        select (lang, title) from '{work_dir.as_posix()}/*.parquet'
                        group by lang, title having sum(desktop + mobile) >= {MIN_DAILY_VIEWS})
                    order by lang, title, hour
                ) to '{part.as_posix()}' (format parquet, compression zstd)
                """
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        part.replace(out)
        shutil.rmtree(work_dir)
    rows, articles, views = duckdb.connect().execute(
        "select count(*), count(distinct (lang, title)), sum(desktop + mobile)::bigint from read_parquet(?)",
        [out.as_posix()],
    ).fetchone()
    return {"rows": rows, "articles": articles, "views": views, "mb": out.stat().st_size / 1e6}


def is_published(day: date) -> bool:
    for hour in range(24):
        r = requests.head(hour_url(day, hour), headers={"User-Agent": USER_AGENT}, timeout=30)
        if r.status_code == 404:
            return False
        r.raise_for_status()
    return True


if __name__ == "__main__":  # python -m wiki_trends.ingest 2026-12-26: are all 24 files there?
    sys.exit(0 if is_published(date.fromisoformat(sys.argv[1])) else 3)  # 3: not yet; 1 would look like a crash
