"""Make the database file smaller. Stop the website first, and don't run update_data.py at the same time."""
import argparse
import os
import sqlite3
from contextlib import closing

from create_database import DEFAULT_DB, SCHEMA, save_metadata
from update_data import delete_old_details


def rebuild_daily_table(conn):
    """Older databases stored the primary key of this table twice. Rebuild it WITHOUT ROWID."""
    sql = conn.execute("SELECT sql FROM sqlite_master "
                       "WHERE name = 'daily_category_counts'").fetchone()[0]
    if "WITHOUT ROWID" in sql.upper():
        return
    before = conn.execute("SELECT COUNT(*), SUM(request_count) FROM daily_category_counts").fetchone()
    conn.execute("BEGIN")
    with conn:  # if this fails, the old table is still there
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
        # These views use the old table. Running schema.sql again brings them back.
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
        conn.execute("DROP INDEX IF EXISTS category_history")  # old index, not worth the space
        conn.executescript(schema)  # put the views back
        deleted = delete_old_details(conn)
        if deleted:
            with conn:
                save_metadata(conn, "service_requests", "local_date", {})
        conn.execute("VACUUM")  # deleting rows doesn't shrink the file, this does
    print(f"Deleted {deleted:,} old requests.")
    print(f"{old_size / 1e6:.0f} MB -> {os.path.getsize(db_path) / 1e6:.0f} MB")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB)
    shrink(parser.parse_args().db)
