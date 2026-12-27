"""Reads only the small Parquet marts, so it needs neither the warehouse nor the pipeline."""
from html import escape
from pathlib import Path
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

MARTS = Path(__file__).resolve().parent.parent / "data" / "marts"
PUBLISHED = "https://github.com/Medil11/Wikipedia/releases/download/data"
LANGS = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "ja": "Japanese",
         "ru": "Russian", "it": "Italian", "pt": "Portuguese", "ar": "Arabic", "zh": "Chinese"}
BLUE, MUTED, GRID = "#2a4bc4", "#5c626e", "#e6e8ec"

st.set_page_config(page_title="Wikipedia trends", page_icon=":material/trending_up:", layout="wide")


@st.cache_data(ttl="10m", show_spinner="Loading the latest data")
def mart(name: str) -> pd.DataFrame:
    # Your own pipeline run if there is one, otherwise the files the daily workflow publishes.
    df = pd.read_parquet(f"{MARTS if (MARTS / 'spikes.parquet').exists() else PUBLISHED}/{name}.parquet")
    df["date"] = pd.to_datetime(df["date"])
    df["article"] = df["title"].str.replace("_", " ")
    return df


def styled(chart: alt.Chart | alt.LayerChart, height: int) -> alt.Chart | alt.LayerChart:
    return (
        chart.properties(height=height)
        .configure_view(stroke=None)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=GRID, domainColor="#c2c2c2",
                        ticks=False, labelFontSize=12, labelPadding=6)
    )


def compact(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 999_500 else f"{n / 1e3:.0f}k" if n >= 9_950 else f"{n:,.0f}"


def curve(values: list, css_class: str, stroke: str, fill: str) -> str:
    """The series as an image that stretches to its box. An <img>, because st.html removes inline SVG."""
    top, last = max(values) or 1, len(values) - 1
    points = " L".join(f"{100 * i / last:.2f} {100 - 96 * v / top:.2f}" for i, v in enumerate(values))
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" preserveAspectRatio="none">'
        f'<path fill="{fill}" d="M0 100 L{points} L100 100Z"/>'
        f'<path fill="none" stroke="{stroke}" stroke-width="2" vector-effect="non-scaling-stroke" d="M{points}"/></svg>'
    )
    return f'<img class="{css_class}" alt="" src="data:image/svg+xml,{quote(svg)}">'


def hour_labels(values: list) -> str:
    """One invisible strip per hour that shows its exact number on hover or tap."""
    return '<span class="hours-hover">' + "".join(
        f"<span><b>{v:,} views, {h:02d}:00 to {h + 1:02d}:00</b></span>" for h, v in enumerate(values)
    ) + "</span>"


def article_link(title: str) -> str:
    # Titles are written by strangers on the internet, so escape them.
    url = f"https://{lang}.wikipedia.org/wiki/{quote(title, safe='')}"
    return f'<a href="{url}" target="_blank" rel="noopener"><bdi>{escape(title.replace("_", " "))}</bdi></a>'


def line(df: pd.DataFrame, x: alt.X, tooltip: list):
    hover = alt.selection_point(on="pointerover", nearest=True, empty=False, encodings=["x"])
    base = alt.Chart(df).encode(x=x, y=alt.Y("views:Q", title="Views", axis=alt.Axis(format="~s", tickCount=5)))
    points = base.mark_circle(size=80, color=BLUE).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=tooltip
    ).add_params(hover)
    return styled(base.mark_line(color=BLUE, strokeWidth=2) + points, 260)


st.html(Path(__file__).with_name("style.css"))

top, spikes = mart("top_articles"), mart("spikes")

days = sorted(top["date"].unique(), reverse=True)


def move(step: int) -> None:
    st.session_state.day = days[days.index(st.session_state.day) + step]


name_col, controls = st.columns([1, 1], vertical_alignment="bottom")
name_col.html("""<h1 class="wordmark">Wikipedia trends</h1>
<p class="tagline">Each day, the articles that jumped furthest above their usual number of readers</p>""")
with controls.container(horizontal=True, vertical_alignment="bottom", horizontal_alignment="right"):
    # Bound to the address bar, so any day can be bookmarked or shared.
    lang = st.selectbox("Wikipedia", list(LANGS), format_func=LANGS.get, key="wiki", bind="query-params", width=140)
    day = st.selectbox("Day (UTC)", days, format_func=lambda d: f"{d:%d %B %Y}", key="day", bind="query-params", width=180)
    st.button("Earlier", icon=":material/chevron_left:", on_click=move, args=[1], disabled=day == days[-1])
    st.button("Later", icon=":material/chevron_right:", icon_position="right", on_click=move, args=[-1], disabled=day == days[0])

day_spikes = spikes[(spikes["date"] == day) & (spikes["lang"] == lang)]
day_top = top[(top["date"] == day) & (top["lang"] == lang)]

hourly = mart("spike_hours")
hourly = hourly[(hourly["date"] == day) & (hourly["lang"] == lang)]


