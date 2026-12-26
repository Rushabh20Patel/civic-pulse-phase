"""Each measure is checked against a small hand-made set of complaints with a known answer."""
from datetime import date
from pathlib import Path

import pytest

from civicpulse import measures as m
from civicpulse.load import connect, load_file, load_targets
from civicpulse.pipeline import build
from test_rejects import row, write_csv

# LEAKAGE: 8 hours on the WORKING clock. NO WATER: 12 hours on the 24X7 clock.
TARGETS = "COMP_TYPE,TIME_ALLOWED_HRS,CLOCK\r\nLEAKAGE,8,WORKING\r\nNO WATER,12,24X7\r\n"

# 2 March 2026 is a Monday. Times are "dd-mm-yyyy hh:mm".
#
# id  type      zone  opened            closed            elapsed  on own clock   within?
# L1  LEAKAGE   4     Mon 02-03 10:00   Mon 02-03 14:00     4h       4.0 working    yes
# L2  LEAKAGE   4     Mon 02-03 16:00   Tue 03-03 11:00    19h       2.5 working    yes (nights do not count)
# L3  LEAKAGE   4     Mon 02-03 12:00   Wed 04-03 12:00    48h      15.0 working    no  (late)
# L4  LEAKAGE   4     Tue 03-03 10:00   still open          -         -             not closed
# L5  LEAKAGE   4     Wed 04-03 09:00   Wed 04-03 15:00     6h       5.0 working    yes (09:00-10:00 not working)
# L6  LEAKAGE   5     Mon 02-03 10:00   Mon 02-03 12:00     2h       2.0 working    yes
# N1  NO WATER  4     Mon 02-03 08:00   Mon 02-03 20:00    12h      12.0 24x7       yes (exactly on the limit)
# N2  NO WATER  4     Mon 02-03 08:00   Tue 03-03 08:00    24h      24.0 24x7       no  (late)
# B1  BILLING   4     Mon 02-03 10:00   Mon 02-03 11:00     -         -             left out of every measure
# F1  LEAKAGE   4     Fri 27-02 10:00   Fri 27-02 11:00     1h       1.0 working    yes (February)
ROWS = [
    row(COMP_NO="L1", REG_DT="02-03-2026 10:00", CLOSE_DT="02-03-2026 14:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 4"),
    row(COMP_NO="L2", REG_DT="02-03-2026 16:00", CLOSE_DT="03-03-2026 11:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 4"),
    row(COMP_NO="L3", REG_DT="02-03-2026 12:00", CLOSE_DT="04-03-2026 12:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 4"),
    row(COMP_NO="L4", REG_DT="03-03-2026 10:00", CLOSE_DT="", COMP_TYPE="LEAKAGE", ZONE="ZONE 4", STATUS="OPEN"),
    row(COMP_NO="L5", REG_DT="04-03-2026 09:00", CLOSE_DT="04-03-2026 15:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 4"),
    row(COMP_NO="L6", REG_DT="02-03-2026 10:00", CLOSE_DT="02-03-2026 12:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 5"),
    row(COMP_NO="N1", REG_DT="02-03-2026 08:00", CLOSE_DT="02-03-2026 20:00", COMP_TYPE="NO WATER", ZONE="ZONE 4"),
    row(COMP_NO="N2", REG_DT="02-03-2026 08:00", CLOSE_DT="03-03-2026 08:00", COMP_TYPE="NO WATER", ZONE="ZONE 4"),
    row(COMP_NO="B1", REG_DT="02-03-2026 10:00", CLOSE_DT="02-03-2026 11:00", COMP_TYPE="BILLING", ZONE="ZONE 4"),
    row(COMP_NO="F1", REG_DT="27-02-2026 10:00", CLOSE_DT="27-02-2026 11:00", COMP_TYPE="LEAKAGE", ZONE="ZONE 4"),
]
MARCH = dict(start=date(2026, 3, 1), end=date(2026, 3, 31))


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("m")
    con = connect(":memory:")
    load_file(con, write_csv(tmp / "KJSL_complaints_2026_03.csv", ROWS))
    (tmp / "KJSL_complaints_targets.csv").write_text(TARGETS, encoding="utf-8")
    load_targets(con, tmp / "KJSL_complaints_targets.csv")
    build(con)
    return con


def one(result):
    assert len(result) == 1
    return result[0]["value"]


def by(result, key):
    return {r[key]: r["value"] for r in result}


# ---- 1. volume ---------------------------------------------------------------------
def test_volume(con):
    assert one(m.volume(con, **MARCH)) == 8                       # billing and February left out
    assert one(m.volume(con, start=date(2026, 2, 1), end=date(2026, 2, 28))) == 1
    assert one(m.volume(con, category="LEAKAGE", zone="ZONE 4", **MARCH)) == 5
    assert by(m.volume(con, group_by=["category"], **MARCH), "category") == {"LEAKAGE": 6, "NO WATER": 2}


# ---- 2. median time to close -------------------------------------------------------
def test_median_hours_to_close(con):
    # closed leakage in zone 4: 4, 6, 19, 48 hours -> (6 + 19) / 2
    assert one(m.median_hours_to_close(con, category="LEAKAGE", zone="ZONE 4", **MARCH)) == pytest.approx(12.5)
    # all closed in March: 2, 4, 6, 12, 19, 24, 48 -> middle value 12
    assert one(m.median_hours_to_close(con, **MARCH)) == pytest.approx(12.0)


