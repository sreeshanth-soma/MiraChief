import unittest

from chief import timeutil
from chief.timeutil import parse, visible


class TimeRules(unittest.TestCase):
    def test_offsets_compare_as_instants(self):
        # The pilot mixes +00:00 and +05:30. String comparison would get this wrong.
        self.assertEqual(parse("2026-12-14T03:23+00:00"), parse("2026-12-14T08:53+05:30"))
        self.assertLess(parse("2026-12-14T08:52+05:30"), parse("2026-12-14T03:23+00:00"))
        self.assertGreater("2026-12-14T08:52+05:30", "2026-12-14T03:23+00:00")  # the string trap

    def test_trailing_z_and_naive(self):
        self.assertEqual(parse("2026-12-14T03:23Z"), parse("2026-12-14T08:53+05:30"))
        with self.assertRaises(ValueError):
            parse("2026-12-14T08:53")
        self.assertIsNone(parse(None))

    def test_half_open_windows(self):
        start, end = parse("2026-12-14T08:00+05:30"), parse("2026-12-14T08:52+05:30")
        self.assertTrue(visible(start, end, start))                              # start inclusive
        self.assertFalse(visible(start, end, end))                               # end exclusive
        self.assertTrue(visible(start, None, parse("2026-12-14T23:59+05:30")))  # open end
        self.assertFalse(visible(start, end, parse("2026-12-14T07:59+05:30")))
        self.assertFalse(visible(end, end, end))                                 # at == end: never

    def test_service_day_is_india_date(self):
        self.assertEqual(timeutil.service_day(parse("2026-12-13T20:00+00:00")), "2026-12-14")  # 01:30 IST
        self.assertEqual(timeutil.service_day(parse("2026-12-14T03:30+00:00")), "2026-12-14")

    def test_human_times(self):
        self.assertEqual(timeutil.ist_minute(parse("2026-12-14T03:23+00:00")), "2026-12-14T08:53+05:30")
        self.assertEqual(timeutil.clock(parse("2026-12-14T03:40+00:00")), "09:10")


if __name__ == "__main__":
    unittest.main()
