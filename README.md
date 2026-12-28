# CivicOS

Explore NYC 311 requests in the Dashboard and Map Explorer.

Run commands from the project root with your Python environment active:

```sh
python -m pip install -r requirements.txt
python app/db.py
python -m streamlit run app/streamlit_app.py
```

The importer creates missing folders and builds `data/processed/civicos.db`. The included sample has 10,000 records covering only part of October 1, 2026. Reimporting skips existing request IDs; it does not refresh their status.

## Seven-day dataset

Download October 1–7, 2026 from the official NYC Open Data API, then build a separate database:

```sh
python scripts/download_requests.py
python app/db.py --csv data/raw/nyc311_2026-10-01_2026-10-07.csv --db data/processed/civicos_week.db
CIVICOS_DB_PATH=data/processed/civicos_week.db python -m streamlit run app/streamlit_app.py
```

The download script needs `curl` (included on macOS). It checks daily counts and duplicate IDs, then saves a CSV and a metadata file. The verified download contained 78,473 records; the public source may change later. Raw downloads and databases are ignored by Git, so teammates should run these commands themselves.

Both pages default to the latest available day. Expand the date range to view the whole week. The start and end dates are inclusive and use New York local creation dates. Dashboard filters apply to all charts, summary cards, and CSV exports. With Auto selected, the trend chart groups multiple days by date and a single day by hour. You can also choose Hour or Day manually and download the trend. For the original partial-day sample, an optional checkbox excludes its partial final hour from the hourly chart only. The hour filter applies within every selected day. Comparisons use all records in the selected date range. Missing database records must not be interpreted as proof that no complaints occurred.

The small original database remains available: omit `CIVICOS_DB_PATH` to use it. Stop Streamlit before restarting with a different database.

## Display controls

Map Explorer limits displayed points (the earliest matching requests) while reporting the full matching count separately. Its download contains only the displayed points. The 3D view samples points when above its limit. These display limits do not change summary statistics.

The raw-data tab searches request IDs. The table shows up to 1,000 matching rows; its CSV download contains all rows matching the filters and search. The dashboard also reports status counts and coordinate coverage.

## Database compatibility

Both existing chen and shaoyuan SQLite files can be read directly. New databases store the shared source columns and local date. Hour and time-to-close are calculated from timestamps when queried; the importer also fills the extra hour columns when appending to an older chen database. Existing files do not need to be deleted or rebuilt.

Both import command styles work:

```sh
python app/db.py --csv path/to/requests.csv --db path/to/database.db
python app/db.py path/to/requests.csv --output path/to/database.db
```

Run database regression checks from the project root:

```sh
python -m unittest discover -s tests
```

## Later datasets

A one-month demo database inside Docker and an external one-year database are planned. Both can use the same table and queries; `CIVICOS_DB_PATH` selects the file. These datasets and Docker packaging are not included yet.
