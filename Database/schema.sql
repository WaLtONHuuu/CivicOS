-- CivicOS database tables.
-- Tables are preserved on rerun; the coverage view is refreshed without deleting data.

-- One row per 311 request. Same columns as the table in app/db.py.
CREATE TABLE IF NOT EXISTS service_requests (
    unique_key     TEXT PRIMARY KEY NOT NULL,
    created_date   TEXT NOT NULL,      -- New York time
    closed_date    TEXT,
    borough        TEXT,
    complaint_type TEXT,
    status         TEXT,
    latitude       REAL,
    longitude      REAL,
    local_date     TEXT NOT NULL       -- date part of created_date, used for filtering
);

-- Number of requests per day, borough and complaint type.
CREATE TABLE IF NOT EXISTS daily_category_counts (
    date           TEXT    NOT NULL,   -- YYYY-MM-DD, New York time
    borough        TEXT    NOT NULL,
    complaint_type TEXT    NOT NULL,
    request_count  INTEGER NOT NULL CHECK (request_count >= 0),
    PRIMARY KEY (date, borough, complaint_type)
) WITHOUT ROWID;                       -- avoids storing the primary key twice

-- Total requests per day and borough. This is a view, so it always matches the table above.
CREATE VIEW IF NOT EXISTS daily_demand AS
SELECT date, borough, SUM(request_count) AS request_count
FROM daily_category_counts
GROUP BY date, borough;

-- Unusual days. Empty until anomaly detection is written.
CREATE TABLE IF NOT EXISTS anomaly_events (
    event_id       INTEGER PRIMARY KEY,
    date           TEXT    NOT NULL,
    borough        TEXT    NOT NULL,
    complaint_type TEXT    NOT NULL,
    observed       INTEGER NOT NULL,   -- actual count that day
    expected       REAL    NOT NULL,   -- what we would normally expect
    severity       TEXT    NOT NULL,
    UNIQUE (date, borough, complaint_type)
);

-- Where each table's data came from and which dates it covers.
CREATE TABLE IF NOT EXISTS data_metadata (
    table_name  TEXT PRIMARY KEY NOT NULL,
    source      TEXT NOT NULL,
    snapshot_at TEXT,                  -- download time in UTC, NULL if unknown
    min_date    TEXT,
    max_date    TEXT,
    row_count   INTEGER NOT NULL
);

-- 独立保存每一天下载时核对的官方数量，包括零条记录的日期。
-- downloaded_at 为空表示这一天尚未成功下载，可以断点继续。
CREATE TABLE IF NOT EXISTS detail_downloads (
    date TEXT PRIMARY KEY NOT NULL,
    official_count INTEGER CHECK (official_count >= 0),
    downloaded_at TEXT
);

-- 重建视图，让已有数据库也能得到修正后的检查逻辑。不会删除表数据。
DROP VIEW IF EXISTS detail_coverage;
CREATE VIEW detail_coverage AS
WITH days AS (
    SELECT local_date AS date FROM service_requests
    UNION SELECT date FROM daily_category_counts
    UNION SELECT date FROM detail_downloads
), details AS (
    SELECT local_date AS date, COUNT(*) AS detail_count
    FROM service_requests GROUP BY local_date
), history AS (
    SELECT date, SUM(request_count) AS official_count
    FROM daily_category_counts GROUP BY date
)
SELECT days.date, COALESCE(details.detail_count, 0) AS detail_count,
       COALESCE(downloads.official_count, history.official_count) AS official_count
FROM days
LEFT JOIN details ON details.date = days.date
LEFT JOIN history ON history.date = days.date
LEFT JOIN detail_downloads AS downloads ON downloads.date = days.date
-- 开始 90 天更新后，只检查计划保留的范围，历史汇总不要求保留明细。
WHERE NOT EXISTS (SELECT 1 FROM detail_downloads)
   OR days.date BETWEEN (SELECT MIN(date) FROM detail_downloads)
                    AND (SELECT MAX(date) FROM detail_downloads);

-- Speeds up filtering by date, borough and complaint type.
CREATE INDEX IF NOT EXISTS requests_by_date
ON service_requests (local_date, borough, complaint_type);

-- One row each time update_data.py finishes.
CREATE TABLE IF NOT EXISTS update_log (
    run_at       TEXT    NOT NULL,     -- start time in UTC
    last_date    TEXT    NOT NULL,     -- last day of requests after the update
    new_rows     INTEGER NOT NULL,     -- requests added
    rechecked    INTEGER NOT NULL      -- older closed requests we checked again
);
