"""Months can be loaded in any order and no complaint ends up twice (BRD R1, R2)."""
import glob
import itertools
import random
from pathlib import Path

import pytest

from civicpulse.load import connect, load_file
from test_repeat_load import make_month  # noqa: F401  (also used for the row layout)
from test_rejects import row, write_csv


def state(con):
    fact = con.execute("SELECT comp_no, source_file, source_row FROM fact_complaints ORDER BY 1,2,3").fetchall()
    rej = con.execute("SELECT source_file, source_row, reason_code FROM rejected_complaints ORDER BY 1,2").fetchall()
    return fact, rej


def no_duplicates(con):
    return con.execute(
        "SELECT count(*) FROM (SELECT comp_no FROM fact_complaints GROUP BY 1 HAVING count(*) > 1)"
    ).fetchone()[0] == 0


def test_same_complaint_in_two_months_gives_same_result_in_any_order(tmp_path):
    jan = write_csv(tmp_path / "KJSL_complaints_2026_01.csv", [row(COMP_NO="A1"), row(COMP_NO="A2")])
    feb = write_csv(tmp_path / "KJSL_complaints_2026_02.csv", [row(COMP_NO="A2"), row(COMP_NO="A3")])
    results = []
    for order in itertools.permutations([jan, feb]):
        con = connect(":memory:")
        for f in order:
            load_file(con, f)
        assert no_duplicates(con)
        results.append(state(con))
    assert results[0] == results[1]
    # the earlier month keeps A2; February's copy is set aside
    assert ("KJSL_complaints_2026_02.csv", 2, "DUPLICATE_COMP_NO") in results[0][1]


def test_run_log_stays_balanced_after_a_later_file_loses_a_row(tmp_path):
    jan = write_csv(tmp_path / "KJSL_complaints_2026_01.csv", [row(COMP_NO="A1")])
    feb = write_csv(tmp_path / "KJSL_complaints_2026_02.csv", [row(COMP_NO="A1"), row(COMP_NO="A2")])
    con = connect(":memory:")
    load_file(con, feb)
    load_file(con, jan)   # February was loaded first, so it must give A1 up
    for f, read, loaded, aside in con.execute(
            "SELECT source_file, rows_read, rows_loaded, rows_set_aside FROM pipeline_run_log").fetchall():
        assert read == loaded + aside, f


FILES = sorted(glob.glob("data/raw/KJSL_complaints_20*.csv"))


@pytest.mark.skipif(len(FILES) != 12, reason="needs all 12 real files in data/raw (not committed)")
def test_all_twelve_months_any_order():
    orders = [FILES, FILES[::-1]]
    shuffled = FILES[:]
    random.Random(7).shuffle(shuffled)
    orders.append(shuffled)
    results = []
    for order in orders:
        con = connect(":memory:")
        for f in order:
            load_file(con, f)
        raw = con.execute("SELECT count(*) FROM raw_complaints").fetchone()[0]
        loaded = con.execute("SELECT count(*) FROM fact_complaints").fetchone()[0]
        aside = con.execute("SELECT count(*) FROM rejected_complaints").fetchone()[0]
        print(f"\nraw {raw} = loaded {loaded} + set aside {aside}")
        assert raw == 31845 and raw == loaded + aside
        assert no_duplicates(con)
        results.append(state(con))
    assert results[0] == results[1] == results[2]
