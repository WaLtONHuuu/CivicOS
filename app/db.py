import argparse
import csv
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pandas as pd


SAMPLE_CSV = "data/sample/nyc311_2026-10_first10000.csv"
SAMPLE_DB = "data/processed/civicos.db"
FIELDS = ["unique_key", "created_date", "closed_date", "borough",
          "complaint_type", "status", "latitude", "longitude"]
MAP_COORDINATES = "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180"
HOUR = "CAST(substr(created_date, 12, 2) AS INTEGER)"
# julianday 把时间换算成天数；相减再乘 24，就是处理耗时（小时）。
# 从原始时间计算，让两位同学创建的数据库都能使用。
HOURS = "((julianday(closed_date) - julianday(created_date)) * 24)"


def get_db_path():
    return os.path.expanduser(os.environ.get("CIVICOS_DB_PATH", SAMPLE_DB))


def import_sample(csv_path=SAMPLE_CSV, db_path=SAMPLE_DB):
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    with open(csv_path, "r", newline="") as source, closing(sqlite3.connect(db_path)) as conn:
        reader = csv.DictReader(source)
        if not set(FIELDS).issubset(reader.fieldnames or []):
            raise ValueError("CSV is missing required NYC 311 columns.")
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS service_requests (
                    unique_key TEXT PRIMARY KEY NOT NULL,
                    created_date TEXT NOT NULL,
                    closed_date TEXT,
                    borough TEXT,
                    complaint_type TEXT,
                    status TEXT,
                    latitude REAL,
                    longitude REAL,
                    local_date TEXT NOT NULL
                )
            """)
            # 旧版 chen 数据库还要求写入 hour；保留旧列，不删除已有数据。
            columns = [row[1] for row in conn.execute("PRAGMA table_info(service_requests)")]
            fields = FIELDS + ["local_date"]
            for name in ("hour", "hours"):
                if name in columns:
                    fields.append(name)
            marks = ", ".join("?" for field in fields)
            sql = f"INSERT INTO service_requests ({', '.join(fields)}) VALUES ({marks}) ON CONFLICT(unique_key) DO NOTHING"
            inserted = 0
            for line, row in enumerate(reader, start=2):
                values = {field: (row[field] or "").strip() or None for field in FIELDS}
                if not values["unique_key"] or not values["created_date"]:
                    raise ValueError(f"Missing ID or creation time at CSV line {line}.")
                for field in ("created_date", "closed_date"):
                    if values[field]:
                        timestamp = datetime.fromisoformat(values[field])
                        if timestamp.tzinfo is not None:
                            timestamp = timestamp.astimezone(ZoneInfo("America/New_York"))
                        values[field] = timestamp.replace(tzinfo=None).isoformat()
                created = datetime.fromisoformat(values["created_date"])
                values["local_date"] = created.date().isoformat()
                values["hour"] = created.hour
                values["hours"] = None
                if values["closed_date"]:
                    closed = datetime.fromisoformat(values["closed_date"])
                    values["hours"] = (closed - created).total_seconds() / 3600
                for field, bound in (("latitude", 90), ("longitude", 180)):
                    try:
                        number = float(values[field])
                        values[field] = number if -bound <= number <= bound else None
                    except (TypeError, ValueError):
                        values[field] = None
                cursor = conn.execute(sql, [values[field] for field in fields])
                inserted += cursor.rowcount
            conn.execute("CREATE INDEX IF NOT EXISTS requests_by_date ON service_requests(local_date, borough, complaint_type)")
        total = conn.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
    print(f"Inserted {inserted:,} new rows. {total:,} requests in {db_path}")
    return inserted


def read_query(sql, params=()):
    path = get_db_path()
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Database not found: {path}. Run python app/db.py from the project folder.")
    # mode=ro 只读，避免路径写错时悄悄创建一个空数据库。
    with closing(sqlite3.connect("file:" + quote(os.path.abspath(path)) + "?mode=ro", uri=True)) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def date_filter(start_date=None, end_date=None):
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("Start date must be on or before end date.")
    sql, params = "", []
    if start_date is not None:
        sql += " AND local_date >= ?"
        params.append(str(start_date))
    if end_date is not None:
        sql += " AND local_date <= ?"
        params.append(str(end_date))
    return sql, params


def get_data_info():
    return read_query(f"""
        SELECT COUNT(*) AS total, MIN(created_date) AS first_record,
               MAX(created_date) AS last_record,
               COUNT(CASE WHEN {MAP_COORDINATES} THEN 1 END) AS geocoded
        FROM service_requests
    """).iloc[0].to_dict()


def get_date_bounds():
    row = read_query("SELECT MIN(local_date) AS first, MAX(local_date) AS last FROM service_requests").iloc[0]
    return row["first"], row["last"]


def map_filter(borough, complaint_type, start_date=None, end_date=None):
    dates, params = date_filter(start_date, end_date)
    where = " WHERE 1=1" + dates
    if borough != "All":
        where += " AND borough = ?"
        params.append(borough)
    if complaint_type != "All":
        where += " AND complaint_type = ?"
        params.append(complaint_type)
    return where, params


def get_map_boroughs(start_date=None, end_date=None):
    return get_boroughs(start_date, end_date)


def get_map_complaint_types(borough, start_date=None, end_date=None):
    where, params = map_filter(borough, "All", start_date, end_date)
    return read_query("SELECT DISTINCT complaint_type FROM service_requests" + where
                      + " AND complaint_type IS NOT NULL ORDER BY complaint_type", params)["complaint_type"].tolist()


def get_map_counts(borough, complaint_type, start_date=None, end_date=None):
    where, params = map_filter(borough, complaint_type, start_date, end_date)
    row = read_query(f"SELECT COUNT(*) AS total, COUNT(CASE WHEN {MAP_COORDINATES} THEN 1 END) AS geocoded FROM service_requests"
                     + where, params).iloc[0]
    return int(row["total"]), int(row["geocoded"])


def get_map_preview(borough, complaint_type, start_date, end_date, limit):
    where, params = map_filter(borough, complaint_type, start_date, end_date)
    sql = "SELECT unique_key, created_date, latitude, longitude, borough, complaint_type FROM service_requests"
    return read_query(sql + where + " AND " + MAP_COORDINATES
                      + " ORDER BY created_date, unique_key LIMIT ?", [*params, limit])


def get_boroughs(start_date=None, end_date=None):
    dates, params = date_filter(start_date, end_date)
    return read_query("SELECT DISTINCT borough FROM service_requests WHERE borough IS NOT NULL"
                      + dates + " ORDER BY borough", params)["borough"].tolist()


def selected_values(column, values):
    if not values:
        return "0"
    marks = ", ".join("?" for value in values)
    return f"{column} IN ({marks})"


def get_statuses(boroughs, start_date=None, end_date=None):
    dates, params = date_filter(start_date, end_date)
    sql = "SELECT DISTINCT status FROM service_requests WHERE " + selected_values("borough", boroughs)
    return read_query(sql + dates + " AND status IS NOT NULL ORDER BY status", [*boroughs, *params])["status"].tolist()


def dashboard_filter(boroughs, statuses, start_hour, end_hour, start_date=None, end_date=None):
    sql = (" WHERE " + selected_values("borough", boroughs)
           + " AND " + selected_values("status", statuses)
           + f" AND {HOUR} BETWEEN ? AND ?")
    dates, params = date_filter(start_date, end_date)
    return sql + dates, [*boroughs, *statuses, start_hour, end_hour, *params]


def get_complaint_types(boroughs, statuses, start_hour, end_hour, start_date=None, end_date=None):
    where, params = dashboard_filter(boroughs, statuses, start_hour, end_hour, start_date, end_date)
    sql = "SELECT DISTINCT complaint_type FROM service_requests" + where
    return read_query(sql + " AND complaint_type IS NOT NULL ORDER BY complaint_type", params)["complaint_type"].tolist()


def get_dashboard_requests(boroughs, statuses, start_hour, end_hour, complaint_type, start_date=None, end_date=None):
    where, params = dashboard_filter(boroughs, statuses, start_hour, end_hour, start_date, end_date)
    if complaint_type != "All":
        where += " AND complaint_type = ?"
        params.append(complaint_type)
    sql = f"SELECT {', '.join(FIELDS)}, {HOUR} AS hour, {HOURS} AS hours FROM service_requests"
    return read_query(sql + where + " ORDER BY created_date, unique_key", params)


def get_dashboard_baseline(start_date=None, end_date=None):
    dates, params = date_filter(start_date, end_date)
    totals = read_query(f"""
        SELECT COUNT(*) AS total, COUNT(CASE WHEN status = 'Closed' THEN 1 END) AS closed,
               COUNT(CASE WHEN status = 'Closed' AND {HOURS} >= 0 THEN 1 END) AS timed,
               MIN(created_date) AS first_created, MAX(created_date) AS last_created
        FROM service_requests WHERE 1=1
    """ + dates, params).iloc[0]
    timed = int(totals["timed"])
    median = None
    if timed:
        # 中位数：排序后只取中间的一条或两条，不把所有结案数据读进 Python。
        middle = read_query(f"SELECT {HOURS} AS hours FROM service_requests WHERE status = 'Closed' AND {HOURS} >= 0"
                            + dates + " ORDER BY hours LIMIT ? OFFSET ?",
                            [*params, 2 if timed % 2 == 0 else 1, (timed - 1) // 2])
        median = middle["hours"].mean()
    return {"total": totals["total"], "rate": totals["closed"] / totals["total"] * 100 if totals["total"] else 0,
            "median": median, "first_created": totals["first_created"], "last_created": totals["last_created"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    # 同时接受两个分支原来的命令写法。
    parser.add_argument("csv_path", nargs="?")
    parser.add_argument("--csv")
    parser.add_argument("--db", "--output", default=SAMPLE_DB)
    args = parser.parse_args()
    if args.csv and args.csv_path:
        parser.error("Use either a positional CSV path or --csv, not both.")
    import_sample(args.csv or args.csv_path or SAMPLE_CSV, args.db)
