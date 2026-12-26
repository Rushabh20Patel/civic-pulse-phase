-- Table: daily_complaint_summary
-- Holds: complaints registered, closed and still open at the end of each day (BRD R9).
--        Billing complaints are left out (rule 4).
-- Grain: one row = one day x one category x one zone, for every day from the first
--        registration to the last registration or closure, including days with no activity.
-- Reads: fact_complaints, dim_date, dim_category, dim_zone.   Run order: 5 (last).
-- "Closed" uses the closing date (CLOSE_DT). Whether the clock stops at RESOLVED or CLOSED
-- is open point 1, so no time-to-resolve or within-time figures are built here yet.
CREATE TABLE IF NOT EXISTS daily_complaint_summary AS
WITH measured AS (
    SELECT * FROM fact_complaints WHERE NOT is_billing
),
span AS (
    SELECT min(reg_date_key) AS first_day,
           max(greatest(reg_date_key, coalesce(close_date_key, reg_date_key))) AS last_day
    FROM measured
),
grid AS (
    SELECT d.date_key, c.category_key, z.zone_key
    FROM dim_date d
    JOIN span ON d.date_key BETWEEN span.first_day AND span.last_day
    CROSS JOIN dim_category c
    CROSS JOIN dim_zone z
    WHERE NOT c.is_billing
),
registered AS (
    SELECT reg_date_key AS date_key, category_key, zone_key, count(*) AS n
    FROM measured GROUP BY ALL
),
closed AS (
    SELECT close_date_key AS date_key, category_key, zone_key, count(*) AS n
    FROM measured WHERE close_date_key IS NOT NULL GROUP BY ALL
)
SELECT g.date_key AS summary_date,
       g.zone_key,
       g.category_key,
       coalesce(r.n, 0) AS registered_count,
       coalesce(c.n, 0) AS closed_count,
       sum(coalesce(r.n, 0) - coalesce(c.n, 0))
           OVER (PARTITION BY g.zone_key, g.category_key ORDER BY g.date_key) AS open_end_of_day
FROM grid g
LEFT JOIN registered r USING (date_key, category_key, zone_key)
LEFT JOIN closed c     USING (date_key, category_key, zone_key);