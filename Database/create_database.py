"""Create the CivicOS database and load the CSV files into it. Safe to run more than once."""
import argparse
import csv
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime

SOURCE = "NYC Open Data erm2-nwe9"
HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "..", "data", "sample", "nyc311_2026-10_first10000")
SCHEMA = os.path.join(HERE, "schema.sql")
DEFAULT_DB = os.path.join(HERE, "civicos.db")
DETAILS_CSV = SAMPLE + ".csv"
DETAILS_META = SAMPLE + ".metadata.json"
HISTORY_CSV = os.path.join(HERE, "daily_history.csv")
FIELDS = ["unique_key", "created_date", "closed_date", "borough",
          "complaint_type", "status", "latitude", "longitude"]


def read_meta(path):
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def clean_coordinate(text, limit):
    # Bad coordinates become NULL. The request still counts, it just won't show on the map.
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return number if -limit <= number <= limit else None


def load_details(conn, csv_path):
    rows = []
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as file:
        for line in csv.DictReader(file):
            row = {field: line[field].strip() or None for field in FIELDS}
            created = datetime.fromisoformat(row["created_date"])
            row["created_date"] = created.isoformat()
            if row["closed_date"]:
                row["closed_date"] = datetime.fromisoformat(row["closed_date"]).isoformat()
            row["latitude"] = clean_coordinate(row["latitude"], 90)
            row["longitude"] = clean_coordinate(row["longitude"], 180)
            row["local_date"] = created.date().isoformat()
            rows.append(row)
    before = conn.total_changes
    write_details(conn, rows)
    return conn.total_changes - before


def write_details(conn, rows, replace=False):
    # 明确指定列名，不依赖两种旧数据库的列数和排列顺序。
    columns = [item[1] for item in conn.execute("PRAGMA table_info(service_requests)")]
    fields = FIELDS + ["local_date"]
    for field in ("hour", "hours"):
        if field in columns:
            fields.append(field)
    for row in rows:
        created = datetime.fromisoformat(row["created_date"])
        row["hour"] = created.hour
        row["hours"] = None
        if row["closed_date"]:
            closed = datetime.fromisoformat(row["closed_date"])
            row["hours"] = (closed - created).total_seconds() / 3600
    sql = (f"INSERT INTO service_requests ({', '.join(fields)}) VALUES ("
           + ", ".join(":" + field for field in fields) + ") ON CONFLICT(unique_key) ")
    if replace:
        sql += "DO UPDATE SET " + ", ".join(f"{field}=excluded.{field}" for field in fields if field != "unique_key")
    else:
        sql += "DO NOTHING"
    conn.executemany(sql, rows)


def load_history(conn, csv_path):
    with open(csv_path, "r", encoding="utf-8", newline="") as file:
        rows = [(r["date"], r["borough"], r["complaint_type"], int(r["request_count"]))
                for r in csv.DictReader(file)]
    if not rows:
        raise ValueError("History CSV is empty.")
    dates = [row[0] for row in rows]
    # Clear the same date range first so a second run doesn't double the counts.
    conn.execute("DELETE FROM daily_category_counts WHERE date BETWEEN ? AND ?",
                 (min(dates), max(dates)))
    conn.executemany("INSERT INTO daily_category_counts VALUES (?, ?, ?, ?)", rows)
    return len(rows)


def save_metadata(conn, table, date_column, meta):
    # The table and column names come from create() below, never from user input.
    first, last, count = conn.execute(
        f"SELECT MIN({date_column}), MAX({date_column}), COUNT(*) FROM {table}").fetchone()
    # Only trust the download time if the row counts match.
    snapshot = meta.get("downloaded_at_utc") if meta.get("row_count") == count else None
    conn.execute("INSERT OR REPLACE INTO data_metadata VALUES (?, ?, ?, ?, ?, ?)",
                 (table, SOURCE, snapshot, first, last, count))


def create(db_path=DEFAULT_DB, details_csv=DETAILS_CSV, details_meta=DETAILS_META,
           history_csv=HISTORY_CSV):
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with open(SCHEMA, "r", encoding="utf-8") as file:
        schema = file.read()
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(schema)
        with conn:  # roll back if anything fails
            print(f"Inserted {load_details(conn, details_csv):,} new requests.")
            if os.path.isfile(history_csv):
                print(f"Loaded {load_history(conn, history_csv):,} daily category rows.")
            else:
                print("No daily_history.csv yet. Run download_history.py, then run this again.")
            save_metadata(conn, "service_requests", "local_date", read_meta(details_meta))
            save_metadata(conn, "daily_category_counts", "date",
                          read_meta(history_csv + ".metadata.json"))
        for row in conn.execute("SELECT table_name, min_date, max_date, row_count FROM data_metadata"):
            print(row)
    print("Database:", os.path.abspath(db_path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--details", default=DETAILS_CSV)
    parser.add_argument("--details-meta", default=DETAILS_META)
    args = parser.parse_args()
    create(args.db, args.details, args.details_meta)
