# DuckDB Database Design

Status: DRAFT for approval. Version 0.2.
Based on: BRD LV/DEL/BRD/2026-121 v1.0 and the twelve monthly exports (Nov 2025 to Oct 2026, 31,845 rows).

## 1. Purpose

This document describes the proposed DuckDB database structure for the Kshipra Jal Seva Limited (KJSL) complaints reporting pipeline.

The database will store imported complaint records, set aside invalid records with a reason, keep a history of every load, group complaints into incidents, and produce the daily, weekly and monthly figures the client and the regulator use.

Rules that apply to the whole design:

- **Raw files are never edited** (BRD rule 10). Corrections are rules in code, each with a name, and are recorded on the row they change.
- **Personal data stays in `raw_complaints`.** `consumer` and `mobile` appear in no other table, log, report or screenshot (BRD Annexure A.3, acceptance 7). Raw files stay out of version control.
- **Every row is accounted for.** Each row read ends up loaded (possibly with a stated correction) or set aside with a reason, so per file: rows read = rows loaded + rows set aside (R6, acceptance 1).
- **Reloading a month changes nothing.** A load replaces that month's rows in every table, so there are no duplicates and no lost corrections (R2, acceptance 2).
- **A filed return does not change.** Later loads must not alter an earlier month's figures (R23, acceptance 6).

## 2. Tables

- raw: `raw_complaints`, `raw_targets`
- rejects: `rejected_complaints`
- run log: `pipeline_run_log`
- fact: `fact_complaints`, `fact_incidents`
- dimension: `dim_complaint_type`, `dim_zone`, `dim_status`, `dim_source`, `dim_date`, `dim_sla_target`
- daily: `daily_complaint_summary`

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

Purpose: Store the targets file as received. It is the source for `dim_sla_target`.

Columns:
- `comp_type` – Complaint type.
- `time_allowed_hrs` – Hours allowed, as text.
- `clock` – `WORKING` or `24X7`.
- `source_file` – Name of the targets file.
- `run_id` – Pipeline run that imported it.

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
- `file_month` – First day of the month the file covers.
- `started_at` – Run start time.
- `finished_at` – Run completion time. Null if the run crashed.
- `seconds_taken` – Elapsed time.
- `rows_read` – Rows in the file.
- `rows_loaded` – Rows written to `fact_complaints`.
- `rows_set_aside` – Rows written to `rejected_complaints`.
- `rows_corrected` – Loaded rows that carry a stated correction.
- `balanced` – True when `rows_read = rows_loaded + rows_set_aside`.
- `status` – RUNNING, SUCCESS or FAILED.
- `error_message` – Execution error details, if any, without personal data.

### 2.4 Fact Tables

**Table: `fact_complaints`**

Purpose: Store cleaned, validated complaints, one row per complaint. It holds no name or phone number.

Columns:
- `complaint_key` – Unique internal complaint key.
- `comp_no` – Original complaint number (unique in this table).
- `reg_date_key` – Registration date key.
- `close_date_key` – Closure date key.
- `resolved_date_key` – Resolution date key.
- `complaint_type_key` – Complaint type dimension key.
- `zone_key` – Zone dimension key.
- `status_key` – Status dimension key.
- `source_key` – Registration source dimension key.
- `locality_clean` – Locality, trimmed and upper-cased. Used to group incidents.
- `reg_datetime` – Parsed registration timestamp. The clock starts here (rule 2).
- `close_datetime` – Parsed closure timestamp.
- `resolved_datetime` – Parsed resolution timestamp.
- `clock_stop_datetime` – Time the clock stops. Which timestamp this is depends on open point 1.
- `time_taken_hours` – Hours from registration to `clock_stop_datetime`, counted in working hours or round the clock as `dim_sla_target.clock_type` says.
- `sla_target_hours` – Applicable time allowed.
- `within_sla` – Whether the complaint met its target. Null while open and not yet late.
- `incident_key` – Incident this complaint belongs to (links to `fact_incidents`).
- `is_billing` – True for billing complaints. They are loaded but left out of every measure (rule 4).
- `is_tanker` – True for tanker requests. Kept flagged until open point 5 is answered.
- `corrections` – Corrections applied to this row (section 3.2). Empty if none.
- `source_file` – File of origin.
- `source_row` – Row of origin.
- `run_id` – Pipeline run that loaded it.

