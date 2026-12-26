"""The dashboard opens, shows the three filters, and the table and charts follow the filters."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from civicpulse.dashboard_data import export
from civicpulse.load import connect, load_file, load_targets
from civicpulse.pipeline import build
from test_measures import ROWS, TARGETS
from test_rejects import write_csv

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("dash")
    con = connect(":memory:")
    load_file(con, write_csv(tmp / "KJSL_complaints_2026_03.csv", ROWS))
    (tmp / "t.csv").write_text(TARGETS, encoding="utf-8")
    load_targets(con, tmp / "t.csv")
    build(con)
    export(con, tmp / "app_data")
    return str(tmp / "app_data")


@pytest.fixture
def app(data_dir, monkeypatch):
    monkeypatch.setenv("CIVICPULSE_DATA_DIR", data_dir)
    return AppTest.from_file(APP, default_timeout=60).run()


def metrics(at):
    return {x.label: x.value for x in at.metric}


def test_dashboard_opens_with_the_three_filters(app):
    assert not app.exception
    assert [w.label for w in app.sidebar.date_input] == ["Registered between"]
    assert [w.label for w in app.sidebar.multiselect] == ["Complaint type", "Area (zone)"]


def test_headline_numbers_come_from_the_measures(app):
    got = metrics(app)
    assert got["Complaints registered"] == "9"            # 8 in March + 1 in February, billing left out
    assert got["Closed within time allowed"] == "66.7%"   # 6 of 9


def test_changing_the_category_filter_updates_table_and_charts(app):
    assert app.dataframe[0].value["Complaints"].sum() == 9
    app.sidebar.multiselect(key="categories").set_value(["NO WATER"]).run()
    assert not app.exception
    assert metrics(app)["Complaints registered"] == "2"
    assert app.dataframe[0].value["Complaints"].sum() == 2
    assert len([e for e in app.main if e.type == "vega_lite_chart"]) == 2


def test_changing_the_area_filter_updates_the_ranked_table(app):
    app.sidebar.multiselect(key="areas").set_value(["ZONE 5"]).run()
    table = app.dataframe[0].value
    assert list(table["Zone"]) == ["ZONE 5"]
    assert metrics(app)["Complaints registered"] == "1"


def test_changing_the_dates_updates_the_numbers(app):
    from datetime import date
    # the data runs from 27 Feb to 4 Mar; March alone has 8 complaints, 3 to 4 March has 2
    app.sidebar.date_input(key="dates").set_value((date(2026, 3, 1), date(2026, 3, 4))).run()
    assert metrics(app)["Complaints registered"] == "8"
    app.sidebar.date_input(key="dates").set_value((date(2026, 3, 3), date(2026, 3, 4))).run()
    assert metrics(app)["Complaints registered"] == "2"
    assert app.dataframe[0].value["Complaints"].sum() == 2


def test_zones_are_ranked_worst_first(app):
    table = app.dataframe[0].value
    shares = table["Closed within time (%)"].dropna().tolist()
    assert shares == sorted(shares)
    assert table["Rank"].tolist() == list(range(1, len(table) + 1))


def test_the_published_data_holds_no_personal_columns():
    import duckdb
    for f in (Path(APP).parent / "app_data").glob("*.parquet"):
        cols = {r[0].lower() for r in duckdb.connect().execute(f"DESCRIBE SELECT * FROM read_parquet('{f.as_posix()}')").fetchall()}
        assert not cols & {"consumer", "mobile", "comp_no", "locality", "name", "phone"}, f.name
