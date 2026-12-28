# CivicOS database

This folder builds the SQLite database behind the CivicOS website. It holds two kinds of data:

- individual 311 requests from the last 90 days, for the dashboard and map
- daily counts going back to December 2024, for training the forecast model

The database itself (`civicos.db`) isn't in Git because it's about 200 MB, so everyone builds their own copy.

## Setup

Run these from the project root. If `py` doesn't work, use `python`.

```sh
py Database/download_history.py
py Database/create_database.py
py Database/update_data.py
```

The first script downloads the daily counts. The second creates the database and loads those counts plus the 10,000-row sample. The third downloads the rest of the requests, up to the last complete day. That one takes a while the first time.

You don't need to install anything for these scripts, but they do need internet access and `curl`, which comes with Windows 10 and macOS.

To open the website with this database (PowerShell):

```sh
$env:CIVICOS_DB_PATH = "Database/civicos.db"
py -m streamlit run app/streamlit_app.py
```

If you skip the first line, the site looks for `data/processed/civicos.db` instead.

## Keeping it up to date

Run `py Database/update_data.py` whenever you want newer data. It adds new requests, updates older ones that have since been closed, and deletes requests older than 90 days. Daily counts are never deleted. To keep more or fewer days, change `KEEP_DAYS` at the top of the script.

If the download gets interrupted, just run it again.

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
| `detail_coverage` (view) | the requests we have for a day next to the official count |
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

Days where our requests don't match the official count:

```sql
SELECT * FROM detail_coverage
WHERE official_count IS NULL OR detail_count <> official_count;
```

A difference of a few requests is normal, because the city keeps editing its data.

## Tests

```sh
cd Database
py -m unittest
```
