import sqlite3
import unittest
from pathlib import Path

from src.scd import apply_station_snapshot


ROOT = Path(__file__).resolve().parents[1]


class StationSCDType2Tests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(
            (ROOT / "sql" / "01_create_schema.sql").read_text(encoding="utf-8")
        )
        self.connection.execute(
            "INSERT INTO dim_location VALUES (1,'Bangkok','Pathum Wan',13.7,100.5)"
        )

    def tearDown(self):
        self.connection.close()

    def test_changed_station_snapshot_creates_new_version(self):
        first_key = apply_station_snapshot(
            self.connection, "TEST-01", "Station old", "Urban", 1, "2025-01-01"
        )
        second_key = apply_station_snapshot(
            self.connection, "TEST-01", "Station new", "Urban", 1, "2025-07-01"
        )
        versions = self.connection.execute(
            """
            SELECT station_key, station_name, valid_from, valid_to, is_current
            FROM dim_station
            WHERE station_id='TEST-01'
            ORDER BY valid_from
            """
        ).fetchall()
        self.assertEqual(second_key, first_key + 1)
        self.assertEqual(
            versions,
            [
                (first_key, "Station old", "2025-01-01", "2025-06-30", 0),
                (second_key, "Station new", "2025-07-01", "9999-12-31", 1),
            ],
        )

    def test_unchanged_snapshot_does_not_add_version(self):
        first_key = apply_station_snapshot(
            self.connection, "TEST-02", "Station", "Urban", 1, "2025-01-01"
        )
        repeated_key = apply_station_snapshot(
            self.connection, "TEST-02", "Station", "Urban", 1, "2025-02-01"
        )
        self.assertEqual(first_key, repeated_key)
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM dim_station WHERE station_id='TEST-02'"
            ).fetchone()[0],
            1,
        )


if __name__ == "__main__":
    unittest.main()
