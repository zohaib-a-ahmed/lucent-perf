import unittest

from kit import sample, table
from kit.stats import summarize


def runs(base, head, metric="cpu_ms_per_min"):
    return [{"side": side, "repeat": i + 1, "scenarios": {"idle": {"metrics": {metric: value}}}}
            for side, values in (("base", base), ("head", head)) for i, value in enumerate(values)]


def row(base, head):
    return summarize(runs(base, head))["idle"]["cpu_ms_per_min"]


class Verdict(unittest.TestCase):
    def test_clear_difference(self):
        self.assertEqual(row([100, 101, 102], [80, 81, 82])["verdict"], "better")
        self.assertEqual(row([80, 81, 82], [100, 101, 102])["verdict"], "worse")

    def test_overlapping_ranges_are_the_same(self):
        # The medians are far apart, but one base run is inside the head's range.
        self.assertEqual(row([100, 100, 100, 100, 79], [80, 80, 80, 80, 78])["verdict"], "same")

    def test_medians_must_differ_by_more_than_twice_the_larger_scatter(self):
        # No overlap in both cases. Head scatters by 10, so the medians must be more than 20 apart.
        self.assertEqual(row([100, 100, 100], [79, 81, 99])["verdict"], "same")
        self.assertEqual(row([100, 100, 100], [78, 79, 98])["verdict"], "better")

    def test_a_change_under_one_percent_is_the_same(self):
        # Seen in an A/A run: the handle count is so steady that three handles more passed the other two conditions.
        self.assertEqual(row([1128, 1128, 1128, 1129, 1129], [1130, 1131, 1131, 1132, 1132])["verdict"], "same")
        self.assertEqual(row([1000, 1000, 1001], [1020, 1021, 1021])["verdict"], "worse")

    def test_fewer_than_three_runs_give_no_verdict(self):
        self.assertEqual(row([100, 100, 100], [10, 10])["verdict"], "too few runs")

    def test_medians_ranges_and_change(self):
        result = row([100, 300, 200], [50, 150, 100])
        self.assertEqual(result["base"], {"median": 200, "min": 100, "max": 300})
        self.assertEqual(result["delta_pct"], -50)

    def test_zero_base_has_no_percentage(self):
        self.assertIsNone(row([0, 0, 0], [5, 5, 5])["delta_pct"])
        self.assertEqual(row([0, 0, 0], [0, 0, 0])["delta_pct"], 0)

    def test_missing_counters_give_no_row(self):
        self.assertEqual(summarize(runs([None] * 3, [None] * 3, "gpu_mb")), {"idle": {}})


class Processes(unittest.TestCase):
    def runs(self, base, head):
        """Three runs per side; `base` and `head` are the wake-ups of each process."""
        all_runs = runs([6400, 6000, 6800], [6000, 6400, 6700], "wakeups_per_min")
        for run in all_runs:
            run["scenarios"]["idle"]["by_process"] = {
                name: {"wakeups_per_min": value} for name, value in (base if run["side"] == "base" else head).items()}
        return all_runs

    def test_a_change_in_one_process_shows_although_the_total_hides_it(self):
        all_runs = self.runs({"dock": 5900, "guardian": 420}, {"dock": 5900, "guardian": 2})
        rows = summarize(all_runs)["idle"]
        self.assertEqual({name: row["verdict"] for name, row in rows.items()},
                         {"wakeups_per_min": "same", "dock: wakeups_per_min": "same", "guardian: wakeups_per_min": "better"})
        for render in (table.markdown, table.console):
            self.assertIn("Guardian: wake-ups (/min)", render(result(all_runs)))

    def test_a_process_missing_on_one_side_gives_no_row(self):
        rows = summarize(self.runs({"dock": 5900, "guardian": 420}, {"dock": 5900}))["idle"]
        self.assertEqual(list(rows), ["wakeups_per_min", "dock: wakeups_per_min"])

    def test_processes_are_told_apart_by_their_command_line(self):
        exe = r'"C:\Program Files\lucent\lucent-obsidian.exe"'
        self.assertEqual([sample.role(line) for line in (exe, f"{exe} --lucent-guardian 12", f"{exe} --lucent-winkey 1 2", None)],
                         ["dock", "guardian", "key helper", "other"])


def result(all_runs):
    side = {"label": "v1", "sha": "a" * 40, "version": "1"}
    return {"schema": 1, "when": "2026-01-02T03:04:05Z",
            "machine": {"os": "Windows", "cpu": "CPU", "logical_cpus": 4, "ram_gb": 16, "gpu": [], "screen": "1024x768",
                        "where": "github"},
            "sides": {"base": side, "head": {**side, "label": "perf/x"}},
            "config": {"scenarios": ["idle"], "repeats": 3}, "runs": all_runs, "summary": summarize(all_runs)}


class Tables(unittest.TestCase):
    def test_threads_that_cost_most_on_either_side(self):
        all_runs = runs([10, 10, 10], [10, 10, 10])
        for run in all_runs:
            threads = {f"t{i}": {"cpu_ms_per_min": i, "wakeups_per_min": 1} for i in range(1, 7)}
            if run["side"] == "head":
                threads["added"] = {"cpu_ms_per_min": 50, "wakeups_per_min": 7}
            run["scenarios"]["idle"]["by_thread"] = threads
        text = table.markdown(result(all_runs))
        self.assertIn("| added | 0 | 50 | 0 | 7 |", text)
        self.assertIn("| t3 |", text)
        self.assertNotIn("| t2 |", text)

    def test_failed_runs_are_named(self):
        all_runs = runs([1, 1, 1], [1, 1, 1])
        all_runs[4]["error"] = "no visible dock"
        for render in (table.markdown, table.console):
            self.assertIn("these runs failed: head 2.", render(result(all_runs)))

    def test_every_metric_row_shows_both_sides(self):
        shown = result(runs([100, 101, 102], [80, 81, 82]))
        expected = ["CPU time (ms/min)", "101", "81", "-19.8%", "100 to 102 / 80 to 82", "better"]
        self.assertIn("| " + " | ".join(expected) + " |", table.markdown(shown))
        for cell in expected:
            self.assertIn(cell, table.console(shown))


if __name__ == "__main__":
    unittest.main()
