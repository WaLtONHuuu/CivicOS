# CivicOS

Explore NYC 311 requests with a date-filtered dashboard and map.
Run commands from the project root with your Python environment active:

```sh
python -m pip install -r requirements.txt
```

## Main dataset: latest 90 complete source dates

```sh
python Database/create_database.py
python Database/update_data.py
CIVICOS_DB_PATH=Database/civicos.db python -m streamlit run app/streamlit_app.py
```

On Windows PowerShell, replace the last command with:

```powershell
$env:CIVICOS_DB_PATH = "Database/civicos.db"
python -m streamlit run app/streamlit_app.py
```

The first command creates the database and loads the included sample. The updater then downloads the 90 dates preceding the source's newest date, checks each day's count and IDs, and removes details outside that window. It keeps daily aggregates for forecasting. The initial download takes time; after interruption, rerun the updater to resume. Start the website after the update completes.

For later updates, run only `python Database/update_data.py`. Recently downloaded days are refreshed, and older recently closed requests are rechecked. Older Open-to-In-Progress changes can still be missed. Dates are New York local creation dates, and source records may be revised later.

The website still defaults to the small sample database if `CIVICOS_DB_PATH` is not set. Stop Streamlit before changing this variable and restarting.

## Small offline sample

```sh
python app/db.py
python -m streamlit run app/streamlit_app.py
```

Unset any previously exported `CIVICOS_DB_PATH` first. This builds `data/processed/civicos.db` from the included 10,000-row CSV, which covers only part of October 1, 2026. Reimporting the sample skips existing request IDs; it does not refresh their statuses.

Existing sample and seven-day databases can still be read by setting `CIVICOS_DB_PATH` to their paths. Both the app importer and the Database scripts support the legacy extra `hour` and `hours` columns.

## Optional CSV download

The separate script below also downloads 90 dates, but saves a CSV rather than directly updating the main database. You do not need to run both download routes.

```sh
python scripts/download_requests.py
python app/db.py --csv data/raw/nyc311_latest_90_days.csv --db data/processed/civicos_90days.db
CIVICOS_DB_PATH=data/processed/civicos_90days.db python -m streamlit run app/streamlit_app.py
```

The importer also accepts `python app/db.py path/to/requests.csv --output path/to/database.db`. Downloads and database files are ignored by Git.

## Using the pages

Both pages default to the latest stored day. Start and end dates are inclusive. Dashboard filters apply to statistics, charts and exports. Auto groups multiple days by date and one day by hour; Hour and Day can also be selected manually. The hour filter applies within every selected day. Comparisons use all records in the selected date range.

Map Explorer counts every matching request but displays only the earliest points up to its limit. Its download includes the displayed points. The 3D chart uses a fixed random sample when above its limit. These display limits do not change statistics.

The raw-data tab supports request ID search. The table shows up to 1,000 rows; the download includes all matching rows. Zero in a trend means no matching stored records, not proof that no complaints occurred. The partial sample's final hour can be excluded from the hourly chart only.

## Data checks and tests

The `detail_coverage` view includes completely missing days. `detail_downloads` records independent source counts and completed downloads for the intended window; an unknown count or unfinished download must not be treated as zero. See [Database/README.md](Database/README.md) for checking coverage and optional longer history.

```sh
python -m unittest discover -s Database
```

These tests use temporary databases and a simulated API. They do not download data or change your working database.

## Later work

Forecasting, anomaly detection, and Docker packaging remain to be implemented. The planned one-month Docker demo and external annual database are separate from the current rolling 90-day detail store. The dashboard still loads filtered details into pandas, so wide ranges need more memory.
