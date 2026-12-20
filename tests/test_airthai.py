import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from build_real import parse_optional_number, parse_thai_date


class Air4ThaiParsingTests(unittest.TestCase):
    def test_buddhist_era_date_with_thai_month(self):
        self.assertEqual(parse_thai_date("1-ต.ค.-65"), "2022-10-01")

    def test_buddhist_leap_day(self):
        self.assertEqual(parse_thai_date("29-ก.พ.-67"), "2024-02-29")

    def test_optional_numbers_preserve_zero_and_null_invalid_values(self):
        self.assertEqual(parse_optional_number("0"), 0.0)
        self.assertIsNone(parse_optional_number(""))
        self.assertIsNone(parse_optional_number("not-a-number"))


if __name__ == "__main__":
    unittest.main()
