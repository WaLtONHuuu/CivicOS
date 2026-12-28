-- CivicOS database tables.
-- Everything uses IF NOT EXISTS, so running this again won't delete any data.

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

-- Compares the requests we have with the official count for each day.
CREATE VIEW IF NOT EXISTS detail_coverage AS
SELECT d.date, d.detail_count, o.official_count
FROM (SELECT local_date AS date, COUNT(*) AS detail_count
      FROM service_requests GROUP BY local_date) AS d
LEFT JOIN (SELECT date, SUM(request_count) AS official_count
           FROM daily_category_counts GROUP BY date) AS o
ON o.date = d.date;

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
