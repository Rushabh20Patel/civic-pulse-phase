"""The fact, dimension and daily tables are built from documented SQL files in sql/."""
from pathlib import Path

import pytest

from civicpulse.load import connect, load_file, load_targets
from civicpulse.pipeline import BUILD_ORDER, SQL_DIR, build
from test_rejects import row, write_csv

TARGETS = ("COMP_TYPE,TIME_ALLOWED_HRS,CLOCK\r\nLEAKAGE,24,WORKING\r\nNO WATER,12,24X7\r\n")


@pytest.fixture
def con(tmp_path):
    con = connect(":memory:")
    month = write_csv(tmp_path / "KJSL_complaints_2026_03.csv", [
        row(COMP_NO="K1"),                                              # clean row
        row(COMP_NO="K2", ZONE="Z-04", COMP_TYPE="Leak"),               # spellings to standardise
        row(COMP_NO="K3", ZONE="", COMP_TYPE="No supply", CLOSE_DT="", STATUS="open"),
        row(COMP_NO="K4", COMP_TYPE="BILLING"),                         # billing: flagged, not measured
    ])
    targets = tmp_path / "KJSL_complaints_targets.csv"
    targets.write_text(TARGETS, encoding="utf-8")
    load_file(con, month)
    load_targets(con, targets)
    build(con)
    return con


def q(con, sql):
    return con.execute(sql).fetchall()


def test_one_sql_file_per_table_with_a_header_comment():
    files = sorted(p.stem for p in Path(SQL_DIR).glob("*.sql"))
    assert files == sorted(BUILD_ORDER)               # no file missing from the pipeline, none extra
    for name in files:
        head = (Path(SQL_DIR) / f"{name}.sql").read_text(encoding="utf-8").split("CREATE", 1)[0]
        assert f"-- Table: {name}" in head
        assert "-- Holds:" in head and "-- Grain:" in head


def test_all_tables_are_created(con):
    for name in BUILD_ORDER:
        assert q(con, f"SELECT count(*) FROM {name}")[0][0] > 0, name


def test_fact_has_one_row_per_loaded_complaint_and_no_personal_data(con):
    assert q(con, "SELECT count(*) FROM fact_complaints") == q(con, "SELECT count(*) FROM stg_complaints")
    cols = {c[0] for c in q(con, "DESCRIBE fact_complaints")}
    assert not cols & {"consumer", "mobile"}


def test_spellings_are_standardised_and_corrections_are_named(con):
    got = {r[0]: r[1:] for r in q(con, """
        SELECT comp_no, c.category_name, z.zone_name, corrections
        FROM fact_complaints f JOIN dim_category c USING (category_key) JOIN dim_zone z USING (zone_key)""")}
    assert got["K1"] == ("LEAKAGE", "ZONE 4", "")
    assert got["K2"][:2] == ("LEAKAGE", "ZONE 4")
    assert "ZONE_STANDARDISED" in got["K2"][2] and "COMP_TYPE_STANDARDISED" in got["K2"][2]
    assert got["K3"][:2] == ("NO WATER", "UNALLOCATED")
    assert "ZONE_BLANK_TO_UNALLOCATED" in got["K3"][2]


def test_billing_is_flagged_and_left_out_of_the_daily_table(con):
    assert q(con, "SELECT is_billing FROM fact_complaints WHERE comp_no = 'K4'") == [(True,)]
    assert q(con, "SELECT sum(registered_count) FROM daily_complaint_summary")[0][0] == 3


def test_daily_open_count_matches_the_fact_table(con):
    last_open = q(con, """SELECT sum(open_end_of_day) FROM daily_complaint_summary
                          WHERE summary_date = (SELECT max(summary_date) FROM daily_complaint_summary)""")[0][0]
    open_now = q(con, "SELECT count(*) FROM fact_complaints WHERE NOT is_billing AND close_date_key IS NULL")[0][0]
    assert last_open == open_now == 1


def test_time_allowed_comes_from_the_targets_file(con):
    assert q(con, "SELECT time_allowed_hours, clock_type FROM dim_category WHERE category_name = 'NO WATER'") == [(12.0, "24X7")]


def test_building_twice_gives_the_same_tables(con):
    before = [q(con, f"SELECT count(*) FROM {t}")[0][0] for t in BUILD_ORDER]
    build(con)
    assert before == [q(con, f"SELECT count(*) FROM {t}")[0][0] for t in BUILD_ORDER]


def test_unknown_spelling_stops_the_build(tmp_path):
    con = connect(":memory:")
    load_file(con, write_csv(tmp_path / "KJSL_complaints_2026_03.csv", [row(COMP_TYPE="Pothole")]))
    (tmp_path / "t.csv").write_text(TARGETS, encoding="utf-8")
    load_targets(con, tmp_path / "t.csv")
    with pytest.raises(ValueError, match="unknown category or zone"):
        build(con)
