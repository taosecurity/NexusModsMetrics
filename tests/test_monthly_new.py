"""headlines.monthly_new: a missed daily run doesn't move new mods into another month."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import headlines  # noqa: E402

D = datetime.date


class MonthlyNew(unittest.TestCase):
    def test_firsts_are_used_as_they_are(self):
        s = [(D(2026, 10, 1), 100), (D(2026, 11, 1), 160), (D(2026, 11, 20), 190), (D(2026, 12, 1), 200)]
        self.assertEqual(headlines.monthly_new(s), {D(2026, 10, 1): 60, D(2026, 11, 1): 40})

    def test_a_missed_first_is_read_between_its_neighbours(self):
        s = [(D(2026, 12, 1), 0), (D(2026, 12, 31), 300), (D(2027, 1, 6), 360), (D(2027, 2, 1), 620)]
        self.assertEqual(headlines.monthly_new(s), {D(2026, 12, 1): 310, D(2027, 1, 1): 310})

    def test_a_month_with_no_snapshot_is_split(self):
        s = [(D(2026, 12, 1), 0), (D(2027, 2, 1), 620)]
        self.assertEqual(headlines.monthly_new(s), {D(2026, 12, 1): 310, D(2027, 1, 1): 310})


if __name__ == "__main__":
    unittest.main()
