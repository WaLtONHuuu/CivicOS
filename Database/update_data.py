"""Add new requests and update old ones that have been closed. Safe to run more than once."""
import argparse
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

from create_database import DEFAULT_DB, FIELDS, SCHEMA, clean_coordinate, save_metadata

API = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
LIMIT = 50000
KEEP_DAYS = 90  # days of requests to keep, or None to keep everything
OVERLAP = timedelta(days=3)  # some records show up a few days late


def fetch(params):
    url = API + "?" + urlencode(params)
    text = subprocess.check_output(
        ["curl", "-fLsS", "--retry", "3", "--max-time", "180", url], encoding="utf-8")
    return json.loads(text)


def fetch_rows(where):
    # The API returns at most LIMIT rows at a time, so keep asking until we have them all.
    rows = []
    while True:
        page = fetch({"$select": ", ".join(FIELDS), "$where": where,
                      "$order": "unique_key", "$limit": LIMIT, "$offset": len(rows)})
        rows += page
        if len(page) < LIMIT:
            break
    expected = int(fetch({"$select": "count(*) AS total", "$where": where})[0]["total"])
    if len(rows) != expected:
        raise ValueError("Source changed during download. Please run again.")
    return [clean(row) for row in rows]


def clean(row):
    # The API leaves out empty fields. row.get turns those into None, which is NULL in SQLite.
    row = {field: row.get(field) for field in FIELDS}
    created = datetime.fromisoformat(row["created_date"])
    row["created_date"] = created.isoformat()
    if row["closed_date"]:
        row["closed_date"] = datetime.fromisoformat(row["closed_date"]).isoformat()
    row["latitude"] = clean_coordinate(row["latitude"], 90)
    row["longitude"] = clean_coordinate(row["longitude"], 180)
    row["local_date"] = created.date().isoformat()
    return row


def count_rows(conn):
    return conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]


def refresh_closed(conn, since, first_day, before_day):
    """Update older requests that were closed on or after `since`."""
    rows = fetch_rows(f"closed_date >= '{since}T00:00:00' "
                      f"AND created_date >= '{first_day}T00:00:00' "
                      f"AND created_date < '{before_day}T00:00:00'")
    with conn:
        conn.executemany("UPDATE service_requests SET status = :status, "
                         "closed_date = :closed_date WHERE unique_key = :unique_key", rows)
    return len(rows)


def save_day(conn, day):
    """Download one full day. New requests are added, existing ones are overwritten."""
    rows = fetch_rows(f"created_date >= '{day}T00:00:00' "
                      f"AND created_date < '{day + timedelta(days=1)}T00:00:00'")
    with conn:
        conn.executemany("""
            INSERT INTO service_requests VALUES
                (:unique_key, :created_date, :closed_date, :borough, :complaint_type,
                 :status, :latitude, :longitude, :local_date)
            ON CONFLICT(unique_key) DO UPDATE SET
                created_date = excluded.created_date, closed_date = excluded.closed_date,
                borough = excluded.borough, complaint_type = excluded.complaint_type,
                status = excluded.status, latitude = excluded.latitude,
                longitude = excluded.longitude, local_date = excluded.local_date
        """, rows)
        # We have the whole day now, so its daily counts can be redone from the requests.
        conn.execute("DELETE FROM daily_category_counts WHERE date = ?", (str(day),))
        conn.execute("""
            INSERT INTO daily_category_counts
            SELECT local_date, COALESCE(borough, 'Unspecified'),
                   COALESCE(complaint_type, 'Unspecified'), COUNT(*)
            FROM service_requests WHERE local_date = ? GROUP BY 1, 2, 3
        """, (str(day),))
    return len(rows)


def delete_old_details(conn):
    """Delete old requests. The daily counts stay, since forecasting needs them."""
    if KEEP_DAYS is None:
        return 0
    last = conn.execute("SELECT MAX(local_date) FROM service_requests").fetchone()[0]
    if last is None:
        return 0
    first_kept = date.fromisoformat(last) - timedelta(days=KEEP_DAYS - 1)
    with conn:
        cursor = conn.execute("DELETE FROM service_requests WHERE local_date < ?", (str(first_kept),))
    return cursor.rowcount


def update(db_path=DEFAULT_DB):
    if not os.path.isfile(db_path):
        raise SystemExit("Database not found. Run create_database.py first.")
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print("Update started", run_at, flush=True)
    with closing(sqlite3.connect(db_path, timeout=30)) as conn:
        with open(SCHEMA, "r", encoding="utf-8") as file:
            conn.executescript(file.read())
        first, last = conn.execute(
            "SELECT MIN(local_date), MAX(local_date) FROM service_requests").fetchone()
        if first is None:
            raise SystemExit("Database is empty. Run create_database.py first.")
        first, last = date.fromisoformat(first), date.fromisoformat(last)
        before = count_rows(conn)

        # The newest day is usually incomplete, so stop at the day before.
        newest = fetch({"$select": "max(created_date) AS newest"})[0]["newest"]
        end = date.fromisoformat(newest[:10])
        day = max(first, last - OVERLAP)

        # Older requests: check what closed since the last update.
        # On the first run there is no last update, so start from the last day we have.
        previous = conn.execute("SELECT MAX(run_at) FROM update_log").fetchone()[0]
        since = date.fromisoformat(previous[:10]) if previous else last
        rechecked = refresh_closed(conn, since - OVERLAP, first, day)
        print(f"Rechecked {rechecked:,} older closed requests.", flush=True)

        # New requests. Each day is saved on its own, so a failed run can pick up where it stopped.
        while day < end:
            print(day, f"{save_day(conn, day):,}", flush=True)
            day += timedelta(days=1)

        new_rows = count_rows(conn) - before
        deleted = delete_old_details(conn)
        with conn:
            last = conn.execute("SELECT MAX(local_date) FROM service_requests").fetchone()[0]
            conn.execute("INSERT INTO update_log VALUES (?, ?, ?, ?)",
                         (run_at, last, new_rows, rechecked))
            for table, column in (("service_requests", "local_date"),
                                  ("daily_category_counts", "date")):
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                save_metadata(conn, table, column,
                              {"row_count": count, "downloaded_at_utc": run_at})
    print(f"Done. {new_rows:,} new requests, {deleted:,} old ones deleted. Data now ends on {last}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    update(parser.parse_args().db)
