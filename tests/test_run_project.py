import unittest
from unittest.mock import patch

import run_project


class RunProjectTests(unittest.TestCase):
    @patch("run_project.port_is_available", side_effect=lambda port: port == 8501)
    def test_selects_free_port_and_never_reuses_default_database(self, _):
        port, database_path = run_project.select_dashboard_target()

        self.assertEqual(port, 8501)
        self.assertEqual(database_path.parent, run_project.RUNS_DIR)
        self.assertNotEqual(database_path, run_project.WAREHOUSE_DIR / "pm25_real.db")

    @patch("run_project.port_is_available", return_value=False)
    def test_raises_when_no_dashboard_port_is_available(self, _):
        with self.assertRaises(RuntimeError):
            run_project.select_dashboard_target()


if __name__ == "__main__":
    unittest.main()
