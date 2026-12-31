# Review figures

Three figures from the dashboard, each with the exact value it shows and a plain SQL query that reproduces it. The queries do not use `measures.py`: they run directly on the dashboard's data files in `app_data/`, so they are an independent check. `tests/test_review_figures.py` runs every query below and fails if the value differs from the one recorded here.

Data: the twelve monthly files, November 2025 to October 2026. Dashboard dates are left at their defaults, 1 Nov 2025 to 31 Oct 2026, with every area selected.

## Figure 1: Complaints registered

**Dashboard filters:** all complaint types, all areas.
**Dashboard shows:** `27,837`

```sql
SELECT count(*) AS value
FROM fact_complaints
WHERE NOT is_billing
  AND reg_date_key BETWEEN DATE '2025-11-01' AND DATE '2026-10-31';
```

## Figure 2: Open backlog on 31 October

**Dashboard filters:** all complaint types, all areas.
**Dashboard shows:** `2,860`

```sql
SELECT count(*) AS value
FROM fact_complaints
WHERE NOT is_billing
  AND reg_date_key <= DATE '2026-10-31'
  AND (close_date_key IS NULL OR close_date_key > DATE '2026-10-31');
```

## Figure 3: No water complaints closed within the time allowed

**Dashboard filters:** complaint type NO WATER, all areas.
**Dashboard shows:** `51.9%`

No water is allowed 12 hours on the round-the-clock clock, so elapsed hours are compared with the time allowed directly.

```sql
SELECT round(100.0 * count(*) FILTER (
           WHERE f.close_datetime IS NOT NULL
             AND date_diff('second', f.reg_datetime, f.close_datetime) / 3600.0 <= c.time_allowed_hours
       ) / count(*), 1) AS value
FROM fact_complaints f
JOIN dim_category c USING (category_key)
WHERE NOT f.is_billing
  AND c.category_name = 'NO WATER'
  AND f.reg_date_key BETWEEN DATE '2025-11-01' AND DATE '2026-10-31';
```