def day_curve(title: str) -> list:
    return hourly[hourly["title"] == title].set_index("hour")["views"].reindex(range(24), fill_value=0).tolist()


# Lead story: the biggest spike or, without one, the most read article.
if len(day_spikes):
    lead = day_spikes.iloc[0]
    values = day_curve(lead["title"])
    peak = max(range(24), key=values.__getitem__)
    side = "right" if peak > 14 else "left"
    offset = 100 - 100 * peak / 23 if side == "right" else 100 * peak / 23
    st.html(f"""
    <section class="lead">
      <p>Biggest spike on {LANGS[lang]} Wikipedia, {day:%d %B %Y}</p>
      <h2 class="{'long' if len(lead['title']) > 26 else ''}">{article_link(lead["title"])}<sup>[{lead["multiplier"]:,.0f}×]</sup></h2>
      <p class="facts">{lead["views"]:,} views in one day, {lead["multiplier"]:,.0f} times its usual {lead["usual_views"]:,}</p>
      <div class="plot">
        <span class="peak {side}" style="{side}:{offset:.1f}%">{values[peak]:,} views from {peak:02d}:00 to {peak + 1:02d}:00</span>
        {curve(values, "big", "#ffffff", "#5f7ce6")}{hour_labels(values)}
      </div>
      <div class="hours"><span>00:00 UTC</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span></div>
    </section>""")
else:
    lead = day_top.iloc[0]
    first = spikes["date"].min()
    reason = (f"Spikes start on {first:%d %B %Y}, once a week of data has set each article's usual level."
              if day < first else "Nothing spiked on this Wikipedia that day.")
    st.html(f"""
    <section class="lead">
      <p>Most read on {LANGS[lang]} Wikipedia, {day:%d %B %Y}</p>
      <h2 class="{'long' if len(lead['title']) > 26 else ''}">{article_link(lead["title"])}</h2>
      <p class="facts">{lead["views"]:,} views in one day</p>
    </section>""")

spike_col, top_col = st.columns([5, 3], gap="large")
with spike_col:
    if len(day_spikes):
        rows = "".join(
            f'<li><span class="name">{article_link(r.title)}<sup>[{r.multiplier:,.0f}×]</sup></span>'
            f'<span class="shape">{curve(day_curve(r.title), "ridge", "#16181d", "#ffffff")}{hour_labels(day_curve(r.title))}</span>'
            f'<span class="num">{compact(r.views)}</span></li>'
            for r in day_spikes.head(12).itertuples()
        )
        st.html(f"""<h3>How the day unfolded</h3>
        <p class="note">The biggest spikes, hour by hour. [{lead["multiplier"]:,.0f}×] means {lead["multiplier"]:,.0f} times the usual views. Each curve is scaled to its own peak; point at it for exact numbers.</p>
        <ol class="ridges">{rows}</ol>
        <div class="ridge-hours"><span>00:00</span><span>12:00</span><span>24:00</span></div>""")
    else:
        st.html(f'<h3>How the day unfolded</h3><p class="note">{reason}</p>')
with top_col:
    biggest = day_top["views"].max()
    rows = "".join(
        f'<li><span class="rank">{r.rank}</span><span class="name">{article_link(r.title)}</span>'
        f'<span class="num">{compact(r.views)}</span><i style="width:{100 * r.views / biggest:.1f}%"></i></li>'
        for r in day_top.head(12).itertuples()
    )
    st.html(f"""<h3>Most read</h3>
    <p class="note">All views that day. Suspected bot traffic is left out.</p><ol class="top">{rows}</ol>""")

st.html("<h3>Before and after</h3><p class='note'>Did it fade in a day, or last? Pick any article from the lists above.</p>")
choices = pd.concat([day_spikes, day_top])["article"].drop_duplicates()
article = st.selectbox("Article", choices, key=f"article-{day:%Y%m%d}-{lang}")
history = mart("article_history")
history = history[(history["lang"] == lang) & (history["article"] == article)]
# Days under 100 views are not stored; show them as 0 instead of joining the line across them.
history = pd.DataFrame({"date": days}).merge(history[["date", "views"]], how="left").fillna({"views": 0})
st.altair_chart(line(history, alt.X("date:T", title=None, axis=alt.Axis(format="%d %b", grid=False, tickCount=7)), [
    alt.Tooltip("date:T", title="Day", format="%d %b %Y"), alt.Tooltip("views", title="Views", format=","),
]), width="stretch")

with st.expander("See the numbers as tables"):
    st.dataframe(day_spikes[["rank", "article", "views", "usual_views", "multiplier", "peak_hour"]], hide_index=True,
                 column_config={"multiplier": st.column_config.NumberColumn(format="%.1f×")})
    st.dataframe(day_top[["rank", "article", "views"]], hide_index=True)

st.caption("Updated daily from Wikimedia's public page-view files (CC0). "
           "[How it works](https://github.com/Medil11/Wikipedia)")
