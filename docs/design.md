# DuckDB Database Design

Based on: BRD LV/DEL/BRD/2026-121 v1.0 and the twelve monthly exports (Nov 2025 to Oct 2026, 31,845 rows).

## 1. Purpose

This document describes the proposed DuckDB database structure for the Kshipra Jal Seva Limited (KJSL) complaints reporting pipeline.

The database will store imported complaint records, set aside invalid records with a reason, keep a history of every load, group complaints into incidents, and produce the daily, weekly and monthly figures the client and the regulator use.

Rules that apply to the whole design:

- **Raw files are never edited** (BRD rule 10). Corrections are rules in code, each with a name, and are recorded on the row they change.
- **Personal data stays in `raw_complaints`.** `consumer` and `mobile` appear in no other table, log, report or screenshot (BRD Annexure A.3, acceptance 7). Raw files stay out of version control.
- **Every row is accounted for.** Each row read ends up loaded or set aside with a reason, so per file: rows read = rows loaded + rows set aside (R6, acceptance 1).
- **Reloading a month changes nothing.** A load replaces that month's rows in every table, so there are no duplicates and no lost corrections (R2, acceptance 2).
- **A filed return does not change.** Later loads must not alter an earlier month's figures (R23, acceptance 6).

## 2. Tables

- raw: `raw_complaints`, `raw_targets`
- rejects: `rejected_complaints`
- run log: `pipeline_run_log`
- staging: `stg_complaints` (rows that passed the checks, before the SQL step)
- fact: `fact_complaints` (built from `sql/fact_complaints.sql`)
- dimension: `dim_category`, `dim_zone`, `dim_date` (built from `sql/dim_*.sql`)
- daily: `daily_complaint_summary` (built from `sql/daily_complaint_summary.sql`)

Not built yet: `fact_incidents` (R15), and the time-to-resolve and within-time measures (open point 1).

Each fact, dimension and daily table has one SQL file in `sql/` whose top comment says what the table holds and its grain. `python -m civicpulse.pipeline` loads the files and runs them in this order: `dim_category`, `dim_zone`, `dim_date`, `fact_complaints`, `daily_complaint_summary`.

### 2.1 Raw Tables

**Table: `raw_complaints`**

Purpose: Store original complaint records from the monthly CSV files before any cleaning or validation. Every source column is stored as text, exactly as received. This is the only table that holds personal data.

Columns:
- `comp_no` – Complaint number.
- `reg_dt` – Original registration date/time (three formats in the files).
- `close_dt` – Original closure date/time. Blank when still open.
- `comp_type` – Original complaint type (many spellings).
- `zone` – Original zone (short and long forms mixed; blank on about 4% of rows).
- `status` – Original complaint status (mixed case).
- `source` – Complaint registration channel: APP, PHONE, ZONE OFFICE or CM HELPLINE.
- `consumer` – Consumer name. Personal data.
- `mobile` – Consumer mobile number. Personal data.
- `locality` – Locality, free text typed by the agent.
- `resolved_dt` – Original resolution date/time. Present from April 2026 only.
- `source_file` – Name of the imported CSV file.
- `source_row` – Original row number in the CSV.
- `ingested_at` – Date/time the record was imported.
- `run_id` – Pipeline run that imported it.

**Table: `raw_targets`**

Purpose: Store the targets file as received, all text. It feeds `dim_category`.

Columns:
- `comp_type` – Complaint type.
- `time_allowed_hrs` – Hours allowed.
- `clock` – `WORKING` or `24X7`.
- `source_file` – Name of the targets file.

### 2.2 Rejects Table

**Table: `rejected_complaints`**

Purpose: Store the rows that failed a validation check, so they can be shown to the regulator if asked (R5). Each rejected row appears exactly once, so that raw rows = loaded rows + rejected rows. `reason_code` is the first failing check in the order of the table in section 3.1; if the row fails others too, `reason_detail` lists them all. This table holds **no personal data**: it keeps the row's non-personal fields as received, and the full original row, including name and phone, stays in `raw_complaints` and is found through `source_file` and `source_row`.

Columns:
- `reject_id` – Unique ID.
- `comp_no` – Complaint number as received (may be blank).
- `reg_dt` – Registration date/time as received.
- `close_dt` – Closure date/time as received.
- `comp_type` – Complaint type as received.
- `zone` – Zone as received.
- `status` – Status as received.
- `source` – Channel as received.
- `resolved_dt` – Resolution date/time as received.
- `source_file` – File the row came from.
- `source_row` – Row number in that file.
- `reason_code` – Validation failure code (section 3).
- `reason_detail` – What failed, without personal data, e.g. `reg_dt='31/02/26 09:00 AM' is not a real date`.
- `rejected_at` – Date/time of rejection.
- `run_id` – Pipeline run that rejected it.

