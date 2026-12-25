import unittest
from collections import Counter

from kit.run import first_frame_ms, frames_between, launch_order, settled, started_version

LOG = """\
2026-12-25 04:00:00 pid=4242 lucent-obsidian: started 3.0.29
2026-12-25 04:00:01 pid=4242 lucent-obsidian: startup login_to_process_ms=812345 process_to_first_frame_ms=642
2026-12-25 04:03:00 pid=4242 lucent-obsidian: run loop exit
"""


class LaunchOrder(unittest.TestCase):
    def test_sides_alternate_who_goes_first(self):
        self.assertEqual(launch_order(3), [(1, "base"), (1, "head"), (2, "head"), (2, "base"), (3, "base"), (3, "head")])

    def test_every_side_runs_once_per_repeat(self):
        counts = Counter(launch_order(6))
        self.assertEqual(len(counts), 12)
        self.assertEqual(set(counts.values()), {1})


class Settled(unittest.TestCase):
    EARLY, FULL = {"lucent.db"}, {"lucent.db", "icon.png"}

    def test_waits_until_no_side_changes(self):
        full = {"base": self.FULL, "head": self.FULL}
        self.assertFalse(settled(None, full, True))  # one round proves nothing
        self.assertFalse(settled({"base": self.EARLY, "head": self.FULL}, full, True))
        self.assertTrue(settled(full, full, True))

    def test_only_different_builds_may_differ(self):
        sides = {"base": self.EARLY, "head": self.FULL}
        self.assertFalse(settled(sides, sides, True))
        self.assertTrue(settled(sides, sides, False))


class Frames(unittest.TestCase):
    def test_counts_only_frames_inside_the_measurement(self):
        log = ("99900 dock main render 80.0ms genie=false\n100000 dock main render 70.1ms genie=false\n"
               "101500 bar main shown=true\n129999 dock main render 71.0ms genie=false\n130000 dock main render 9.0ms genie=false\n")
        self.assertEqual(frames_between(log, 100, 130), 2)


class ExitLog(unittest.TestCase):
    def test_reads_version_and_first_frame(self):
        self.assertEqual(started_version(LOG), "3.0.29")
        self.assertEqual(first_frame_ms(LOG), 642)  # not the login time beside it

    def test_missing_or_unknown_values_are_none(self):
        self.assertIsNone(started_version(""))
        self.assertIsNone(first_frame_ms(""))
        self.assertIsNone(first_frame_ms(LOG.replace("=642", "=n/a")))


if __name__ == "__main__":
    unittest.main()
