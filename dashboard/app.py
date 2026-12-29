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


def point_labels(labels: list) -> str:
    """One invisible strip per point of a curve that shows its exact number on hover or tap."""
    return '<span class="strips">' + "".join(
        f'<span{" class=end" if 2 * i >= len(labels) else ""}><b>{text}</b></span>' for i, text in enumerate(labels)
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

name_col, controls = st.columns([3, 5], vertical_alignment="bottom")
name_col.html("""<h1 class="wordmark">Wikipedia trends</h1>
<p class="tagline">The articles that jumped furthest above their usual number of readers</p>""")

# Everything that differs between days, months and years. The page below is the same for all three.
VIEWS = {
    "Day": {"key": "day", "label": "Day (UTC)", "format": "%d %B %Y", "unit": "in one day"},
    "Month": {"key": "month", "label": "Month", "format": "%B %Y", "unit": "in the month"},
    "Year": {"key": "year", "label": "Year", "format": "%Y", "unit": "in the year"},
}


def move(key: str, dates: list, step: int) -> None:
    st.session_state[key] = dates[dates.index(st.session_state[key]) + step]


# Bound to the address bar, so any view can be bookmarked or shared.
with controls.container(horizontal=True, vertical_alignment="bottom", horizontal_alignment="right"):
    by = st.segmented_control("Show by", list(VIEWS), default="Day", required=True, key="by", bind="query-params")
    lang = st.selectbox("Wikipedia", list(LANGS), format_func=LANGS.get, key="wiki", bind="query-params", width=140)
    view = VIEWS[by]
    if by == "Day":
        top, spikes = mart("top_articles"), mart("spikes").assign(is_minimum=False)
    else:
        top, spikes = (df[df["period"] == view["key"]] for df in (mart("period_top"), mart("period_spikes")))
    dates = sorted(top["date"].unique(), reverse=True)
    date = st.selectbox(view["label"], dates, format_func=lambda d: f"{d:{view['format']}}", key=view["key"],
                        bind="query-params", width=180)
    steps = st.container(horizontal=True, width="content")  # keeps the two buttons on one line on phones
    steps.button("Earlier", icon=":material/chevron_left:", on_click=move, args=[view["key"], dates, 1], disabled=date == dates[-1])
    steps.button("Later", icon=":material/chevron_right:", icon_position="right", on_click=move, args=[view["key"], dates, -1],
                 disabled=date == dates[0])

spikes = spikes[(spikes["date"] == date) & (spikes["lang"] == lang)]
top = top[(top["date"] == date) & (top["lang"] == lang)]
name = f"{date:{view['format']}}"

if by == "Day":
    curves = mart("spike_hours")
    curves = curves[(curves["date"] == date) & (curves["lang"] == lang)]
    ticks = ["00:00 UTC", "06:00", "12:00", "18:00", "24:00"]
else:
    curves = mart("period_curves")
    curves = curves[(curves["period"] == view["key"]) & (curves["date"] == date) & (curves["lang"] == lang)]
    months = sorted(pd.to_datetime(curves["month"].unique()))
    ticks = [f"{m:%b %Y}" for m in (months[0], months[len(months) // 2], months[-1])] if months else []
    if by == "Year" and months and months[-1].month < 12:
        name += f", up to {months[-1]:%B}"


def series(title: str) -> tuple[list, list]:
    """The values behind one article's curve, and a label for each."""
    points = curves[curves["title"] == title]
    if by == "Day":
        values = points.set_index("hour")["views"].reindex(range(24), fill_value=0).tolist()
        return values, [f"{v:,} views, {h:02d}:00 to {h + 1:02d}:00" for h, v in enumerate(values)]
    return points["views"].tolist(), [
        f"{'Under ' if p.under_floor else ''}{p.views:,} views in {p.month:%B %Y}" for p in points.itertuples()
    ]


reasons = mart("reasons")
reasons = reasons[(reasons["period"] == view["key"]) & (reasons["date"] == date) & (reasons["lang"] == lang)]
reasons = reasons.dropna(subset="reason").set_index("title")["reason"].to_dict()


def times(row) -> str:
    # Months only list the top 1000 articles, so the usual level can be a ceiling and the multiple a minimum.
    return f"{'≥' if row.is_minimum else ''}{row.multiplier:,.0f}×"


# Lead story: the biggest jump or, without one, the most read article.
if len(spikes):
    lead = next(spikes.itertuples())
    values, labels = series(lead.title)
    peak = max(range(len(values)), key=values.__getitem__)
    share = 100 * peak / (len(values) - 1) if len(values) > 1 else 0
    side, offset = ("right", 100 - share) if share > 60 else ("left", share)
    usual = (f"at least {lead.multiplier:,.0f} times its usual level" if lead.is_minimum
             else f"{lead.multiplier:,.0f} times its usual {lead.usual_views:,}")
    st.html(f"""
    <section class="lead">
      <p>Biggest jump on {LANGS[lang]} Wikipedia, {name}</p>
      <h2 class="{'long' if len(lead.title) > 26 else ''}">{article_link(lead.title)}<sup>[{times(lead)}]</sup></h2>
      <p class="facts">{lead.views:,} views {view["unit"]}, {usual}</p>
      {f'<p class="why">From the article: <bdi>“{escape(reasons[lead.title])}”</bdi></p>' if lead.title in reasons else ""}
      <div class="plot">
        <span class="peak {side}" style="{side}:{offset:.1f}%">{labels[peak]}</span>
        {curve(values, "big", "#ffffff", "#5f7ce6")}{point_labels(labels)}
      </div>
      <div class="ticks">{"".join(f"<span>{t}</span>" for t in ticks)}</div>
    </section>""")
else:
    lead = next(top.itertuples())
    first = mart("spikes")["date"].min()
    reason = (f"Jumps start on {first:%d %B %Y}, once a week of data has set each article's usual level."
              if by == "Day" and date < first else "Nothing jumped far enough above its usual level here.")
    st.html(f"""
    <section class="lead">
      <p>Most read on {LANGS[lang]} Wikipedia, {name}</p>
      <h2 class="{'long' if len(lead.title) > 26 else ''}">{article_link(lead.title)}</h2>
      <p class="facts">{lead.views:,} views {view["unit"]}</p>
    </section>""")

USUAL = {
    "Day": "Usual is the median of up to 28 earlier days.",
    "Month": "Usual is the median of the 12 months before.",
    "Year": "Usual is the same months of the year before.",
}[by]
spike_col, top_col = st.columns([5, 3], gap="large")
with spike_col:
    heading = "The year leading up to it" if by == "Month" else f"How the {by.lower()} unfolded"
    if len(spikes):
        rows = ""
        for r in spikes.head(12).itertuples():
            values, labels = series(r.title)
            rows += (
                f'<li><span class="name">{article_link(r.title)}<sup>[{times(r)}]</sup></span>'
                f'<span class="shape">{curve(values, "ridge", "#16181d", "#ffffff")}{point_labels(labels)}</span>'
                f'<span class="num">{compact(r.views)}</span></li>'
            )
        st.html(f"""<h3>{heading}</h3><p class="note">The biggest jumps. [{times(lead)}] means {"at least " if lead.is_minimum else ""}{lead.multiplier:,.0f} times the usual views.
        {USUAL} Each curve is scaled to its own peak; point at it for exact numbers.</p>
        <ol class="ridges">{rows}</ol>
        <div class="ridge-ticks"><span>{ticks[0].removesuffix(" UTC")}</span><span>{ticks[-1]}</span></div>""")
        quotes = "".join(
            f"<li>{article_link(t)}<p><bdi>“{escape(reasons[t])}”</bdi></p></li>"
            for t in spikes["title"] if t in reasons and t != lead.title
        )
        if quotes:
            when = "that day or just before" if by == "Day" else f"{name}" if by == "Month" else "its busiest month"
            st.html(f"""<h3>What was happening</h3>
            <p class="note">What each Wikipedia article says about {when}. It may explain the jump.</p>
            <ul class="whys">{quotes}</ul>""")
    else:
        st.html(f'<h3>{heading}</h3><p class="note">{reason}</p>')
with top_col:
    biggest = top["views"].max()
    total = "Adds up the months an article was in the top 1000." if by == "Year" else f"All views {view['unit']}."
    rows = "".join(
        f'<li><span class="rank">{r.rank}</span><span class="name">{article_link(r.title)}</span>'
        f'<span class="num">{compact(r.views)}</span><i style="width:{100 * r.views / biggest:.1f}%"></i></li>'
        for r in top.head(12).itertuples()
    )
    st.html(f"""<h3>Most read</h3>
    <p class="note">{total} Suspected bot traffic is left out.</p><ol class="top">{rows}</ol>""")

if by == "Day":
    st.html("<h3>Before and after</h3><p class='note'>Did it fade in a day, or last? Pick any article from the lists above.</p>")
    article = st.selectbox("Article", pd.concat([spikes, top])["article"].drop_duplicates(), key=f"article-{date:%Y%m%d}-{lang}")
    history = mart("article_history")
    history = history[(history["lang"] == lang) & (history["article"] == article)]
    # Days under 100 views are not stored; show them as 0 instead of joining the line across them.
    history = pd.DataFrame({"date": dates}).merge(history[["date", "views"]], how="left").fillna({"views": 0})
    st.altair_chart(line(history, alt.X("date:T", title=None, axis=alt.Axis(format="%d %b", grid=False, tickCount=7)), [
        alt.Tooltip("date:T", title="Day", format="%d %b %Y"), alt.Tooltip("views", title="Views", format=","),
    ]), width="stretch")

with st.expander("See the numbers as tables"):
    st.dataframe(spikes[["rank", "article", "views", "usual_views", "multiplier", "is_minimum"]], hide_index=True,
                 column_config={"multiplier": st.column_config.NumberColumn(format="%.1f×"),
                                "is_minimum": st.column_config.CheckboxColumn("at least")})
    st.dataframe(top[["rank", "article", "views"]], hide_index=True)

st.caption("Updated daily from Wikimedia's public page-view data (CC0). "
           "Quotes from Wikipedia ([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)). "
           "[How it works](https://github.com/Medil11/Wikipedia)")