### 2.3 Run Log Table

**Table: `pipeline_run_log`**

Purpose: One row per file load, so each month's counts can be checked (R3). No personal data is written here.

Columns:
- `run_id` – Unique pipeline execution ID.
- `source_file` – File loaded in this run.
- `started_at` – Run start time.
- `finished_at` – Run completion time. Null if the run crashed.
- `seconds_taken` – Elapsed time.
- `rows_read` – Rows in the file.
- `rows_loaded` – Rows written to `stg_complaints`.
- `rows_set_aside` – Rows written to `rejected_complaints`.
- `balanced` – True when `rows_read = rows_loaded + rows_set_aside`.
- `status` – RUNNING, SUCCESS or FAILED.
- `error_message` – Execution error details, if any, without personal data.

### 2.4 Staging and Fact Tables

**Table: `stg_complaints`** (written by the loader)

Grain: one row = one complaint that passed every row check. Columns: `comp_no`, `reg_datetime`, `close_datetime`, `comp_type` and `zone` (as received, trimmed), `status` (upper case), `source_file`, `source_row`, `run_id`. No personal data.

**Table: `fact_complaints`** (`sql/fact_complaints.sql`)

Grain: one row = one complaint (`comp_no` is unique). Built from `stg_complaints`, with the channel, locality and resolved date taken from `raw_complaints`. Holds no names or phone numbers.

Columns:
- `complaint_key` – Surrogate key. It can change when data is reloaded; use `comp_no` to identify a complaint.
- `comp_no` – Complaint number.
- `reg_date_key`, `close_date_key`, `resolved_date_key` – Dates, linking to `dim_date`.
- `category_key` – Links to `dim_category`.
- `zone_key` – Links to `dim_zone`.
- `status` – OPEN, IN PROGRESS, RESOLVED or CLOSED.
- `channel` – APP, PHONE, ZONE OFFICE or CM HELPLINE.
- `locality_clean` – Locality, trimmed and upper-cased. Used later to group incidents.
- `reg_datetime`, `close_datetime`, `resolved_datetime` – Parsed timestamps. `resolved_datetime` is present from April 2026 only.
- `is_billing` – True for billing complaints. Loaded, but left out of every measure (rule 4).
- `is_tanker` – True for tanker requests. Kept until open point 5 is answered.
- `corrections` – Named corrections applied to the row (section 3.2), separated by `;`. Empty if none.
- `source_file`, `source_row`, `run_id` – Where the row came from.

The spelling-to-standard-name rules for category and zone are written in `sql/fact_complaints.sql`. If a loaded row has a spelling the SQL does not know, the pipeline stops with an error instead of leaving a key empty.

### 2.5 Dimension Tables

**Table: `dim_category`** (`sql/dim_category.sql`) – one row per standard category (8 rows).

- `category_key`
- `category_name` – LEAKAGE, NO WATER, LOW PRESSURE, SEWER OVERFLOW, CONTAMINATED WATER, METER FAULT, BILLING, TANKER REQUEST.
- `is_billing` – True for BILLING.
- `time_allowed_hours` – From the targets file. Empty for BILLING and TANKER REQUEST, which have no target.
- `clock_type` – `WORKING` or `24X7`.

**Table: `dim_zone`** (`sql/dim_zone.sql`) – one row per standard zone (15 rows).

- `zone_key`
- `zone_name` – ZONE 1 to ZONE 12, ZONE 7A, ZONE 7B and UNALLOCATED.

**Table: `dim_date`** (`sql/dim_date.sql`) – one row per calendar day, 1 Nov 2025 to 31 Dec 2027.

- `date_key` – The day.
- `year`, `month`, `month_name`
- `month_start` – First day of the month. A complaint belongs to its registration month (rule 1).
- `iso_day_of_week` – 1 = Monday.
- `is_working_day` – Monday to Saturday (rule 3).
- `is_public_holiday` – Always false until the client sends the holiday list (R21).

### 2.6 Daily Table

**Table: `daily_complaint_summary`** (`sql/daily_complaint_summary.sql`)

Grain: one row = one day x one category x one zone, for every day from the first registration to the last registration or closure, including days with no activity. Billing is left out (rule 4).

Columns:
- `summary_date`
- `zone_key`
- `category_key`
- `registered_count` – Complaints registered that day.
- `closed_count` – Complaints closed that day (by closing date; see open point 1).
- `open_end_of_day` – Complaints registered and not yet closed at the end of the day.

