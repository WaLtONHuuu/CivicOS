"""缩小数据库文件。运行前先关掉网页，也不要和 update_data.py 同时运行。"""
import argparse
import os
import sqlite3
from contextlib import closing

from create_database import DEFAULT_DB, SCHEMA, save_metadata
from update_data import delete_old_details


def rebuild_daily_table(conn):
    """旧的汇总表把主键存了两遍，换成只存一遍的 WITHOUT ROWID 表。"""
    sql = conn.execute("SELECT sql FROM sqlite_master "
                       "WHERE name = 'daily_category_counts'").fetchone()[0]
    if "WITHOUT ROWID" in sql.upper():
        return
    before = conn.execute("SELECT COUNT(*), SUM(request_count) FROM daily_category_counts").fetchone()
    conn.execute("BEGIN")
    with conn:  # 中途出错会全部撤销，旧表还在
        conn.execute("""
            CREATE TABLE daily_new (
                date           TEXT    NOT NULL,
                borough        TEXT    NOT NULL,
                complaint_type TEXT    NOT NULL,
                request_count  INTEGER NOT NULL CHECK (request_count >= 0),
                PRIMARY KEY (date, borough, complaint_type)
            ) WITHOUT ROWID
        """)
        conn.execute("INSERT INTO daily_new SELECT * FROM daily_category_counts ORDER BY 1, 2, 3")
        after = conn.execute("SELECT COUNT(*), SUM(request_count) FROM daily_new").fetchone()
        if before != after:
            raise ValueError("Row counts do not match. Nothing was changed.")
        # 视图依赖旧表，先删掉；shrink() 里重新执行 schema.sql 时会建回来。
        conn.execute("DROP VIEW IF EXISTS daily_demand")
        conn.execute("DROP VIEW IF EXISTS detail_coverage")
        conn.execute("DROP TABLE daily_category_counts")
        conn.execute("ALTER TABLE daily_new RENAME TO daily_category_counts")


def shrink(db_path=DEFAULT_DB):
    if not os.path.isfile(db_path):
        raise SystemExit("Database not found. Run create_database.py first.")
    old_size = os.path.getsize(db_path)
    with open(SCHEMA, "r", encoding="utf-8") as file:
        schema = file.read()
    with closing(sqlite3.connect(db_path, timeout=30)) as conn:
        conn.executescript(schema)
        rebuild_daily_table(conn)
        conn.execute("DROP INDEX IF EXISTS category_history")  # 旧版的索引，省下的时间不值它占的空间
        conn.executescript(schema)  # 把视图和索引建回来
        deleted = delete_old_details(conn)
        if deleted:
            with conn:
                save_metadata(conn, "service_requests", "local_date", {})
        conn.execute("VACUUM")  # 删除数据后文件不会自动变小，VACUUM 才会真正收回空间
    print(f"Deleted {deleted:,} old requests.")
    print(f"{old_size / 1e6:.0f} MB -> {os.path.getsize(db_path) / 1e6:.0f} MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    shrink(parser.parse_args().db)
