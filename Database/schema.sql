-- CivicOS 数据库结构。
-- 所有语句都带 IF NOT EXISTS，重复执行不会删除已有数据。

-- 0. 投诉明细：一行一条投诉。结构和 app/db.py 里的相同。
CREATE TABLE IF NOT EXISTS service_requests (
    unique_key     TEXT PRIMARY KEY NOT NULL,
    created_date   TEXT NOT NULL,      -- 纽约本地时间
    closed_date    TEXT,
    borough        TEXT,
    complaint_type TEXT,
    status         TEXT,
    latitude       REAL,
    longitude      REAL,
    local_date     TEXT NOT NULL       -- 从 created_date 取出的日期，用来按天筛选
);

-- 1. 每日类别汇总：某天、某区、某类投诉一共多少条（来自官方完整统计）。
CREATE TABLE IF NOT EXISTS daily_category_counts (
    date           TEXT    NOT NULL,   -- 纽约本地日期 YYYY-MM-DD
    borough        TEXT    NOT NULL,
    complaint_type TEXT    NOT NULL,
    request_count  INTEGER NOT NULL CHECK (request_count >= 0),
    PRIMARY KEY (date, borough, complaint_type)
) WITHOUT ROWID;                       -- 数据直接按主键存放，不用再存一份索引

-- 2. 每日总量：把上表的类别加起来。用视图，两边的数字永远一致。
CREATE VIEW IF NOT EXISTS daily_demand AS
SELECT date, borough, SUM(request_count) AS request_count
FROM daily_category_counts
GROUP BY date, borough;

-- 3. 异常事件：由异常检测程序写入。
CREATE TABLE IF NOT EXISTS anomaly_events (
    event_id       INTEGER PRIMARY KEY,
    date           TEXT    NOT NULL,
    borough        TEXT    NOT NULL,
    complaint_type TEXT    NOT NULL,
    observed       INTEGER NOT NULL,   -- 当天实际数量
    expected       REAL    NOT NULL,   -- 按历史估计的正常数量
    severity       TEXT    NOT NULL,
    UNIQUE (date, borough, complaint_type)
);

-- 4. 数据说明：每张数据表一行，记录来源和覆盖范围。
CREATE TABLE IF NOT EXISTS data_metadata (
    table_name  TEXT PRIMARY KEY NOT NULL,
    source      TEXT NOT NULL,
    snapshot_at TEXT,                  -- 从官方下载的时间（UTC），不清楚时为 NULL
    min_date    TEXT,
    max_date    TEXT,
    row_count   INTEGER NOT NULL
);

-- 5. 覆盖检查：逐日比较明细条数和官方总数，看哪天的明细不完整。
CREATE VIEW IF NOT EXISTS detail_coverage AS
SELECT d.date, d.detail_count, o.official_count
FROM (SELECT local_date AS date, COUNT(*) AS detail_count
      FROM service_requests GROUP BY local_date) AS d
LEFT JOIN (SELECT date, SUM(request_count) AS official_count
           FROM daily_category_counts GROUP BY date) AS o
ON o.date = d.date;

-- 地图下钻索引（日期 + 区 + 类型）。
CREATE INDEX IF NOT EXISTS requests_by_date
ON service_requests (local_date, borough, complaint_type);

-- 更新记录：update_data.py 每次成功运行后写一行。
CREATE TABLE IF NOT EXISTS update_log (
    run_at       TEXT    NOT NULL,     -- 开始更新的时间（UTC）
    last_date    TEXT    NOT NULL,     -- 更新后明细到哪一天
    new_rows     INTEGER NOT NULL,     -- 新增多少条
    rechecked    INTEGER NOT NULL      -- 重新核对了多少条旧投诉的结案状态
);
