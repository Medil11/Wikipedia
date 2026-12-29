"""Dagster: one daily partition flows from Wikimedia's files, through dbt, to the dashboard marts."""
import json
from datetime import date, datetime, timedelta, timezone

import dagster as dg
import duckdb
import requests
from dagster_dbt import DbtCliResource, DbtProject, dbt_assets

from wiki_trends import monthly, reasons
from wiki_trends.ingest import RAW_DIR, ROOT, USER_AGENT, NotPublishedYet, ingest_day

daily = dg.DailyPartitionsDefinition(start_date="2026-12-01")
# A backfill is one run over a date range: Wikimedia caps connections and DuckDB allows one writer.
one_run = dg.BackfillPolicy.single_run()

dbt_project = DbtProject(project_dir=ROOT / "dbt")
dbt_project.prepare_if_dev()


@dg.asset(partitions_def=daily, backfill_policy=one_run, group_name="ingest", kinds={"python", "parquet"})
def raw_pageviews(context: dg.AssetExecutionContext) -> dg.MaterializeResult:
    """24 hourly files (~1 GB) reduced to one Parquet file (~20 MB) for each day."""
    stats = {}
    for key in context.partition_keys:
        day = date.fromisoformat(key)
        try:
            stats[key] = ingest_day(day)
        except NotPublishedYet as e:
            if datetime.now(timezone.utc).date() - day > timedelta(days=2):
                raise  # too old to be merely late
            raise dg.RetryRequested(max_retries=15, seconds_to_wait=3600) from e
        context.log.info(f"{key}: {stats[key]}")
    return dg.MaterializeResult(
        metadata={"rows": sum(s["rows"] for s in stats.values()), "days": dg.MetadataValue.json(stats)}
    )


# The policy lets this run together with a range of days, as the GitHub workflow does.
@dg.asset(group_name="ingest", kinds={"python", "parquet"}, backfill_policy=dg.BackfillPolicy.single_run())
def raw_monthly_top() -> dg.MaterializeResult:
    """Official top-1000 lists for every complete month since 2024. Only missing months are fetched."""
    missing = monthly.ingest_all_months(datetime.now(timezone.utc).date())
    return dg.MaterializeResult(metadata={"missing_months": ", ".join(missing) or "none"})


@dg.asset_check(asset=raw_pageviews)
def matches_official_api() -> dg.AssetCheckResult:
    """Our total for English Main_Page, on the newest day, must agree with Wikimedia's own API."""
    day = max(p.name for p in RAW_DIR.glob("date=*")).removeprefix("date=")
    ours = duckdb.connect().execute(
        f"select sum(desktop + mobile)::bigint from '{RAW_DIR.as_posix()}/date={day}/*.parquet' "
        "where lang = 'en' and title = 'Main_Page'"
    ).fetchone()[0]
    stamp = day.replace("-", "")
    r = requests.get(
        "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/"
        f"Main_Page/daily/{stamp}/{stamp}",
        headers={"User-Agent": USER_AGENT}, timeout=30,
    )
    if r.status_code == 404:  # the API can lag behind the files by a few hours
        return dg.AssetCheckResult(
            passed=False, severity=dg.AssetCheckSeverity.WARN, metadata={"day": day, "note": "not in the API yet"}
        )
    r.raise_for_status()
    official = r.json()["items"][0]["views"]
    return dg.AssetCheckResult(
        passed=abs(ours - official) <= 0.001 * official,
        severity=dg.AssetCheckSeverity.WARN,
        metadata={"day": day, "ours": ours, "official": official},
    )


@dbt_assets(manifest=dbt_project.manifest_path, partitions_def=daily, backfill_policy=one_run)
def dbt_models(context: dg.AssetExecutionContext, dbt: DbtCliResource):
    (ROOT / "data" / "marts").mkdir(parents=True, exist_ok=True)  # dbt-duckdb does not create it
    dates = context.partition_key_range
    dbt_vars = {"start_date": dates.start, "end_date": dates.end}
    yield from dbt.cli(["build", "--vars", json.dumps(dbt_vars)], context=context).stream()


@dg.asset(name="reasons", group_name="explain", kinds={"python", "parquet"}, backfill_policy=one_run,
          deps=[dg.AssetKey(m) for m in ("mart_spikes", "mart_period_spikes", "mart_period_curves")])
def spike_reasons() -> dg.MaterializeResult:
    """For the biggest jumps, the sentence of the article that is dated to those days."""
    return dg.MaterializeResult(metadata=reasons.update_reasons())


daily_job = dg.define_asset_job("daily_trends", selection="*", partitions_def=daily)

defs = dg.Definitions(
    assets=[raw_pageviews, raw_monthly_top, dbt_models, spike_reasons],
    asset_checks=[matches_official_api],
    jobs=[daily_job],
    # Files are normally complete about 2 hours after midnight UTC; late ones are retried hourly.
    schedules=[dg.build_schedule_from_partitioned_job(daily_job, hour_of_day=6)],
    resources={"dbt": DbtCliResource(project_dir=dbt_project)},
)
