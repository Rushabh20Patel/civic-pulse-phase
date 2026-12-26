-- Table: dim_zone
-- Holds: the standard zones, plus UNALLOCATED for complaints with no zone (BRD rule 5).
-- Grain: one row = one standard zone (15 rows: ZONE 1 to ZONE 12, ZONE 7A, ZONE 7B,
--        UNALLOCATED). Spellings such as 'Z-04' are mapped to these names in
--        fact_complaints.sql.
-- Reads: nothing.   Run order: 2 (before fact_complaints).
-- Note: the files contain ZONE 7, ZONE 7A and ZONE 7B side by side; to be confirmed with the client.
CREATE TABLE IF NOT EXISTS dim_zone AS
SELECT * FROM (VALUES
    (1,  'ZONE 1'),  (2,  'ZONE 2'),  (3,  'ZONE 3'),  (4,  'ZONE 4'),
    (5,  'ZONE 5'),  (6,  'ZONE 6'),  (7,  'ZONE 7'),  (8,  'ZONE 7A'),
    (9,  'ZONE 7B'), (10, 'ZONE 8'),  (11, 'ZONE 9'),  (12, 'ZONE 10'),
    (13, 'ZONE 11'), (14, 'ZONE 12'), (15, 'UNALLOCATED')
) AS z(zone_key, zone_name);