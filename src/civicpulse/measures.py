"""The five measures, each defined once, here and nowhere else (BRD R10).

The dashboard, the findings report and the regulator's return must import their
numbers from this module. No other file should calculate them.

Which complaints are counted
    Every complaint in fact_complaints except billing complaints (rule 4).
    A complaint belongs to the month it was registered in (rule 1).
    Tanker requests are included until open point 5 is answered.

Time
    "Time to close" ends at the closing time (close_datetime). Whether the clock should
    stop at RESOLVED instead is open point 1; change it in one place, _BASE below.

Every function takes an open DuckDB connection (after the pipeline has run) and
returns a list of dicts: one dict per group, with the group columns and a "value".
Optional filters, all on the registration date unless stated:
    start, end        first and last registration date (datetime.date), inclusive
    category, zone    one standard name, e.g. "LEAKAGE", "ZONE 4", or a list of names;
                      None or an empty list means all
    group_by          any of "category", "zone", "month", "week", "day"
"""
from __future__ import annotations

from datetime import date

import duckdb

GROUPS = {"category": "category_name", "zone": "zone_name", "month": "month",
          "week": "week", "day": "reg_date_key"}

# One row per measured complaint, with the two kinds of "hours" worked out once.
#   hours_to_close : plain elapsed hours from registration to closing.
#   clock_hours    : hours on the complaint's own clock, used only to compare with the
#                    time allowed. 24X7 = elapsed hours. WORKING = hours inside
#                    10:00-17:30, Monday to Saturday, public holidays excluded (rule 3).
_BASE = """
WITH base AS (
    SELECT f.complaint_key, f.reg_date_key, f.close_date_key, f.reg_datetime, f.close_datetime,
           c.category_name, z.zone_name, c.time_allowed_hours, c.clock_type,
           date_trunc('month', f.reg_datetime)::DATE AS month,
           date_trunc('week', f.reg_datetime)::DATE AS week
    FROM fact_complaints f
    JOIN dim_category c USING (category_key)
    JOIN dim_zone z USING (zone_key)
    WHERE NOT f.is_billing
),
working AS (
    SELECT b.complaint_key,
           sum(greatest(0, date_diff('second',
               greatest(b.reg_datetime,   d.date_key + TIME '10:00'),
               least(b.close_datetime,    d.date_key + TIME '17:30')))) / 3600.0 AS working_hours
    FROM base b
    JOIN dim_date d ON d.date_key BETWEEN b.reg_date_key AND b.close_date_key
    WHERE b.close_datetime IS NOT NULL AND d.is_working_day AND NOT d.is_public_holiday
    GROUP BY b.complaint_key
),
measured AS (
    SELECT b.*,
           date_diff('second', b.reg_datetime, b.close_datetime) / 3600.0 AS hours_to_close,
           CASE WHEN b.close_datetime IS NULL THEN NULL
                WHEN b.clock_type = '24X7' THEN date_diff('second', b.reg_datetime, b.close_datetime) / 3600.0
                ELSE coalesce(w.working_hours, 0) END AS clock_hours
    FROM base b
    LEFT JOIN working w USING (complaint_key)
)
"""


def _query(con, expr: str, clauses: list[str], params: list, group_by) -> list[dict]:
    unknown = [g for g in group_by if g not in GROUPS]
    if unknown:
        raise ValueError(f"cannot group by {unknown}; choose from {sorted(GROUPS)}")
    cols = ", ".join(f"{GROUPS[g]} AS {g}" for g in group_by)
    select = f"{cols}, " if cols else ""
    group = f"GROUP BY {', '.join(GROUPS[g] for g in group_by)} ORDER BY {', '.join(GROUPS[g] for g in group_by)}" if group_by else ""
    sql = f"{_BASE} SELECT {select}{expr} AS value FROM measured WHERE {' AND '.join(clauses)} {group}"
    cur = con.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _filters(start, end, category, zone):
    clauses, params = ["TRUE"], []
    if start is not None:
        clauses.append("reg_date_key >= ?"); params.append(start)
    if end is not None:
        clauses.append("reg_date_key <= ?"); params.append(end)
    for column, value in (("category_name", category), ("zone_name", zone)):
        if isinstance(value, str):
            value = [value]
        if value:                      # None or an empty list means "all"
            value = list(value)
            clauses.append(f"{column} IN ({', '.join('?' * len(value))})"); params.extend(value)
    return clauses, params


def volume(con: duckdb.DuckDBPyConnection, *, start: date | None = None, end: date | None = None,
           category: str | None = None, zone: str | None = None, group_by=()) -> list[dict]:
    """Volume: the number of complaints registered in the period.

    Counts every complaint registered between start and end (inclusive), whether or
    not it has been closed. Billing complaints are not counted.
    """
    clauses, params = _filters(start, end, category, zone)
    return _query(con, "count(*)", clauses, params, group_by)


