"""Add new requests and update old ones that have been closed. Safe to run more than once."""
import argparse
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

from create_database import DEFAULT_DB, FIELDS, SCHEMA, clean_coordinate, save_metadata, write_details

API = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
LIMIT = 10000
KEEP_DAYS = 90  # days of requests to keep, or None to keep everything
OVERLAP = timedelta(days=3)  # some records show up a few days late


def fetch(params):
    url = API + "?" + urlencode(params)
    text = subprocess.check_output(
        ["curl", "-fLsS", "--retry", "3", "--max-time", "180",
         "-H", "Cache-Control: no-cache", url], encoding="utf-8")
    return json.loads(text)


def fetch_rows(where):
    # The API returns at most LIMIT rows at a time, so keep asking until we have them all.
    # 接口正在刷新时，明细和总数可能短暂不一致；最多重新读取三次。
    for attempt in range(3):
        rows = []
        page_where = where
        while True:
            page = fetch({"$select": ", ".join(FIELDS), "$where": page_where,
                          "$order": "created_date, unique_key", "$limit": LIMIT})
            rows += page
            if len(page) < LIMIT:
                break
            # 下一页从上一页最后一条的时间和 ID 之后开始，不依赖容易过时的 offset 页。
            last = page[-1]
            created = last["created_date"].replace("'", "''")
            key = last["unique_key"].replace("'", "''")
            next_where = (where + f" AND (created_date > '{created}' OR "
                          f"(created_date = '{created}' AND unique_key > '{key}'))")
            if next_where == page_where:
                raise ValueError("Source page did not advance. Please run again.")
            page_where = next_where
        expected = int(fetch({"$select": "count(*) AS total", "$where": where})[0]["total"])
        unique = len({row["unique_key"] for row in rows})
        if len(rows) == unique == expected:
            return [clean(row) for row in rows]
        print(f"Count mismatch: {len(rows)} rows, {unique} IDs, expected {expected}; attempt {attempt + 1}/3.", flush=True)
    raise ValueError("Source counts still disagree after three attempts. Nothing from this batch was saved; run again later.")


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
    columns = [item[1] for item in conn.execute("PRAGMA table_info(service_requests)")]
    sql = "UPDATE service_requests SET status = :status, closed_date = :closed_date"
    if "hours" in columns:
        sql += ", hours = :hours"
        for row in rows:
            created = datetime.fromisoformat(row["created_date"])
            closed = datetime.fromisoformat(row["closed_date"])
            row["hours"] = (closed - created).total_seconds() / 3600
    with conn:
        conn.executemany(sql + " WHERE unique_key = :unique_key", rows)
    return len(rows)


def save_day(conn, day):
    """Download one full day. New requests are added, existing ones are overwritten."""
    rows = fetch_rows(f"created_date >= '{day}T00:00:00' "
                      f"AND created_date < '{day + timedelta(days=1)}T00:00:00'")
    with conn:
        # 这是完整一天的快照，删除源站已撤回的旧行，避免只增不减。
        conn.execute("DELETE FROM service_requests WHERE local_date = ?", (str(day),))
        write_details(conn, rows, replace=True)
        # We have the whole day now, so its daily counts can be redone from the requests.
        conn.execute("DELETE FROM daily_category_counts WHERE date = ?", (str(day),))
        conn.execute("""
            INSERT INTO daily_category_counts
            SELECT local_date, COALESCE(borough, 'Unspecified'),
                   COALESCE(complaint_type, 'Unspecified'), COUNT(*)
            FROM service_requests WHERE local_date = ? GROUP BY 1, 2, 3
        """, (str(day),))
        conn.execute("INSERT OR REPLACE INTO detail_downloads VALUES (?, ?, ?)",
                     (str(day), len(rows), datetime.now(timezone.utc).isoformat(timespec="seconds")))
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
        before = count_rows(conn)
        newest = fetch({"$select": "max(created_date) AS newest"})[0]["newest"]
        end = date.fromisoformat(newest[:10])  # 不包含源站最新的、不完整的一天
        if KEEP_DAYS is None and first is None:
            raise SystemExit("For unlimited history, import an initial CSV first.")
        start = end - timedelta(days=KEEP_DAYS) if KEEP_DAYS else date.fromisoformat(first)
        recent = end - OVERLAP - timedelta(days=1)

        # 先列出应当存在的每一天；整天漏掉也会出现在完整性检查中。
        with conn:
            conn.execute("DELETE FROM detail_downloads WHERE date < ? OR date >= ?", (str(start), str(end)))
            day = start
            while day < end:
                conn.execute("INSERT OR IGNORE INTO detail_downloads(date) VALUES (?)", (str(day),))
                day += timedelta(days=1)
        saved = dict(conn.execute("SELECT date, downloaded_at FROM detail_downloads"))
        counts = {row[0]: row[1:] for row in conn.execute("SELECT * FROM detail_coverage")}
        previous = conn.execute("SELECT MAX(run_at) FROM update_log").fetchone()[0]
        rechecked = 0
        if previous:
            since = date.fromisoformat(previous[:10]) - OVERLAP
            rechecked = refresh_closed(conn, since, start, recent)
        print(f"Rechecked {rechecked:,} older closed requests.", flush=True)

        day = start
        while day < end:
            local, official = counts[str(day)]
            if not saved[str(day)] or local != official or day >= recent:
                print(day, f"{save_day(conn, day):,}", flush=True)
            day += timedelta(days=1)

        new_rows = count_rows(conn) - before
        with conn:
            deleted = conn.execute("DELETE FROM service_requests WHERE local_date < ? OR local_date >= ?",
                                   (str(start), str(end))).rowcount
        with conn:
            last = str(end - timedelta(days=1))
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
