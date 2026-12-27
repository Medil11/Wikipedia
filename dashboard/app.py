"""Reads only the small Parquet marts, so it can be hosted without the warehouse."""
from pathlib import Path
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

MARTS = Path(__file__).resolve().parent.parent / "data" / "marts"
LANGS = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "ja": "Japanese",
         "ru": "Russian", "it": "Italian", "pt": "Portuguese", "ar": "Arabic", "zh": "Chinese"}
BLUE, INK, MUTED, GRID = "#257de0", "#191919", "#666666", "#e7e7e7"
TOP_N = 10

st.set_page_config(page_title="Wikipedia trends", page_icon=":material/trending_up:", layout="wide")


@st.cache_data
def load(name: str, modified: float) -> pd.DataFrame:  # `modified` refreshes the cache after a run
    df = pd.read_parquet(MARTS / f"{name}.parquet")
    df["date"] = pd.to_datetime(df["date"])
    df["article"] = df["title"].str.replace("_", " ")
    return df


def mart(name: str) -> pd.DataFrame:
    return load(name, (MARTS / f"{name}.parquet").stat().st_mtime)


def styled(chart: alt.Chart | alt.LayerChart, height: int) -> alt.Chart | alt.LayerChart:
    return (
        chart.properties(height=height)
        .configure_view(stroke=None)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=GRID, domainColor="#c2c2c2",
                        ticks=False, labelFontSize=12, labelPadding=6)
    )


def ranked_bars(df: pd.DataFrame, tooltip: list, usual: bool = False):
    # An explicit order: with sort=None the chart keeps the previous day's order when the day changes.
    y = alt.Y("article:N", sort=df["article"].tolist(), title=None, axis=alt.Axis(labelLimit=260, labelColor=INK, domain=False))
    x = alt.X("views:Q", title="Views that day", axis=alt.Axis(format="~s", tickCount=5))
    base = alt.Chart(df).encode(y=y, tooltip=tooltip)
    chart = base.mark_bar(color=BLUE, size=16, cornerRadiusEnd=4).encode(x=x)
    if usual:
        chart += base.mark_tick(color=INK, thickness=2, size=22).encode(x="usual_views:Q")
        chart += base.mark_text(align="left", dx=6, color=INK).encode(x="views:Q", text="label:N")
    return styled(chart, 34 * len(df) + 50)


def line(df: pd.DataFrame, x: alt.X, tooltip: list):
    hover = alt.selection_point(on="pointerover", nearest=True, empty=False, encodings=["x"])
    base = alt.Chart(df).encode(x=x, y=alt.Y("views:Q", title="Views", axis=alt.Axis(format="~s", tickCount=5)))
    points = base.mark_circle(size=80, color=BLUE).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=tooltip
    ).add_params(hover)
    return styled(base.mark_line(color=BLUE, strokeWidth=2) + points, 260)


st.title("What is the world reading on Wikipedia?")

if not (MARTS / "spikes.parquet").exists():
    st.info("No data yet. Materialize the assets in Dagster first (see the README).")
    st.stop()

top, spikes = mart("top_articles"), mart("spikes")

left, right, _ = st.columns([1, 1, 2])
day = left.selectbox("Day (UTC)", sorted(top["date"].unique(), reverse=True), format_func=lambda d: f"{d:%a %d %B %Y}")
lang = right.selectbox("Wikipedia", list(LANGS), format_func=LANGS.get)

day_spikes = spikes[(spikes["date"] == day) & (spikes["lang"] == lang)].copy()
day_top = top[(top["date"] == day) & (top["lang"] == lang)]

spike_col, top_col = st.columns(2, gap="large")
with spike_col:
    st.subheader("Sudden spikes")
    st.caption("At least 5 times the article's usual views. The black mark is the usual level.")
    if len(day_spikes):
        day_spikes["label"] = day_spikes["multiplier"].map("{:,.0f}×".format)
        st.altair_chart(ranked_bars(day_spikes.head(TOP_N), usual=True, tooltip=[
            alt.Tooltip("article", title="Article"),
            alt.Tooltip("views", title="Views", format=","),
            alt.Tooltip("usual_views", title="Usual views", format=","),
            alt.Tooltip("label", title="Times usual"),
        ]), width="stretch")
    elif day < spikes["date"].min():
        st.info(f"Spikes start on {spikes['date'].min():%d %B %Y}: the first week of data sets the usual level.")
    else:
        st.info("Nothing spiked on this Wikipedia that day.")

with top_col:
    st.subheader("Most read")
    st.caption("Total views, desktop and mobile. Suspected bot traffic is left out.")
    st.altair_chart(ranked_bars(day_top.head(TOP_N), tooltip=[
        alt.Tooltip("article", title="Article"), alt.Tooltip("views", title="Views", format=","),
    ]), width="stretch")

st.subheader("Look closer at one article")
choices = pd.concat([day_spikes, day_top])["article"].drop_duplicates()
article = st.selectbox("Article", choices)
title = article.replace(" ", "_")
st.markdown(f"[Read it on Wikipedia](https://{lang}.wikipedia.org/wiki/{quote(title, safe='')})")


def pick(name: str) -> pd.DataFrame:
    df = mart(name)
    return df[(df["lang"] == lang) & (df["article"] == article)]


history_col, hours_col = st.columns(2, gap="large")
with history_col:
    st.markdown("**Views per day**")
    # Days under 100 views are not stored; show them as 0 instead of joining the line across them.
    days = pd.DataFrame({"date": sorted(top["date"].unique())})
    history = days.merge(pick("article_history")[["date", "views"]], how="left").fillna({"views": 0})
    st.altair_chart(line(history, alt.X("date:T", title=None, axis=alt.Axis(format="%d %b", grid=False, tickCount=7)), [
        alt.Tooltip("date:T", title="Day", format="%d %b %Y"), alt.Tooltip("views", title="Views", format=","),
    ]), width="stretch")
with hours_col:
    st.markdown("**Hour by hour on the selected day (UTC)**")
    hours = pick("spike_hours")
    hours = hours[hours["date"] == day]
    if len(hours):
        hours = pd.DataFrame({"hour": range(24)}).merge(hours[["hour", "views"]], how="left").fillna({"views": 0})
        st.altair_chart(line(hours, alt.X("hour:Q", title="Hour", scale=alt.Scale(domain=[0, 23]), axis=alt.Axis(grid=False, tickCount=12)), [
            alt.Tooltip("hour", title="Hour"), alt.Tooltip("views", title="Views", format=","),
        ]), width="stretch")
    else:
        st.info("Hourly detail is kept for spiking articles only.")

with st.expander("See the numbers as tables"):
    st.dataframe(day_spikes[["rank", "article", "views", "usual_views", "multiplier", "peak_hour"]], hide_index=True,
                 column_config={"multiplier": st.column_config.NumberColumn(format="%.1f×")})
    st.dataframe(day_top[["rank", "article", "views"]], hide_index=True)

st.caption("Source: Wikimedia pageview files (CC0).")
