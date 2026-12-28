"""Open the dashboard on real marts (local, else published), in every language, on the first and last day."""
import pytest

from wiki_trends.ingest import LANGS, ROOT

pd = pytest.importorskip("pandas")
testing = pytest.importorskip("streamlit.testing.v1")


@pytest.mark.parametrize("pick_day", [min, max])
def test_dashboard_renders(pick_day):
    app = testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    day = pick_day(pd.to_datetime(app.selectbox(key="day").options, format="%d %B %Y"))
    for lang in LANGS:
        app.selectbox(key="day").set_value(day)
        app.selectbox(key="wiki").set_value(lang)
        app.run()
        assert not app.exception
        assert app.selectbox[2].options


def test_earlier_and_later_buttons():
    app = testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    earlier, later = app.button
    newest = app.session_state["day"]
    assert later.disabled
    earlier.click().run()
    assert app.session_state["day"] == newest - pd.Timedelta(days=1)
    app.button[1].click().run()
    assert app.session_state["day"] == newest


def test_month_and_year_views():
    app = testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    for view, key in (("Month", "month"), ("Year", "year")):
        app.button_group(key="by").set_value(view).run()
        for lang in LANGS:
            app.selectbox(key="wiki").set_value(lang).run()
            assert not app.exception
        for _ in app.selectbox(key=key).options[1:]:
            assert not app.button[0].disabled
            app.button[0].click().run()
            assert not app.exception
        assert app.button[0].disabled
