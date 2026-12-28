"""更新数据库：补上新的投诉，并刷新旧投诉的结案状态。可以重复运行。"""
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
KEEP_DAYS = 90  # 只保留最近多少天的投诉明细；改成 None 就全部保留
OVERLAP = timedelta(days=3)  # 官网有时晚几天才补上记录，所以每次多往回查 3 天


def fetch(params):
    url = API + "?" + urlencode(params)
    text = subprocess.check_output(
        ["curl", "-fLsS", "--retry", "3", "--max-time", "180", url], encoding="utf-8")
    return json.loads(text)


def fetch_rows(where):
    # 一次最多取 50,000 条，取满了就继续取下一页。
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
    # 空值在返回结果里没有对应的键，row.get 会得到 None，也就是数据库里的 NULL。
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
    """更新旧投诉：since 之后结案的，把状态和结案时间改成最新的。"""
    rows = fetch_rows(f"closed_date >= '{since}T00:00:00' "
                      f"AND created_date >= '{first_day}T00:00:00' "
                      f"AND created_date < '{before_day}T00:00:00'")
    with conn:
        conn.executemany("UPDATE service_requests SET status = :status, "
                         "closed_date = :closed_date WHERE unique_key = :unique_key", rows)
    return len(rows)


def save_day(conn, day):
    """下载一整天的投诉：新编号就插入，已有的就覆盖成最新内容。"""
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
        # 这一天已经下载完整，可以放心用明细重算当天的每日汇总。
        conn.execute("DELETE FROM daily_category_counts WHERE date = ?", (str(day),))
        conn.execute("""
            INSERT INTO daily_category_counts
            SELECT local_date, COALESCE(borough, 'Unspecified'),
                   COALESCE(complaint_type, 'Unspecified'), COUNT(*)
            FROM service_requests WHERE local_date = ? GROUP BY 1, 2, 3
        """, (str(day),))
    return len(rows)


def delete_old_details(conn):
    """删掉太旧的投诉明细。每日汇总不删，预测和异常检测还要用。"""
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

        # 官网最新那一天通常还没收录完，所以只更新到它的前一天。
        newest = fetch({"$select": "max(created_date) AS newest"})[0]["newest"]
        end = date.fromisoformat(newest[:10])
        day = max(first, last - OVERLAP)

        # 第 1 步：旧投诉。从上次更新的时间查起；第一次运行时从明细的最后一天查起。
        previous = conn.execute("SELECT MAX(run_at) FROM update_log").fetchone()[0]
        since = date.fromisoformat(previous[:10]) if previous else last
        rechecked = refresh_closed(conn, since - OVERLAP, first, day)
        print(f"Rechecked {rechecked:,} older closed requests.", flush=True)

        # 第 2 步：新投诉。一天一天保存，中途断了，下次会接着来。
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
