import csv
import io
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

DAYS = 90  # 下载最近多少天
OUTPUT = "data/raw/nyc311_latest_90_days.csv"
FIELDS = ["unique_key", "created_date", "closed_date", "complaint_type",
          "status", "borough", "latitude", "longitude"]
API = "https://data.cityofnewyork.us/resource/erm2-nwe9"

def fetch(format, params):
    url = API + "." + format + "?" + urlencode(params)
    # curl 使用电脑的证书配置；下载失败时抛出错误，保留上次完整下载。
    return subprocess.check_output(
        ["curl", "-fLsS", "--retry", "2", "--max-time", "90", url], text=True
    )

# 官网最新那一天通常还没收录完，所以结束日期取它的前一天。
newest = json.loads(fetch("json", {"$select": "max(created_date) AS newest"}))[0]["newest"]
end = datetime.fromisoformat(newest[:10]) - timedelta(days=1)
day = end - timedelta(days=DAYS - 1)
START_DATE, END_DATE = day.date().isoformat(), end.date().isoformat()
print("Downloading", START_DATE, "to", END_DATE, flush=True)

os.makedirs("data/raw", exist_ok=True)
daily_counts = {}
seen = set()
with open(OUTPUT + ".part", "w", newline="") as file:
    writer = csv.DictWriter(file, fieldnames=FIELDS)
    writer.writeheader()
    while day <= end:
        next_day = day + timedelta(days=1)
        where = f"created_date >= '{day.isoformat()}' AND created_date < '{next_day.isoformat()}'"
        expected = int(json.loads(fetch("json", {"$select": "count(*)", "$where": where}))[0]["count"])
        count = 0
        offset = 0
        while True:
            text = fetch("csv", {"$select": ",".join(FIELDS), "$where": where,
                                 "$order": "created_date, unique_key", "$limit": 10000, "$offset": offset})
            rows = list(csv.DictReader(io.StringIO(text)))
            for row in rows:
                if row["unique_key"] in seen:
                    raise ValueError("Duplicate ID during download. Please run again.")
                if row["created_date"][:10] != day.date().isoformat():
                    raise ValueError("Unexpected date in response.")
                seen.add(row["unique_key"])
                writer.writerow(row)
            count += len(rows)
            offset += len(rows)
            if len(rows) < 10000:
                break
        if count != expected:
            raise ValueError("Source count changed during download. Please run again.")
        daily_counts[day.date().isoformat()] = count
        print(day.date(), count, flush=True)
        day = next_day

metadata = {
    "source": API, "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
    "start_date": START_DATE, "end_date": END_DATE,
    "complete_days": True, "daily_counts": daily_counts, "row_count": len(seen)
}
os.replace(OUTPUT + ".part", OUTPUT)
with open(OUTPUT + ".metadata.json", "w") as file:
    json.dump(metadata, file, indent=2)
print("Saved", OUTPUT)
