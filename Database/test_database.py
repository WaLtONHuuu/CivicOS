import csv
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

import download_history
import create_database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = os.path.join(folder.name, "test.db")
        self.history = os.path.join(folder.name, "history.csv")
        self.details = os.path.join(folder.name, "details.csv")
        with open(self.details, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(create_database.FIELDS)
            writer.writerow(["1", "2026-10-01T23:59:00.000", "", "BRONX", "Noise", "Open", "999", ""])

    def create(self):
        create_database.create(self.db, self.details, "", self.history)

    def write_history(self, rows):
        with open(self.history, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["date", "borough", "complaint_type", "request_count"])
            writer.writerows(rows)

    def ask(self, sql):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute(sql).fetchall()

    def test_run_twice_gives_same_totals(self):
        self.write_history([["2026-10-01", "BRONX", "Noise", 3], ["2026-10-01", "BRONX", "Water", 2]])
        for _ in range(2):
            self.create()
        self.assertEqual(self.ask("SELECT * FROM daily_demand"), [("2026-10-01", "BRONX", 5)])
        self.assertEqual(self.ask("SELECT * FROM detail_coverage"), [("2026-10-01", 1, 5)])

    def test_bad_history_keeps_old_data(self):
        self.write_history([["2026-10-01", "BRONX", "Noise", 3]])
        self.create()
        self.write_history([["2026-10-01", "BRONX", "Noise", 9], ["2026-10-01", "BRONX", "Water", -1]])
        with self.assertRaises(sqlite3.IntegrityError):
            self.create()
        self.assertEqual(self.ask("SELECT request_count FROM daily_demand"), [(3,)])

    def test_bad_coordinates_become_null(self):
        self.create()
        self.assertEqual(self.ask("SELECT latitude, longitude, local_date FROM service_requests"),
                         [(None, None, "2026-10-01")])

    def test_works_without_history(self):
        self.create()
        self.assertEqual(self.ask("SELECT * FROM daily_demand"), [])
        self.assertEqual(self.ask("SELECT official_count FROM detail_coverage"), [(None,)])

    def test_download_checks_total(self):
        rows = [{"request_day": "2026-10-01T00:00:00.000", "borough": "BRONX",
                 "complaint_type": "Noise", "request_count": "3"},
                {"request_day": "2026-10-01T00:00:00.000", "request_count": "2"}]
        start = download_history.date(2026, 10, 1)
        with patch.object(download_history, "fetch", side_effect=[rows, [{"total": "5"}]]):
            counts = download_history.download_month(start)
        self.assertEqual(counts[("2026-10-01", "Unspecified", "Unspecified")], 2)
        with patch.object(download_history, "fetch", side_effect=[rows, [{"total": "6"}]]):
            with self.assertRaises(ValueError):
                download_history.download_month(start)

    def test_missing_whole_day_is_visible(self):
        self.write_history([["2026-10-02", "BRONX", "Noise", 20]])
        self.create()
        self.assertEqual(self.ask("SELECT detail_count, official_count FROM detail_coverage WHERE date='2026-10-02'"), [(0, 20)])

    def test_import_legacy_columns(self):
        self.create()
        with sqlite3.connect(self.db) as conn:
            conn.execute("ALTER TABLE service_requests ADD COLUMN hour INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE service_requests ADD COLUMN hours REAL")
            conn.execute("DELETE FROM service_requests")
        self.create()
        self.assertEqual(self.ask("SELECT hour, hours FROM service_requests"), [(23, None)])


if __name__ == "__main__":
    unittest.main()
