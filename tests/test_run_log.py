"""One load writes exactly one run log entry with rows read, loaded and set aside (BRD R3)."""
from civicpulse.load import connect, load_file
from test_repeat_load import make_month


def test_run_log_entry_after_one_load(tmp_path):
    con = connect(":memory:")
    load_file(con, make_month(tmp_path / "KJSL_complaints_2026_03.csv"))

    rows = con.execute(
        "SELECT source_file, rows_read, rows_loaded, rows_set_aside, balanced, status, seconds_taken "
        "FROM pipeline_run_log"
    ).fetchall()
    print("\nrun log:", rows)

    assert len(rows) == 1
    file, read, loaded, aside, balanced, status, seconds = rows[0]
    assert file == "KJSL_complaints_2026_03.csv"
    assert (read, loaded, aside) == (8, 5, 3)
    assert read == loaded + aside
    assert balanced and status == "SUCCESS" and seconds >= 0
