# CivicOS database

This folder builds the SQLite database behind the CivicOS website. It holds two kinds of data:

- individual 311 requests from the last 90 days, for the dashboard and map
- daily counts for those dates, plus optional older history for training the forecast model

The generated database (`civicos.db`) is ignored by Git. Its size depends on the selected dates; everyone builds their own copy.

## Setup

Run these from the project root. If `py` doesn't work, use `python`.

```sh
python Database/create_database.py
python Database/update_data.py
```

The first command creates the database and loads the sample. The second fills the complete 90-date window ending before the newest source date, even when the sample starts later than the window. It downloads each date separately and resumes completed dates after interruption. The source's newest date is excluded; older dates can still receive revisions later.

For optional older daily aggregates, run `python Database/download_history.py` before creating the database. That script currently covers December 1, 2024 through November 30, 2026. It does not download individual requests. The rolling updater adds newer aggregates.

You don't need to install anything for these scripts, but they do need internet access and `curl`, which comes with Windows 10 and macOS.

To open the website on macOS/Linux, from the project root:

```sh
CIVICOS_DB_PATH=Database/civicos.db python -m streamlit run app/streamlit_app.py
```

On Windows PowerShell:

```sh
$env:CIVICOS_DB_PATH = "Database/civicos.db"
py -m streamlit run app/streamlit_app.py
```

If you skip the first line, the site looks for `data/processed/civicos.db` instead.

## Keeping it up to date

Run `py Database/update_data.py` whenever you want newer data. It adds new requests, updates older ones that have since been closed, and deletes requests older than 90 days. Daily counts are never deleted. To keep more or fewer days, change `KEEP_DAYS` at the top of the script.

If the download gets interrupted, just run it again. If source counts disagree, the batch is re-read at most three times and is not saved unless counts and unique IDs agree. `detail_downloads` remembers completed dates, including dates with zero requests. The most recent four source dates are refreshed on every run. Keep the website closed during a large update to avoid database lock contention.

One limitation: if an older request changes from Open to In Progress but isn't closed yet, we won't pick that up.

To update every day at noon on Windows, run this once in PowerShell from the project root:

```sh
schtasks /Create /TN "CivicOS Update" /TR "$PWD\Database\update_data.bat" /SC DAILY /ST 12:00
```

The output goes to `Database/update_log.txt`. To stop the daily updates, run `schtasks /Delete /TN "CivicOS Update"`.

If your database was made with an older version of these scripts, stop the website and run `py Database/shrink_database.py` once to make the file smaller.

## What's in the database

| Name | One row is |
| --- | --- |
| `service_requests` | one 311 request |
| `daily_category_counts` | the number of requests for one day, borough and complaint type |
| `daily_demand` (view) | the number of requests for one day and borough |
| `anomaly_events` | one unusual day (empty for now) |
| `data_metadata` | the source and date range of a table |
| `detail_coverage` (view) | every date in the planned window, including missing days, next to its source count |
| `detail_downloads` | the independently checked source count and completion time for each planned date |
| `update_log` | one run of `update_data.py` |

The columns are listed in `schema.sql`. A few things to know before using the data:

- All request dates are in New York time.
- Some requests have no coordinates. Count them in totals, but leave them off the map.
- If there were no complaints of some type on a day, `daily_category_counts` has no row for it. Fill in the zeros yourself before training or plotting.
- `borough` is sometimes `Unspecified`. Drop those rows when training by borough.
- `PLUMBING` and `Plumbing` both exist as complaint types, and so do `ELEVATOR` and `Elevator`. We haven't checked whether they mean the same thing, so they're kept separate.
- Don't use the 10,000-row sample for daily totals. It stops at 8:07 pm on October 1.

## Example queries

Daily totals for one borough, for forecasting:

```sql
SELECT date, request_count FROM daily_demand
WHERE borough = ? ORDER BY date;
```

History of one complaint type, for anomaly detection:

```sql
SELECT date, request_count FROM daily_category_counts
WHERE borough = ? AND complaint_type = ? ORDER BY date;
```

Map points for one day, borough and complaint type:

```sql
SELECT unique_key, latitude, longitude FROM service_requests
WHERE local_date = ? AND borough = ? AND complaint_type = ?
  AND latitude IS NOT NULL AND longitude IS NOT NULL;
```

Days where our requests do not match the last checked source count:

```sql
SELECT * FROM detail_coverage
WHERE official_count IS NULL OR detail_count <> official_count;
```

Also check unfinished downloads:

```sql
SELECT date FROM detail_downloads WHERE downloaded_at IS NULL;
```

A successful update should leave no mismatches or unfinished dates. Counts are snapshots, not a live connection to the source. During an update, a NULL count means it has not been checked yet. The ledger is separate from aggregates computed from local requests, so deleting local data cannot make the comparison silently agree. Once a download window is established, deliberately discarded older details are excluded from this check.

Source edits after the snapshot can cause differences during a new independent check. Re-download affected dates before using their totals for model training.

## Tests

```sh
python -m unittest discover -s Database
```

## Legacy files

Both initial import and updates explicitly name their columns. If a legacy database has `hour` and `hours`, they are populated too. Use `--db path/to/database.db` to select an existing file. Running the updater deliberately replaces the retained days with source snapshots and prunes out-of-window details; keep the small demo file separate if you want to preserve it.
