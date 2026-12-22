"""Run the whole pipeline with one command:

    PYTHONPATH=src python -m civicpulse.pipeline data/civicpulse.duckdb data/raw

1. load every monthly file (rows are loaded or set aside, never dropped)
2. load the targets file
3. build the dimension, fact and daily tables from the SQL files in sql/
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb

from civicpulse.load import connect, load_file, load_targets

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"
# Order matters: dimensions first, then the fact table, then the daily table.
BUILD_ORDER = ["dim_category", "dim_zone", "dim_date", "fact_complaints", "daily_complaint_summary"]


def build(con: duckdb.DuckDBPyConnection, sql_dir: str | Path = SQL_DIR) -> None:
    for name in BUILD_ORDER:
        con.execute((Path(sql_dir) / f"{name}.sql").read_text(encoding="utf-8"))
    # A spelling the SQL does not know would leave a key empty. Stop loudly instead.
    unmapped = con.execute(
        "SELECT count(*) FROM fact_complaints WHERE category_key IS NULL OR zone_key IS NULL"
    ).fetchone()[0]
    if unmapped:
        raise ValueError(f"{unmapped} loaded rows have an unknown category or zone; "
                         "add the spelling in sql/fact_complaints.sql")


def run(db_path: str | Path, raw_dir: str | Path) -> duckdb.DuckDBPyConnection:
    raw_dir = Path(raw_dir)
    con = connect(db_path)
    for f in sorted(raw_dir.glob("KJSL_complaints_20*.csv")):
        print(load_file(con, f))
    load_targets(con, raw_dir / "KJSL_complaints_targets.csv")
    build(con)
    for t in BUILD_ORDER:
        print(f"{t}: {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]} rows")
    return con


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
