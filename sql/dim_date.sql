-- Table: dim_date
-- Holds: one calendar day with its month and whether it counts as working time.
-- Grain: one row = one calendar day, 1 Nov 2025 to 31 Dec 2027.
-- Reads: nothing.   Run order: 3.
-- Working day = Monday to Saturday (BRD rule 3). Public holidays are not applied yet:
-- is_public_holiday stays false until the client sends the holiday list (R21).
CREATE TABLE IF NOT EXISTS dim_date AS
SELECT d::DATE                                   AS date_key,
       year(d)                                   AS year,
       month(d)                                  AS month,
       monthname(d)                              AS month_name,
       date_trunc('month', d)::DATE              AS month_start,  -- a complaint belongs to its registration month (rule 1)
       isodow(d)                                 AS iso_day_of_week,  -- 1 = Monday
       isodow(d) <= 6                            AS is_working_day,
       false                                     AS is_public_holiday
FROM generate_series(DATE '2025-11-01', DATE '2027-12-31', INTERVAL 1 DAY) AS t(d);