def median_hours_to_close(con: duckdb.DuckDBPyConnection, *, start: date | None = None, end: date | None = None,
                          category: str | None = None, zone: str | None = None, group_by=()) -> list[dict]:
    """Median time to close, in hours.

    The middle value of the elapsed hours from registration to closing (wall-clock
    time, nights and Sundays included), over complaints registered in the period that
    have been closed. Complaints still open are left out; the value is None when no
    complaint in the group has been closed.
    """
    clauses, params = _filters(start, end, category, zone)
    clauses.append("close_datetime IS NOT NULL")
    return _query(con, "median(hours_to_close)", clauses, params, group_by)


def p90_hours_to_close(con: duckdb.DuckDBPyConnection, *, start: date | None = None, end: date | None = None,
                       category: str | None = None, zone: str | None = None, group_by=()) -> list[dict]:
    """90th percentile time to close, in hours.

    Nine in ten closed complaints were closed within this many hours. Same hours and
    same complaints as median_hours_to_close. Between two values it interpolates in a
    straight line (the same as Excel's PERCENTILE.INC).
    """
    clauses, params = _filters(start, end, category, zone)
    clauses.append("close_datetime IS NOT NULL")
    return _query(con, "quantile_cont(hours_to_close, 0.9)", clauses, params, group_by)


def open_backlog(con: duckdb.DuckDBPyConnection, as_of: date, *, category: str | None = None,
                 zone: str | None = None, group_by=()) -> list[dict]:
    """Open backlog: complaints still open at the end of the day `as_of`.

    A complaint is open at the end of a day if it was registered on or before that day
    and has no closing date, or its closing date is after that day. The closing date
    decides, not the status text. Billing complaints are not counted.
    """
    clauses, params = _filters(None, as_of, category, zone)
    clauses.append("(close_date_key IS NULL OR close_date_key > ?)")
    params.append(as_of)
    return _query(con, "count(*)", clauses, params, group_by)


def share_closed_within_time(con: duckdb.DuckDBPyConnection, *, start: date | None = None, end: date | None = None,
                             category: str | None = None, zone: str | None = None, group_by=()) -> list[dict]:
    """Share of complaints closed within the time allowed, as a fraction from 0 to 1.

    Numerator: complaints registered in the period that were closed within the time
    allowed for their type (equal to the limit counts as within).
    Denominator: all complaints registered in the period, including those still open,
    as in the regulator's return (871 of 1,204 leakage complaints = 72%).
    The time allowed comes from the targets file. It is measured on the complaint's own
    clock: working hours (10:00-17:30, Monday to Saturday) or round the clock (24X7).
    Complaint types with no time allowed (for example tanker requests) are left out.
    Rounding for display (one decimal on the dashboard, whole numbers in the return, rule 8)
    is done by whoever shows the number.
    """
    clauses, params = _filters(start, end, category, zone)
    clauses.append("time_allowed_hours IS NOT NULL")
    expr = "count(*) FILTER (WHERE close_datetime IS NOT NULL AND clock_hours <= time_allowed_hours) * 1.0 / count(*)"
    return _query(con, expr, clauses, params, group_by)


def open_backlog_series(con: duckdb.DuckDBPyConnection, start: date, end: date, *,
                        category: str | None = None, zone: str | None = None) -> list[dict]:
    """Open backlog for every day from start to end: the open_backlog measure, once per day.

    Returns one dict per day, {"day": date, "value": count}, including days with no complaints.
    Same definition as open_backlog; it only saves running that query once for each day.
    """
    clauses, params = _filters(None, None, category, zone)
    sql = (f"{_BASE} SELECT d.date_key AS day, count(m.complaint_key) AS value "
           "FROM dim_date d LEFT JOIN measured m "
           "ON m.reg_date_key <= d.date_key AND (m.close_date_key IS NULL OR m.close_date_key > d.date_key) "
           f"AND {' AND '.join('m.' + c if c != 'TRUE' else c for c in clauses)} "
           "WHERE d.date_key BETWEEN ? AND ? GROUP BY d.date_key ORDER BY d.date_key")
    cur = con.execute(sql, params + [start, end])
    return [{"day": r[0], "value": r[1]} for r in cur.fetchall()]


MEASURES = {
    "volume": volume,
    "median_hours_to_close": median_hours_to_close,
    "p90_hours_to_close": p90_hours_to_close,
    "open_backlog": open_backlog,
    "share_closed_within_time": share_closed_within_time,
}
