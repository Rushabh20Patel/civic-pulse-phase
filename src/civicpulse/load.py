"""Load one monthly complaints file into DuckDB.

Every row read ends up in exactly one place:
  - stg_complaints      (it passed every check), or
  - rejected_complaints  (it failed a check; set aside with a reason code).
Nothing is dropped, and nothing is corrected on the way to rejects.
The raw row, including personal data, is always kept in raw_complaints.
"""
from __future__ import annotations

import csv
import sys
import time
from datetime import datetime
from pathlib import Path

import duckdb

SOURCE_COLUMNS = [
    "COMP_NO", "REG_DT", "CLOSE_DT", "COMP_TYPE", "ZONE", "STATUS",
    "SOURCE", "CONSUMER", "MOBILE", "LOCALITY", "RESOLVED_DT",
]

# Reason codes implemented so far (copied from docs/design.md, section 3.1).
REASON_CODES = {
    "MALFORMED_ROW": "The row cannot be read into the file's columns.",
    "MISSING_COMP_NO": "Complaint number is missing.",
    "DUPLICATE_COMP_NO": "Complaint number already appeared earlier; first row kept.",
    "INVALID_REG_DT": "Registration date/time is missing or not a real date.",
    "INVALID_CLOSE_DT": "A closure date/time is present but cannot be parsed.",
    "CLOSE_BEFORE_REG": "Closure date/time is earlier than registration date/time.",
    "MISSING_COMP_TYPE": "Complaint type is missing.",
    "TEST_ROW": "Complaint type says TEST, so the row is not a complaint.",
    "INVALID_STATUS": "Status is not OPEN, IN PROGRESS, RESOLVED or CLOSED.",
}
# Order matters: the first failing check becomes the row's reason_code.
CHECK_ORDER = list(REASON_CODES)