Planned additions once open points 1 and 2 are answered: oldest open age (R14), overdue count (R20), within-time counts (R13) and incidents started.

The weekly status and the regulator's monthly return will be built from this table and `fact_complaints`, and must give the same figures in the same cuts (R22, R24).

## 3. Row-Check Reason Codes

### 3.1 Rejected rows

A row that fails one of these checks is set aside in `rejected_complaints` with the code. It is not dropped and not silently corrected (R5). The row is stored exactly as received.

| Reason code | Meaning |
|---|---|
| `MALFORMED_ROW` | The row cannot be read into the file's columns (wrong column count or broken quoting). |
| `MISSING_COMP_NO` | Complaint number is missing. |
| `DUPLICATE_COMP_NO` | Complaint number already appeared earlier, e.g. logged through two channels. The earliest row is kept: within a file the first row, across files the earlier month. The result is the same whatever order the months are loaded in (rule 7). |
| `INVALID_REG_DT` | Registration date/time is missing or not a real date in any of the three known formats. |
| `INVALID_CLOSE_DT` | A closure date/time is present but cannot be parsed. |
| `CLOSE_BEFORE_REG` | Closure date/time is earlier than registration date/time. |
| `MISSING_COMP_TYPE` | Complaint type is missing. |
| `UNKNOWN_COMP_TYPE` | Complaint type matches no spelling in `dim_complaint_type`. |
| `TEST_ROW` | Complaint type says TEST, so the row is not a complaint (rule 6). |
| `UNKNOWN_ZONE` | Zone is not blank and matches no spelling in `dim_zone`. |
| `INVALID_STATUS` | Status is not OPEN, IN PROGRESS, RESOLVED or CLOSED (ignoring case). |
| `UNKNOWN_SOURCE` | Channel is not APP, PHONE, ZONE OFFICE or CM HELPLINE. |
| `MISSING_SLA_TARGET` | No time allowed exists for the complaint type. Checked only for complaint types that are measured; billing is excluded and tanker requests wait for open point 5. |
| `DATE_OUTSIDE_FILE_MONTH` | Registration date falls outside the month of its file. Proposed: confirm with open point 6 (the September 2026 file) before switching on. |

### 3.2 Corrected, not rejected

These rows are loaded, and the correction is named in `fact_complaints.corrections`.

| Correction | Meaning |
|---|---|
| `ZONE_BLANK_TO_UNALLOCATED` | A blank zone is reported as UNALLOCATED, not dropped (rule 5). |
| `ZONE_STANDARDISED` | A zone spelling such as `Z-04` is mapped to `ZONE 4`. |
| `COMP_TYPE_STANDARDISED` | A spelling such as `Leak` is mapped to `LEAKAGE`. |
| `STATUS_STANDARDISED` | Status case is normalised. |
| `DATE_FORMAT_NORMALISED` | A date in one of the other two formats is converted. |

### 3.3 Loaded and flagged

| Flag | Meaning |
|---|---|
| `is_billing` | Billing complaint. Loaded, left out of every measure (rule 4). |
| `is_tanker` | Tanker request. Loaded, treatment waits for open point 5. |

## 4. Validation Rules

1. Every complaint must have a complaint number.
2. Complaint numbers must be unique across imported files; a repeat is set aside as `DUPLICATE_COMP_NO` and the first row is kept.
3. Registration dates must be valid and parseable.
4. Complaint type must be present and known. TEST rows are not complaints.
5. Zone and status must be known after standardising. A blank zone becomes UNALLOCATED.
6. Closure dates must not precede registration dates.
7. Open complaints may have an empty closure date.
8. SLA calculations use the configured complaint targets and clock type. Billing complaints are excluded from every measure.
9. Rejected records keep their original non-personal fields and their rejection reason; the full original row stays in `raw_complaints`.
10. Corrections are rules in code, each with a name and a reason, and are listed on the row they change. Nothing in the raw files is changed.
11. Every load is recorded in `pipeline_run_log`, and `rows_read = rows_loaded + rows_set_aside` must hold for each file.
12. Each rule and each measure has an automated test.

## 5. Data Processing Flow

