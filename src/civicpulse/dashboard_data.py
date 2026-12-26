"""The small, de-identified data set the dashboard runs on.

The dashboard never opens the pipeline database. It gets four Parquet files that hold
only what the five measures need: no names, no phone numbers, no complaint numbers,
no localities, no billing complaints (BRD Annexure A.3).

Refresh after each monthly load:

    PYTHONPATH=src python -m civicpulse.dashboard_data data/civicpulse.duckdb app_data
"""
from __future__ import annotations

import sys
from pathlib import Path

import duckdb

EXPORTS = {
    "fact_complaints": """SELECT complaint_key, reg_date_key, close_date_key, reg_datetime, close_datetime,
                                 category_key, zone_key, FALSE AS is_billing
                          FROM fact_complaints WHERE NOT is_billing""",
    "dim_category": "SELECT * FROM dim_category",
    "dim_zone": "SELECT * FROM dim_zone",
    "dim_date": "SELECT * FROM dim_date",
}


def export(con: duckdb.DuckDBPyConnection, out_dir: str | Path) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, sql in EXPORTS.items():
        con.execute(f"COPY ({sql}) TO '{(out / (name + '.parquet')).as_posix()}' (FORMAT PARQUET)")


def connect(data_dir: str | Path) -> duckdb.DuckDBPyConnection:
    """An in-memory database holding the exported tables, ready for civicpulse.measures."""
    con = duckdb.connect(":memory:")
    for name in EXPORTS:
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)",
                    [(Path(data_dir) / f"{name}.parquet").as_posix()])
    return con


if __name__ == "__main__":
    export(duckdb.connect(sys.argv[1], read_only=True), sys.argv[2])
    print("exported to", sys.argv[2])
