import csv
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app import db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.csv_path = os.path.join(self.folder.name, "requests.csv")
        self.db_path = os.path.join(self.folder.name, "new", "requests.db")
        rows = [
            ["1", "2026-10-01T12:00:00", "2026-10-01T14:00:00", "BROOKLYN", "Noise", "Closed", "40.7", "-73.9"],
            ["2", "2026-10-03T15:00:00", "", "QUEENS", "Noise", "Open", "999", "bad"],
            ["3", "2026-10-04T02:00:00+00:00", "2026-10-04T06:00:00+00:00", "BROOKLYN", "Water", "Closed", "40.8", "-73.8"],
        ]
        with open(self.csv_path, "w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(db.FIELDS)
            writer.writerows(rows)
        self.environment = patch.dict(os.environ, {"CIVICOS_DB_PATH": self.db_path})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_first_import_dates_and_coordinates(self):
        self.assertEqual(db.import_sample(self.csv_path, self.db_path), 3)
        self.assertEqual(db.import_sample(self.csv_path, self.db_path), 0)
        self.assertEqual(db.get_date_bounds(), ("2026-10-01", "2026-10-03"))
        self.assertEqual(db.get_map_counts("All", "All", "2026-10-03", "2026-10-03"), (2, 1))
        self.assertEqual(db.get_dashboard_baseline("2026-10-02", "2026-10-02")["total"], 0)
        self.assertAlmostEqual(db.get_dashboard_baseline()["median"], 3, places=6)
        df = db.get_dashboard_requests(["BROOKLYN"], ["Closed"], 20, 23, "Water", "2026-10-03", "2026-10-03")
        self.assertEqual(df["unique_key"].tolist(), ["3"])
        self.assertTrue(db.get_dashboard_requests([], ["Closed"], 0, 23, "All").empty)
        self.assertEqual(len(db.get_map_preview("All", "All", "2026-10-01", "2026-10-03", 1)), 1)

    def test_append_to_legacy_chen_database(self):
        db.import_sample(self.csv_path, self.db_path)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("ALTER TABLE service_requests ADD COLUMN hour INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE service_requests ADD COLUMN hours REAL")
            conn.execute("DELETE FROM service_requests")
        self.assertEqual(db.import_sample(self.csv_path, self.db_path), 3)
        with sqlite3.connect(self.db_path) as conn:
            self.assertEqual(conn.execute("SELECT hour, hours FROM service_requests WHERE unique_key='1'").fetchone(), (12, 2))
        self.assertAlmostEqual(db.get_dashboard_baseline()["median"], 3, places=6)

    def test_missing_database_is_not_created(self):
        with self.assertRaises(FileNotFoundError):
            db.get_data_info()
        self.assertFalse(os.path.exists(self.db_path))

    def test_invalid_import_rolls_back(self):
        db.import_sample(self.csv_path, self.db_path)
        with open(self.csv_path, "a", newline="") as file:
            csv.writer(file).writerows([
                ["4", "2026-10-04T12:00:00", "", "QUEENS", "Noise", "Open", "40.7", "-73.9"],
                ["5", "invalid-date", "", "QUEENS", "Noise", "Open", "40.7", "-73.9"],
            ])
        with self.assertRaises(ValueError):
            db.import_sample(self.csv_path, self.db_path)
        self.assertEqual(db.get_data_info()["total"], 3)


if __name__ == "__main__":
    unittest.main()