**Table: `fact_incidents`**

Purpose: Group complaints of the same type, in the same zone and locality, registered within 6 hours, as one incident (R15). Lets every measure be shown by complaints and by incidents (R16).

Columns:
- `incident_key` – Unique incident key.
- `complaint_type_key` – Complaint type dimension key.
- `zone_key` – Zone dimension key.
- `locality_clean` – Locality shared by the complaints.
- `first_reg_datetime` – Earliest complaint in the incident.
- `last_reg_datetime` – Latest complaint in the incident.
- `complaint_count` – Number of complaints in the incident.
- `resolved_datetime` – When the incident counts as resolved. Definition pending open point 2 (R17 proposes: when its last complaint is resolved).
- `run_id` – Pipeline run that built it.

### 2.5 Dimension Tables

**Table: `dim_complaint_type`** – one row per spelling seen in the files, mapped to a standard name.

- `complaint_type_key`
- `comp_type` – Spelling as received (e.g. `Leak`, `LEAKAGE.`, `Leakage - Main Line`).
- `standardized_name` – Standard name: LEAKAGE, NO WATER, LOW PRESSURE, SEWER OVERFLOW, CONTAMINATED WATER, METER FAULT, BILLING, TANKER REQUEST.
- `is_billing` – True for BILLING. Excluded from every measure.
- `is_test` – True for TEST. Such rows are not complaints and are set aside.

**Table: `dim_zone`** – one row per spelling seen, mapped to a standard zone.

- `zone_key`
- `zone_code` – Spelling as received (e.g. `Z-04`, `ZONE-4`, `Zone 4`, or blank).
- `zone_name` – Standard name: ZONE 1 to ZONE 12 (including ZONE 7A and ZONE 7B) and UNALLOCATED.

**Table: `dim_status`**

- `status_key`
- `status_name` – OPEN, IN PROGRESS, RESOLVED or CLOSED (case-insensitive match on load).

**Table: `dim_source`**

- `source_key`
- `source_name` – APP, PHONE, ZONE OFFICE or CM HELPLINE.

**Table: `dim_date`**

- `date_key`
- `full_date`
- `day`
- `month`
- `month_name`
- `quarter`
- `year`
- `week_number`
- `month_start` – First day of the month. A complaint belongs to its registration month (rule 1).
- `is_working_day` – Monday to Saturday and not a public holiday (R21).
- `is_public_holiday` – From the client's holiday list.

Working hours are 10:00 to 17:30 (rule 3).

**Table: `dim_sla_target`**

- `sla_target_key`
- `complaint_type` – Standard type name.
- `time_allowed_hours`
- `clock_type` – `WORKING` or `24X7`.

Purpose: Store the service-time targets supplied in the targets file. The file has six types (LEAKAGE, NO WATER, LOW PRESSURE, SEWER OVERFLOW, CONTAMINATED WATER, METER FAULT). BILLING and TANKER REQUEST have no target. If the time allowed changed during the year (open point 3), this table needs a validity period.

### 2.6 Daily Aggregate Table

**Table: `daily_complaint_summary`**

Purpose: Daily complaint statistics grouped by date, zone and complaint type (R9). Billing and test rows are excluded.

Columns:
- `summary_date`
- `zone_key`
- `complaint_type_key`
- `registered_count` – Complaints registered that day.
- `resolved_count` – Complaints resolved that day.
- `pending_count` – Complaints still open at the end of the day.
- `oldest_pending_hours` – Age of the oldest open complaint (R14).
- `within_sla_count`
- `late_count`
- `beyond_time_count` – Open complaints past their time allowed (the overdue list, R20).
- `percentage_within_sla` – One decimal place on the dashboard; whole numbers in the regulator's return (rule 8).
- `incidents_started_count` – Incidents whose first complaint was that day.
- `refreshed_at`

The weekly status and the regulator's monthly return are built from this table and `fact_complaints`, and must give the same figures in the same cuts (R22, R24).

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
4. Store failed rows in `rejected_complaints`.
5. Clean and standardise the valid rows, naming each correction.
6. Load them into `fact_complaints`, with the dimension tables.
7. Group complaints into `fact_incidents`.
8. Generate `daily_complaint_summary`.
9. Write the file's counts to `pipeline_run_log` and check they balance.
10. Use the loaded data to prepare the weekly status and the monthly return.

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