DATE_FORMATS = ("%d-%m-%Y %H:%M", "%d/%m/%y %I:%M %p", "%Y-%m-%dT%H:%M:%S")
VALID_STATUS = {"OPEN", "IN PROGRESS", "RESOLVED", "CLOSED"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_complaints (
    comp_no VARCHAR, reg_dt VARCHAR, close_dt VARCHAR, comp_type VARCHAR,
    zone VARCHAR, status VARCHAR, source VARCHAR, consumer VARCHAR,
    mobile VARCHAR, locality VARCHAR, resolved_dt VARCHAR,
    source_file VARCHAR, source_row BIGINT, ingested_at TIMESTAMP, run_id BIGINT);
CREATE TABLE IF NOT EXISTS raw_targets (
    comp_type VARCHAR, time_allowed_hrs VARCHAR, clock VARCHAR, source_file VARCHAR);
CREATE TABLE IF NOT EXISTS rejected_complaints (
    reject_id BIGINT, comp_no VARCHAR, reg_dt VARCHAR, close_dt VARCHAR,
    comp_type VARCHAR, zone VARCHAR, status VARCHAR, source VARCHAR,
    resolved_dt VARCHAR, source_file VARCHAR, source_row BIGINT,
    reason_code VARCHAR, reason_detail VARCHAR, rejected_at TIMESTAMP, run_id BIGINT);
CREATE TABLE IF NOT EXISTS stg_complaints (
    comp_no VARCHAR, reg_datetime TIMESTAMP, close_datetime TIMESTAMP,
    comp_type VARCHAR, zone VARCHAR, status VARCHAR,
    source_file VARCHAR, source_row BIGINT, run_id BIGINT);
CREATE TABLE IF NOT EXISTS pipeline_run_log (
    run_id BIGINT, source_file VARCHAR, started_at TIMESTAMP, finished_at TIMESTAMP,
    seconds_taken DOUBLE, rows_read BIGINT, rows_loaded BIGINT,
    rows_set_aside BIGINT, balanced BOOLEAN, status VARCHAR);
"""


def parse_dt(text: str | None) -> datetime | None:
    """Parse one of the three known date formats; None if blank or invalid."""
    text = (text or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def connect(db_path: str | Path = ":memory:") -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(db_path))
    con.execute(SCHEMA)
    return con


def check_row(cells: dict, seen: set[str]) -> list[tuple[str, str]]:
    """Return every (reason_code, detail) the row fails. Empty list = row is good.

    Details never contain names or phone numbers.
    """
    fails: list[tuple[str, str]] = []
    comp_no = (cells["COMP_NO"] or "").strip()
    if not comp_no:
        fails.append(("MISSING_COMP_NO", "COMP_NO is blank"))
    elif comp_no in seen:
        fails.append(("DUPLICATE_COMP_NO", f"COMP_NO {comp_no} already seen"))

    reg = parse_dt(cells["REG_DT"])
    if reg is None:
        fails.append(("INVALID_REG_DT", f"REG_DT={cells['REG_DT']!r} is blank or not a real date"))

    close_text = (cells["CLOSE_DT"] or "").strip()
    close = parse_dt(close_text) if close_text else None
    if close_text and close is None:
        fails.append(("INVALID_CLOSE_DT", f"CLOSE_DT={close_text!r} cannot be parsed"))
    elif reg and close and close < reg:
        fails.append(("CLOSE_BEFORE_REG", "CLOSE_DT is earlier than REG_DT"))

    comp_type = (cells["COMP_TYPE"] or "").strip()
    if not comp_type:
        fails.append(("MISSING_COMP_TYPE", "COMP_TYPE is blank"))
    elif comp_type.upper() == "TEST":
        fails.append(("TEST_ROW", "COMP_TYPE is TEST"))

    if (cells["STATUS"] or "").strip().upper() not in VALID_STATUS:
        fails.append(("INVALID_STATUS", f"STATUS={cells['STATUS']!r} not recognised"))

    fails.sort(key=lambda f: CHECK_ORDER.index(f[0]))
    return fails


def read_rows(path: Path):
    """Yield (source_row, cells dict, malformed?) for every data record."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        next(reader)  # header
        for n, rec in enumerate(reader, start=2):
            malformed = len(rec) != len(SOURCE_COLUMNS)
            padded = (rec + [None] * len(SOURCE_COLUMNS))[: len(SOURCE_COLUMNS)]
            yield n, dict(zip(SOURCE_COLUMNS, padded)), malformed


def load_file(con: duckdb.DuckDBPyConnection, path: str | Path) -> dict:
    path = Path(path)
    name = path.name
    started = datetime.now()
    t0 = time.perf_counter()
    run_id = (con.execute("SELECT coalesce(max(run_id), 0) + 1 FROM pipeline_run_log").fetchone()[0])

    # Reloading a file replaces its rows, so a second load changes nothing.
    for table in ("raw_complaints", "rejected_complaints", "stg_complaints"):
        con.execute(f"DELETE FROM {table} WHERE source_file = ?", [name])

    # Duplicate rule that does not depend on load order: the earliest file (by name,
    # which holds the month) keeps the complaint; a later file's copy is set aside.
    seen = {r[0] for r in con.execute(
        "SELECT comp_no FROM stg_complaints WHERE source_file < ?", [name]).fetchall()}
    next_reject = con.execute("SELECT coalesce(max(reject_id), 0) FROM rejected_complaints").fetchone()[0]

    raw, rejects, facts = [], [], []
    for n, c, malformed in read_rows(path):
        raw.append([c["COMP_NO"], c["REG_DT"], c["CLOSE_DT"], c["COMP_TYPE"], c["ZONE"],
                    c["STATUS"], c["SOURCE"], c["CONSUMER"], c["MOBILE"], c["LOCALITY"],
                    c["RESOLVED_DT"], name, n, started, run_id])
        fails = [("MALFORMED_ROW", "wrong number of columns")] if malformed else check_row(c, seen)
        if fails:
            next_reject += 1
            code = fails[0][0]
            detail = "; ".join(f"{k}: {d}" for k, d in fails)
            rejects.append([next_reject, c["COMP_NO"], c["REG_DT"], c["CLOSE_DT"], c["COMP_TYPE"],
                            c["ZONE"], c["STATUS"], c["SOURCE"], c["RESOLVED_DT"], name, n,
                            code, detail, started, run_id])
        else:
            comp_no = c["COMP_NO"].strip()
            seen.add(comp_no)
            facts.append([comp_no, parse_dt(c["REG_DT"]), parse_dt(c["CLOSE_DT"]),
                          c["COMP_TYPE"].strip(), c["ZONE"], c["STATUS"].strip().upper(),
                          name, n, run_id])

    for table, marks, data in (("raw_complaints", 15, raw),
                               ("rejected_complaints", 15, rejects),
                               ("stg_complaints", 9, facts)):
        if data:  # executemany refuses an empty list
            con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * marks)})", data)

    later_copies = con.execute(
        "SELECT source_file, source_row, run_id FROM stg_complaints "
        "WHERE source_file > ? AND comp_no IN "
        "(SELECT comp_no FROM stg_complaints WHERE source_file = ?)", [name, name]).fetchall()
    for sf, sr, rid in later_copies:
        next_reject += 1
        con.execute(
            "INSERT INTO rejected_complaints SELECT ?, comp_no, reg_dt, close_dt, comp_type, zone, "
            "status, source, resolved_dt, source_file, source_row, 'DUPLICATE_COMP_NO', "
            "'DUPLICATE_COMP_NO: also in an earlier file', ?, ? FROM raw_complaints "
            "WHERE source_file = ? AND source_row = ?", [next_reject, started, rid, sf, sr])
        con.execute("DELETE FROM stg_complaints WHERE source_file = ? AND source_row = ?", [sf, sr])
        con.execute("UPDATE pipeline_run_log SET rows_loaded = rows_loaded - 1, "
                    "rows_set_aside = rows_set_aside + 1 WHERE run_id = ?", [rid])

    summary = {"run_id": run_id, "source_file": name, "rows_read": len(raw),
               "rows_loaded": len(facts), "rows_set_aside": len(rejects)}
    summary["balanced"] = summary["rows_read"] == summary["rows_loaded"] + summary["rows_set_aside"]
    con.execute("INSERT INTO pipeline_run_log VALUES (?,?,?,?,?,?,?,?,?,?)",
                [run_id, name, started, datetime.now(), time.perf_counter() - t0,
                 summary["rows_read"], summary["rows_loaded"], summary["rows_set_aside"],
                 summary["balanced"], "SUCCESS" if summary["balanced"] else "FAILED"])
    return summary


def load_targets(con: duckdb.DuckDBPyConnection, path: str | Path) -> int:
    """Store the targets file as received (text). Reloading replaces it."""
    path = Path(path)
    con.execute("DELETE FROM raw_targets WHERE source_file = ?", [path.name])
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [[r["COMP_TYPE"], r["TIME_ALLOWED_HRS"], r["CLOCK"], path.name]
                for r in csv.DictReader(fh)]
    con.executemany("INSERT INTO raw_targets VALUES (?,?,?,?)", rows)
    return len(rows)


def main(argv: list[str]) -> int:
    db = argv[0]
    con = connect(db)
    ok = True
    for f in argv[1:]:
        s = load_file(con, f)
        print(s)
        ok &= s["balanced"]
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))