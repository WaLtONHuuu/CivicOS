import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import shrink_database
import update_data
from create_database import SCHEMA


def request(key, created, status="Open", closed=None):
    row = {"unique_key": key, "created_date": created + ".000", "borough": "BRONX",
           "complaint_type": "Noise", "status": status, "latitude": "40.8", "longitude": "-73.9"}
    if closed:
        row["closed_date"] = closed + ".000"
    return row


class UpdateTests(unittest.TestCase):
    """Uses a fake API, so no internet needed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = os.path.join(folder.name, "test.db")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            with open(SCHEMA, encoding="utf-8") as file:
                conn.executescript(file.read())
            for key, day in (("1", "2026-10-01"), ("2", "2026-10-20")):
                conn.execute("INSERT INTO service_requests VALUES (?, ?, NULL, 'BRONX', 'Noise', "
                             "'Open', 40.8, -73.9, ?)", (key, day + "T10:00:00", day))
        self.source = [
            request("1", "2026-10-01T10:00:00", "Closed", "2026-10-21T09:00:00"),
            request("2", "2026-10-20T10:00:00", "In Progress"),
            request("3", "2026-10-21T10:00:00"),
            request("4", "2026-10-22T01:00:00"),  # newest day, still incomplete
        ]
        patcher = patch.object(update_data, "fetch", side_effect=self.fake_fetch)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_fetch(self, params):
        if "newest" in params["$select"]:
            return [{"newest": max(row["created_date"] for row in self.source)}]
        rows = self.source
        for column, sign, value in re.findall(r"(\w+) (>=|<) '([^']+)'", params["$where"]):
            rows = [row for row in rows if row.get(column)
                    and (row[column] >= value if sign == ">=" else row[column] < value)]
        if "count(*)" in params["$select"]:
            return [{"total": str(len(rows))}]
        rows = sorted(rows, key=lambda row: (row["created_date"], row["unique_key"]))
        cursor = re.search(r"created_date > '([^']+)'.*unique_key > '([^']+)'", params["$where"])
        if cursor:
            rows = [row for row in rows if (row["created_date"], row["unique_key"]) > cursor.groups()]
        return rows[:params["$limit"]]


    def ask(self, sql):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute(sql).fetchall()

    def test_adds_new_and_updates_old(self):
        update_data.update(self.db)
        self.assertEqual(self.ask("SELECT unique_key, status FROM service_requests ORDER BY 1"),
                         [("1", "Closed"), ("2", "In Progress"), ("3", "Open")])
        self.assertEqual(self.ask("SELECT date, request_count FROM daily_demand ORDER BY 1"),
                         [("2026-10-01", 1), ("2026-10-20", 1), ("2026-10-21", 1)])
        self.assertEqual(self.ask("SELECT last_date, new_rows, rechecked FROM update_log"),
                         [("2026-10-21", 1, 0)])

    def test_second_run_adds_nothing(self):
        update_data.update(self.db)
        update_data.update(self.db)
        self.assertEqual(self.ask("SELECT COUNT(*) FROM service_requests"), [(3,)])
        self.assertEqual(self.ask("SELECT new_rows FROM update_log"), [(1,), (0,)])

    def test_old_details_deleted_but_daily_totals_kept(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO daily_category_counts VALUES ('2026-10-01', 'BRONX', 'Noise', 5)")
        with patch.object(update_data, "KEEP_DAYS", 2):
            update_data.update(self.db)
        self.assertEqual(self.ask("SELECT MIN(local_date) FROM service_requests"), [("2026-10-20",)])
        self.assertEqual(self.ask("SELECT request_count FROM daily_demand WHERE date = '2026-10-01'"), [(5,)])

    def test_shrink_converts_old_table(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.executescript("""
                DROP TABLE daily_category_counts;
                CREATE TABLE daily_category_counts (date TEXT NOT NULL, borough TEXT NOT NULL,
                    complaint_type TEXT NOT NULL, request_count INTEGER NOT NULL,
                    PRIMARY KEY (date, borough, complaint_type));
                INSERT INTO daily_category_counts VALUES ('2026-10-01', 'BRONX', 'Noise', 5);
            """)
        for _ in range(2):
            shrink_database.shrink(self.db)
        self.assertIn("WITHOUT ROWID", self.ask("SELECT sql FROM sqlite_master "
                                                "WHERE name = 'daily_category_counts'")[0][0])
        self.assertEqual(self.ask("SELECT * FROM daily_demand"), [("2026-10-01", "BRONX", 5)])
        self.assertEqual(self.ask("SELECT COUNT(*) FROM service_requests"), [(2,)])

    def test_paging(self):
        with patch.object(update_data, "LIMIT", 1):
            update_data.update(self.db)
        self.assertEqual(self.ask("SELECT COUNT(*) FROM service_requests"), [(3,)])

    def test_full_window_and_resume_missing_day(self):
        self.source.append(request("15", "2026-10-15T10:00:00"))
        with patch.object(update_data, "KEEP_DAYS", 7):
            update_data.update(self.db)
            self.assertEqual(self.ask("SELECT MIN(date), MAX(date), COUNT(*) FROM detail_downloads"),
                             [("2026-10-15", "2026-10-21", 7)])
            with sqlite3.connect(self.db) as conn:
                conn.execute("DELETE FROM service_requests WHERE local_date='2026-10-15'")
            self.assertEqual(self.ask("SELECT detail_count, official_count FROM detail_coverage WHERE date='2026-10-15'"), [(0, 1)])
            update_data.update(self.db)
            self.assertEqual(self.ask("SELECT detail_count, official_count FROM detail_coverage WHERE date='2026-10-15'"), [(1, 1)])

    def test_duplicate_page_is_rejected(self):
        row = request("9", "2026-10-20T10:00:00")
        with patch.object(update_data, "fetch", side_effect=[[row, row], [{"total": "2"}]] * 3):
            with self.assertRaises(ValueError):
                update_data.fetch_rows("created_date >= '2026-10-20T00:00:00'")

    def test_legacy_columns_and_removed_source_row(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("ALTER TABLE service_requests ADD COLUMN hour INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE service_requests ADD COLUMN hours REAL")
        with patch.object(update_data, "KEEP_DAYS", 7):
            update_data.update(self.db)
            self.assertEqual(self.ask("SELECT hour FROM service_requests WHERE unique_key='2'"), [(10,)])
            self.source = [r for r in self.source if r["unique_key"] != "2"]
            update_data.update(self.db)
            self.assertEqual(self.ask("SELECT COUNT(*) FROM service_requests WHERE unique_key='2'"), [(0,)])
            self.assertEqual(self.ask("SELECT detail_count, official_count FROM detail_coverage WHERE date='2026-10-20'"), [(0, 0)])

    def test_failed_day_keeps_previous_data(self):
        day = update_data.date(2026, 10, 20)
        with sqlite3.connect(self.db) as conn:
            with patch.object(update_data, "fetch_rows", return_value=[]), \
                 patch.object(update_data, "write_details", side_effect=ValueError("bad row")):
                with self.assertRaises(ValueError):
                    update_data.save_day(conn, day)
        self.assertEqual(self.ask("SELECT status FROM service_requests WHERE unique_key='2'"), [("Open",)])
        self.assertEqual(self.ask("SELECT COUNT(*) FROM detail_downloads"), [(0,)])


if __name__ == "__main__":
    unittest.main()
