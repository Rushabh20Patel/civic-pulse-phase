"""Loading the same month twice must leave every row count unchanged (BRD R2)."""
import csv
from pathlib import Path

import pytest

from civicpulse.load import SOURCE_COLUMNS, connect, load_file

TABLES = ("raw_complaints", "fact_complaints", "rejected_complaints")


def counts(con):
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}


def make_month(path):
    """Five good rows, one empty date, one duplicate number, one TEST row."""
    good = ["KJ{n}", "14-03-2026 08:12", "15-03-2026 17:40", "LEAKAGE", "ZONE 4",
            "CLOSED", "APP", "name", "phone", "MAIN ROAD", ""]
    rows = [[c.format(n=100 + i) for c in good] for i in range(5)]
    rows.append(["KJ200", ""] + good[2:])                       # empty date
    rows.append(["KJ100"] + good[1:])                           # duplicate of KJ100
    rows.append(["KJ300", good[1], good[2], "TEST"] + good[4:])  # TEST row
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(SOURCE_COLUMNS)
        w.writerows(rows)
    return path


def test_loading_the_same_month_twice_gives_identical_counts(tmp_path):
    con = connect(":memory:")
    month = make_month(tmp_path / "KJSL_complaints_2026_03.csv")

    load_file(con, month)
    first = counts(con)
    load_file(con, month)
    second = counts(con)

    print(f"\nafter first load : {first}")
    print(f"after second load: {second}")
    assert first == second
    assert first == {"raw_complaints": 8, "fact_complaints": 5, "rejected_complaints": 3}


REAL = Path("data/raw/KJSL_complaints_2026_03.csv")


@pytest.mark.skipif(not REAL.exists(), reason="real file not in data/raw (it is not committed)")
def test_real_month_twice():
    con = connect(":memory:")
    load_file(con, REAL)
    first = counts(con)
    load_file(con, REAL)
    print(f"\nreal month: {first} -> {counts(con)}")
    assert counts(con) == first
