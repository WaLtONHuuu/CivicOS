"""从 NYC Open Data 下载每日汇总。官方服务器先数好，我们只拿结果，不下载几百万条明细。"""
import csv
import json
import os
import subprocess
from datetime import date, datetime, timezone
from urllib.parse import urlencode

START_MONTH = date(2024, 12, 1)
END_MONTH = date(2026, 12, 1)  # 不含这个月，所以最后一天是 2026-11-30
OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "daily_history.csv")
API = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
LIMIT = 50000


def fetch(params):
    url = API + "?" + urlencode(params)
    text = subprocess.check_output(
        ["curl", "-fLsS", "--retry", "2", "--max-time", "180", url], encoding="utf-8")
    return json.loads(text)


def next_month(day):
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def download_month(start):
    where = (f"created_date >= '{start}T00:00:00' "
             f"AND created_date < '{next_month(start)}T00:00:00'")
    rows = fetch({
        "$select": "date_trunc_ymd(created_date) AS request_day, borough, "
                   "complaint_type, count(*) AS request_count",
        "$where": where,
        "$group": "request_day, borough, complaint_type",
        "$order": "request_day, borough, complaint_type",
        "$limit": LIMIT,
    })
    if len(rows) >= LIMIT:
        raise ValueError("Too many rows for one request.")
    # 空值在返回结果里没有对应的键，统一写成 Unspecified；用字典相加，避免主键重复。
    counts = {}
    for row in rows:
        key = (row["request_day"][:10], row.get("borough") or "Unspecified",
               row.get("complaint_type") or "Unspecified")
        counts[key] = counts.get(key, 0) + int(row["request_count"])
    # 再单独问一次总数，两边一致才算下载完整。
    expected = int(fetch({"$select": "count(*) AS total", "$where": where})[0]["total"])
    if expected == 0 or sum(counts.values()) != expected:
        raise ValueError(f"{start}: totals do not match. Please run again.")
    return counts


def main():
    row_count = 0
    with open(OUTPUT + ".part", "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["date", "borough", "complaint_type", "request_count"])
        month = START_MONTH
        while month < END_MONTH:
            counts = download_month(month)
            for key, count in counts.items():
                writer.writerow([*key, count])
            row_count += len(counts)
            print(month.strftime("%Y-%m"), f"{sum(counts.values()):,} requests", flush=True)
            month = next_month(month)
    os.replace(OUTPUT + ".part", OUTPUT)  # 全部成功才替换旧文件
    with open(OUTPUT + ".metadata.json", "w", encoding="utf-8") as file:
        json.dump({"source": API, "row_count": row_count,
                   "downloaded_at_utc": datetime.now(timezone.utc).isoformat()}, file, indent=2)
    print("Saved", OUTPUT)


if __name__ == "__main__":
    main()
