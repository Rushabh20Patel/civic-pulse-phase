-- Table: dim_category
-- Holds: the standard complaint categories, with the time allowed to resolve each
--        (from the targets file) and whether the category is excluded from measures.
-- Grain: one row = one standard complaint category (8 rows). Spelling variants
--        such as 'Leak' or 'No supply' are mapped to these names in fact_complaints.sql.
-- Reads: raw_targets.   Run order: 1 (before fact_complaints).
CREATE TABLE IF NOT EXISTS dim_category AS
WITH standard(category_key, category_name, is_billing) AS (VALUES
    (1, 'LEAKAGE',            false),
    (2, 'NO WATER',           false),
    (3, 'LOW PRESSURE',       false),
    (4, 'SEWER OVERFLOW',     false),
    (5, 'CONTAMINATED WATER', false),
    (6, 'METER FAULT',        false),
    (7, 'BILLING',            true),   -- billing disputes are out of scope (BRD 5.2, rule 4)
    (8, 'TANKER REQUEST',     false)   -- kept until the client answers open point 5
)
SELECT s.category_key,
       s.category_name,
       s.is_billing,
       try_cast(t.time_allowed_hrs AS DOUBLE) AS time_allowed_hours,  -- null: no target in the file
       upper(trim(t.clock))                   AS clock_type           -- WORKING or 24X7
FROM standard s
LEFT JOIN raw_targets t ON upper(trim(t.comp_type)) = s.category_name;