1. Import a monthly complaint CSV file, and the targets file.
2. Store the original rows in `raw_complaints` (and `raw_targets`).
3. Run the validation checks.
4. Store failed rows in `rejected_complaints`, exactly as received.
5. Store the valid rows in `stg_complaints`.
6. Write the file's counts to `pipeline_run_log` and check they balance.
7. Build `dim_category`, `dim_zone` and `dim_date`, then `fact_complaints` (where spellings are standardised and each correction is named), then `daily_complaint_summary`, each from its SQL file in `sql/`.
8. Not built yet: group complaints into `fact_incidents`.
9. Use the built tables to prepare the weekly status and the monthly return.

Reloading a month deletes that month's rows from the downstream tables and rebuilds them, so a second load of the same file changes nothing.

## 6. Open Points That Affect This Design

From BRD section 15. The related columns are not final until the point is answered.

| No. | Point | With | Affects |
|---|---|---|---|
| 1 | Does the clock stop at RESOLVED or at CLOSED? (RESOLVED_DT exists only from April 2026.) | RC, SJ | `clock_stop_datetime`, `time_taken_hours`, `within_sla` |
| 2 | When does an incident count as resolved? | MP, SJ | `fact_incidents.resolved_datetime` |
| 3 | Did the time allowed change during the twelve months? | SJ | `dim_sla_target` |
| 4 | How are non-consumers placed in a zone? | AV | `ZONE_BLANK_TO_UNALLOCATED` |
| 5 | Are tanker requests complaints? | MP | `is_tanker`, `MISSING_SLA_TARGET` |
| 6 | Why does the September 2026 file look different? | AV | Date parsing, `DATE_OUTSIDE_FILE_MONTH` |

## 7. Risks

- **Shifted month.** One file's dates look shifted. Loading it as is would move complaints into the wrong month, and a filed return cannot be restated.
- **Two spellings of the same thing.** Many spellings of types and zones exist. A spelling not in the mapping is set aside as `UNKNOWN_COMP_TYPE` or `UNKNOWN_ZONE`, so the mapping tables need review against the data before the first full load.
- **Duplicates.** The same complaint number appears on more than one row. Keeping the first row is a choice; the client should confirm it.
- **Personal data.** Names and phones exist in the raw files. They must never reach logs, screenshots or the repository.
- **Late changes.** A new month's file arrives on 3 December and must load without code changes, so every rule must read its mappings from tables, not from hard-coded values.

## 8. Measures

The five measures are defined once, in `src/civicpulse/measures.py`. The dashboard, the findings report and the regulator's return take their numbers from that module and nothing else calculates them. Billing complaints are left out of all five (rule 4); a complaint belongs to the month it was registered (rule 1).

| Measure | Definition |
|---|---|
| Volume | Complaints registered in the period. |
| Median time to close | Middle value of elapsed hours from registration to closing, over closed complaints registered in the period. |
| 90th percentile time to close | The same hours; nine in ten closed complaints took no longer. Interpolates in a straight line (as Excel PERCENTILE.INC). |
| Open backlog | Complaints registered on or before a day and not closed by the end of that day. The closing date decides, not the status text. |
| Share closed within time allowed | Complaints registered in the period and closed within the time allowed for their type, divided by all complaints registered in the period (open ones included, as in the regulator's return). Types with no time allowed are left out. |

"Within the time allowed" uses the complaint's own clock from the targets file: working hours (10:00 to 17:30, Monday to Saturday) or 24X7. Time to close itself is plain elapsed hours.

To confirm with the client:
- The targets file puts CONTAMINATED WATER on the 24X7 clock, but BRD R19 names only sewer overflow and no-water complaints as 24-hour. The pipeline follows the targets file.
- Time to close ends at the closing time. If the clock should stop at RESOLVED instead (open point 1), the change is made in one place in `measures.py`.
- Public holidays are not applied until the client sends the list (R21).

## 9. Dashboard

`app.py` is a Streamlit dashboard. It asks `civicpulse.measures` for every number and calculates none itself.

- **Filters:** registration date range, complaint type and area (zone). An empty type or area filter means all.
- **Screen:** the five measures as headline numbers; zones ranked worst first by the share of complaints closed within the time allowed; complaints registered per day, week or month; and the open backlog at the end of each day.
- **Data:** the dashboard does not open the pipeline database. It reads four Parquet files in `app_data/` made by `civicpulse.dashboard_data`: complaint dates, category and zone keys, and the three dimension tables. They hold no names, phone numbers, complaint numbers, localities or billing complaints.
- **Refresh:** after each monthly load, run `PYTHONPATH=src python -m civicpulse.dashboard_data data/civicpulse.duckdb app_data`, commit the new files, and the hosted dashboard updates.
- **Not yet built:** the zone engineers' own-zone overdue list for phones (BRD section 6), which needs the time-allowed rules applied to open complaints (R20).