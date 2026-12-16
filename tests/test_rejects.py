import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from civicpulse.load import REASON_CODES, SOURCE_COLUMNS, connect, load_file  # noqa: E402

GOOD = ["KJ100001", "14-03-2026 08:12", "15-03-2026 17:40", "LEAKAGE", "ZONE 4",
        "CLOSED", "APP", "Test Name", "9999999999", "MAIN ROAD", ""]


def row(**changes):
    r = dict(zip(SOURCE_COLUMNS, GOOD))
    r.update(changes)
    return [r[c] for c in SOURCE_COLUMNS]


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(SOURCE_COLUMNS)
        w.writerows(rows)
    return path


@pytest.fixture
def con():
    return connect(":memory:")


def count(con, table):
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_empty_date_row_goes_to_rejects_with_reason_and_file(con, tmp_path):
    f = write_csv(tmp_path / "KJSL_complaints_test.csv", [
        row(),
        row(COMP_NO="KJ100002", REG_DT=""),          # the known bad row
    ])
    load_file(con, f)
    code, file = con.execute(
        "SELECT reason_code, source_file FROM rejected_complaints WHERE comp_no = 'KJ100002'"
    ).fetchone()
    assert code == "INVALID_REG_DT"
    assert file == "KJSL_complaints_test.csv"


def test_each_reason_code_is_triggered(con, tmp_path):
    f = write_csv(tmp_path / "m.csv", [
        row(COMP_NO=""),                                         # MISSING_COMP_NO
        row(COMP_NO="A1", REG_DT="not a date"),                  # INVALID_REG_DT
        row(COMP_NO="A2", CLOSE_DT="31/02/26 10:00 AM"),         # INVALID_CLOSE_DT
        row(COMP_NO="A3", CLOSE_DT="13-03-2026 08:00"),          # CLOSE_BEFORE_REG
        row(COMP_NO="A4", COMP_TYPE=""),                         # MISSING_COMP_TYPE
        row(COMP_NO="A5", COMP_TYPE="TEST"),                     # TEST_ROW
        row(COMP_NO="A6", STATUS="maybe"),                       # INVALID_STATUS
        row(COMP_NO="A7"), row(COMP_NO="A7"),                    # DUPLICATE_COMP_NO (2nd)
    ])
    load_file(con, f)
    got = dict(con.execute("SELECT comp_no, reason_code FROM rejected_complaints").fetchall())
    assert got == {"": "MISSING_COMP_NO", "A1": "INVALID_REG_DT", "A2": "INVALID_CLOSE_DT",
                   "A3": "CLOSE_BEFORE_REG", "A4": "MISSING_COMP_TYPE", "A5": "TEST_ROW",
                   "A6": "INVALID_STATUS", "A7": "DUPLICATE_COMP_NO"}
    assert set(got.values()) | {"MALFORMED_ROW"} == set(REASON_CODES)


def test_malformed_row_is_set_aside_not_dropped(con, tmp_path):
    f = tmp_path / "m.csv"
    f.write_text(",".join(SOURCE_COLUMNS) + "\nKJ1,14-03-2026 08:12,short\n", encoding="utf-8")
    s = load_file(con, f)
    assert s["rows_set_aside"] == 1
    assert con.execute("SELECT reason_code FROM rejected_complaints").fetchone()[0] == "MALFORMED_ROW"


def test_raw_equals_loaded_plus_rejects(con, tmp_path):
    rows = [row(COMP_NO=f"G{i}") for i in range(5)] + [row(COMP_NO="B1", REG_DT=""), row(COMP_NO="B2", STATUS="x")]
    s = load_file(con, write_csv(tmp_path / "m.csv", rows))
    assert count(con, "raw_complaints") == 7
    assert count(con, "raw_complaints") == count(con, "fact_complaints") + count(con, "rejected_complaints")
    assert s["rows_read"] == 7 and s["balanced"]


def test_rejected_row_is_not_corrected(con, tmp_path):
    load_file(con, write_csv(tmp_path / "m.csv", [row(COMP_NO="B1", REG_DT="", ZONE="Z-04", STATUS="open ", COMP_TYPE="TEST")]))
    r = con.execute("SELECT reg_dt, zone, status, comp_type FROM rejected_complaints").fetchone()
    assert r == ("", "Z-04", "open ", "TEST")        # exactly as received


def test_rejects_hold_no_personal_data(con, tmp_path):
    load_file(con, write_csv(tmp_path / "m.csv", [row(COMP_NO="B1", REG_DT="")]))
    cols = {c[0] for c in con.execute("DESCRIBE rejected_complaints").fetchall()}
    assert not cols & {"consumer", "mobile", "locality"}
    dump = str(con.execute("SELECT * FROM rejected_complaints").fetchall())
    assert "Test Name" not in dump and "9999999999" not in dump


def test_loading_a_month_twice_changes_nothing(con, tmp_path):
    f = write_csv(tmp_path / "m.csv", [row(), row(COMP_NO="B1", REG_DT="")])
    load_file(con, f)
    before = [count(con, t) for t in ("raw_complaints", "fact_complaints", "rejected_complaints")]
    load_file(con, f)
    after = [count(con, t) for t in ("raw_complaints", "fact_complaints", "rejected_complaints")]
    assert before == after == [2, 1, 1]
