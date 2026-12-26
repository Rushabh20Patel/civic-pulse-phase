-- Table: fact_complaints
-- Holds: every complaint that passed the row checks, cleaned and linked to the
--        dimensions. No names or phone numbers. Billing rows are kept but flagged.
-- Grain: one row = one complaint (comp_no is unique).
-- Reads: stg_complaints (loaded rows), raw_complaints (non-personal columns only:
--        channel, locality, resolved date), dim_category, dim_zone.   Run order: 4.
-- Every cleaning step below is a named rule and is listed in `corrections`.
CREATE TABLE IF NOT EXISTS fact_complaints AS
WITH category_spelling(spelling, category_name) AS (VALUES
    ('LEAKAGE', 'LEAKAGE'), ('LEAKAGE.', 'LEAKAGE'), ('LEAK', 'LEAKAGE'),
    ('LEAKAGE - MAIN LINE', 'LEAKAGE'),
    ('NO WATER', 'NO WATER'), ('NO SUPPLY', 'NO WATER'), ('NO WATER SUPPLY', 'NO WATER'),
    ('LOW PRESSURE', 'LOW PRESSURE'), ('LOW PR.', 'LOW PRESSURE'),
    ('SEWER OVERFLOW', 'SEWER OVERFLOW'), ('SEWERAGE OVERFLOW', 'SEWER OVERFLOW'),
    ('CHAMBER OVERFLOW', 'SEWER OVERFLOW'),          -- assumed to be a sewer chamber; confirm with client
    ('CONTAMINATED WATER', 'CONTAMINATED WATER'),
    ('METER FAULT', 'METER FAULT'),
    ('BILLING', 'BILLING'),
    ('TANKER REQUEST', 'TANKER REQUEST')
),
prepared AS (
    SELECT s.comp_no, s.reg_datetime, s.close_datetime, s.status,
           s.source_file, s.source_row, s.run_id,
           r.comp_type AS raw_comp_type, r.zone AS raw_zone, r.status AS raw_status,
           r.reg_dt AS raw_reg_dt,
           upper(trim(r.source))                                   AS channel,
           upper(trim(r.locality))                                 AS locality_clean,
           try_strptime(trim(r.resolved_dt),
               ['%d-%m-%Y %H:%M', '%d/%m/%y %I:%M %p', '%Y-%m-%dT%H:%M:%S']) AS resolved_datetime,
           cs.category_name,
           CASE
               WHEN trim(coalesce(r.zone, '')) = '' THEN 'UNALLOCATED'
               WHEN regexp_matches(upper(trim(r.zone)), '^(ZONE|Z)[ -]?0*[0-9]+[AB]?$')
                   THEN 'ZONE ' || regexp_extract(upper(trim(r.zone)), '^(?:ZONE|Z)[ -]?0*([0-9]+[AB]?)$', 1)
           END AS zone_name
    FROM stg_complaints s
    JOIN raw_complaints r
      ON r.source_file = s.source_file AND r.source_row = s.source_row
    LEFT JOIN category_spelling cs ON cs.spelling = upper(trim(r.comp_type))
)
SELECT row_number() OVER (ORDER BY p.comp_no)  AS complaint_key,
       p.comp_no,
       CAST(p.reg_datetime AS DATE)            AS reg_date_key,
       CAST(p.close_datetime AS DATE)          AS close_date_key,
       CAST(p.resolved_datetime AS DATE)       AS resolved_date_key,
       c.category_key,
       z.zone_key,
       p.status,
       p.channel,
       p.locality_clean,
       p.reg_datetime,
       p.close_datetime,
       p.resolved_datetime,
       coalesce(c.is_billing, false)           AS is_billing,
       (c.category_name = 'TANKER REQUEST')    AS is_tanker,
       concat_ws(';',
           CASE WHEN trim(coalesce(p.raw_zone, '')) = '' THEN 'ZONE_BLANK_TO_UNALLOCATED'
                WHEN p.raw_zone <> p.zone_name THEN 'ZONE_STANDARDISED' END,
           CASE WHEN p.raw_comp_type <> p.category_name THEN 'COMP_TYPE_STANDARDISED' END,
           CASE WHEN p.raw_status <> p.status THEN 'STATUS_STANDARDISED' END,
           CASE WHEN NOT regexp_matches(p.raw_reg_dt, '^[0-9]{2}-[0-9]{2}-[0-9]{4} [0-9]{2}:[0-9]{2}$')
                THEN 'DATE_FORMAT_NORMALISED' END
       )                                       AS corrections,   -- empty text = no correction
       p.source_file,
       p.source_row,
       p.run_id
FROM prepared p
LEFT JOIN dim_category c ON c.category_name = p.category_name
LEFT JOIN dim_zone z     ON z.zone_name = p.zone_name;