# ---- 3. 90th percentile time to close ----------------------------------------------
def test_p90_hours_to_close(con):
    # 4, 6, 19, 48: position 0.9 * 3 = 2.7 -> 19 + 0.7 * (48 - 19)
    assert one(m.p90_hours_to_close(con, category="LEAKAGE", zone="ZONE 4", **MARCH)) == pytest.approx(39.3)
    # 2, 4, 6, 12, 19, 24, 48: position 0.9 * 6 = 5.4 -> 24 + 0.4 * (48 - 24)
    assert one(m.p90_hours_to_close(con, **MARCH)) == pytest.approx(33.6)


def test_a_group_with_nothing_closed_gives_none(con):
    assert one(m.median_hours_to_close(con, category="METER FAULT", **MARCH)) is None


# ---- 4. open backlog ---------------------------------------------------------------
def test_open_backlog(con):
    # end of Tue 03-03: L3 (closes Wed) and L4 (never) are open; L2 closed that day
    assert one(m.open_backlog(con, date(2026, 3, 3), category="LEAKAGE", zone="ZONE 4")) == 2
    # end of Wed 04-03: only L4 is open
    assert one(m.open_backlog(con, date(2026, 3, 4), category="LEAKAGE", zone="ZONE 4")) == 1
    # end of Mon 02-03, everything: L2, L3, N2 still open (L4 and L5 not yet registered)
    assert one(m.open_backlog(con, date(2026, 3, 2))) == 3


# ---- 5. share closed within the time allowed ---------------------------------------
def test_share_closed_within_time(con):
    # leakage zone 4: L1, L2, L5 within; L3 late; L4 still open -> 3 of 5
    assert one(m.share_closed_within_time(con, category="LEAKAGE", zone="ZONE 4", **MARCH)) == pytest.approx(0.6)
    # everything in March: L1, L2, L5, L6, N1 within of 8 registered
    assert one(m.share_closed_within_time(con, **MARCH)) == pytest.approx(5 / 8)
    got = by(m.share_closed_within_time(con, group_by=["category"], **MARCH), "category")
    assert got == {"LEAKAGE": pytest.approx(4 / 6), "NO WATER": pytest.approx(0.5)}


def test_working_hours_are_used_for_the_working_clock(con):
    # L2 took 19 elapsed hours but only 2.5 working hours, so it is within the 8 hours allowed
    assert one(m.share_closed_within_time(con, category="LEAKAGE", zone="ZONE 4",
                                          start=date(2026, 3, 2), end=date(2026, 3, 2))) == pytest.approx(2 / 3)


def test_a_bad_group_name_is_refused(con):
    with pytest.raises(ValueError):
        m.volume(con, group_by=["customer"])


# ---- one place only ----------------------------------------------------------------
def test_daily_table_agrees_with_the_measures(con):
    daily_registered = con.execute("SELECT sum(registered_count) FROM daily_complaint_summary").fetchone()[0]
    assert daily_registered == one(m.volume(con))
    last = con.execute("SELECT max(summary_date) FROM daily_complaint_summary").fetchone()[0]
    daily_open = con.execute("SELECT sum(open_end_of_day) FROM daily_complaint_summary WHERE summary_date = ?", [last]).fetchone()[0]
    assert daily_open == one(m.open_backlog(con, last))


def test_no_other_file_calculates_the_percentile_measures():
    root = Path(__file__).resolve().parents[1]
    others = [p for p in list((root / "src").rglob("*.py")) + list((root / "sql").glob("*.sql"))
              if p.name != "measures.py"]
    for p in others:
        text = p.read_text(encoding="utf-8").lower()
        assert "median(" not in text and "quantile" not in text and "percentile" not in text, p.name


# ---- filters and trends used by the dashboard --------------------------------------
def test_filters_accept_several_categories_and_zones(con):
    assert one(m.volume(con, zone=["ZONE 4", "ZONE 5"], **MARCH)) == 8
    assert one(m.volume(con, zone=["ZONE 5"], **MARCH)) == 1
    assert one(m.volume(con, category=["LEAKAGE", "NO WATER"], **MARCH)) == 8
    assert one(m.volume(con, category=[], zone=[], **MARCH)) == 8        # empty list = all


def test_volume_by_day_and_by_month(con):
    days = by(m.volume(con, group_by=["day"], **MARCH), "day")
    assert days == {date(2026, 3, 2): 6, date(2026, 3, 3): 1, date(2026, 3, 4): 1}
    months = by(m.volume(con, group_by=["month"]), "month")
    assert months == {date(2026, 2, 1): 1, date(2026, 3, 1): 8}
    weeks = by(m.volume(con, group_by=["week"]), "week")                 # weeks start on Monday
    assert weeks == {date(2026, 2, 23): 1, date(2026, 3, 2): 8}


def test_backlog_series_matches_the_single_day_measure(con):
    series = m.open_backlog_series(con, date(2026, 3, 2), date(2026, 3, 5), category="LEAKAGE", zone="ZONE 4")
    assert [r["value"] for r in series] == [2, 2, 1, 1]
    for r in series:
        assert r["value"] == one(m.open_backlog(con, r["day"], category="LEAKAGE", zone="ZONE 4"))
    assert [r["day"] for r in series] == [date(2026, 3, d) for d in (2, 3, 4, 5)]
    # a quiet day still appears, with zero
    assert [r["value"] for r in m.open_backlog_series(con, date(2026, 3, 5), date(2026, 3, 6), zone="ZONE 5")] == [0, 0]