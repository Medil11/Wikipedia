"""Open the dashboard on the committed marts, in every language, with and without spikes."""
import pytest

from wiki_trends.ingest import LANGS, ROOT

pd = pytest.importorskip("pandas")
testing = pytest.importorskip("streamlit.testing.v1")


@pytest.mark.parametrize("pick_day", [min, max])
def test_dashboard_renders(pick_day):
    day = pd.Timestamp(pick_day(pd.read_parquet(ROOT / "data" / "marts" / "top_articles.parquet")["date"]))
    app = testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    for lang in LANGS:
        app.selectbox[0].set_value(day)
        app.selectbox[1].set_value(lang)
        app.run()
        assert not app.exception
        assert app.selectbox[2].options
