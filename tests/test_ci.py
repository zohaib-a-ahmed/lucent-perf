"""The push guard and the default base, on small git repositories in a temporary folder. No network."""
import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from kit import ci

MAIN = "refs/remotes/upstream/main"


class Repositories(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.clone, self.fork = Path(folder.name, "clone"), Path(folder.name, "fork")
        subprocess.run(["git", "init", "-q", "-b", "start", self.clone], check=True)
        subprocess.run(["git", "init", "-q", "--bare", self.fork], check=True)
        self.git("remote", "add", "fork", str(self.fork))
        self.cfg = ci.Settings(str(self.clone), "upstream", "fork", ["private"])

        # upstream main: one - two;  private: one - secret
        self.one = self.commit("one")
        self.git("branch", "private")
        self.two = self.commit("two")
        self.git("update-ref", MAIN, self.two)
        self.git("checkout", "-q", "private")
        self.secret = self.commit("secret")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.clone, "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, text):
        self.git("commit", "-q", "--allow-empty", "-m", text)
        return self.git("rev-parse", "HEAD")

    def branch(self, name, start):
        self.git("checkout", "-q", "-b", name, start)
        return self.commit(name)

    def measure(self, head, base=None):
        """Runs `ci --no-wait` and returns the two sides the workflow would be started with."""
        args = SimpleNamespace(fetch=None, head=head, base=base, name=None, scenarios="idle", repeats=3, settings="{}",
                               frames=False, no_wait=True)
        with (mock.patch.object(ci, "settings", return_value=self.cfg),
              mock.patch.object(ci, "start", return_value=1) as start,
              contextlib.redirect_stdout(io.StringIO())):
            ci.main(args)
        return start.call_args.args[:2]

    def on_fork(self):
        return subprocess.run(["git", "-C", self.fork, "for-each-ref", "--format=%(objectname) %(refname)"],
                              check=True, capture_output=True, text=True).stdout.split("\n")[:-1]

    def refused(self, reason, head, base=None):
        with self.assertRaisesRegex(SystemExit, reason):
            self.measure(head, base)
        self.assertEqual(self.on_fork(), [])

    def test_branch_from_upstream_main_is_pushed_and_compared_with_where_it_started(self):
        head = self.branch("perf/good", self.one)  # upstream main has moved on since
        base_side, head_side = self.measure("perf/good")
        self.assertEqual(self.on_fork(), [f"{head} refs/heads/perf/good"])
        self.assertEqual((head_side.repo, head_side.ref), (ci.FORK, "perf/good"))
        self.assertEqual((base_side.repo, base_side.ref), (ci.UPSTREAM, self.one))

    def test_branch_that_grew_from_the_private_branch_is_refused(self):
        self.branch("perf/leak", self.secret)
        self.refused("private branch", "perf/leak")

    def test_branch_that_merged_the_private_branch_is_refused(self):
        self.branch("perf/merged", self.two)
        self.git("merge", "-q", "--no-edit", "private")
        self.refused("private branch", "perf/merged")

    def test_private_base_stops_the_push_of_a_good_head(self):
        self.branch("perf/good", self.two)
        self.branch("perf/leak", self.secret)
        self.refused("private branch", "perf/good", "perf/leak")

    def test_other_names_are_refused(self):
        self.branch("fix/good", self.two)
        self.refused("not named perf/", "fix/good")

    def test_name_cannot_smuggle_in_another_target(self):
        self.branch("perf/good", self.two)
        self.refused("no local branch", "perf/good:main")

    def test_unknown_private_branch_is_refused(self):
        self.branch("perf/good", self.two)
        self.cfg = self.cfg._replace(private_branches=["renamed"])
        self.refused("does not exist", "perf/good")

    def test_upstream_head_needs_a_base(self):
        self.refused("--base is required", "upstream:v1")


if __name__ == "__main__":
    unittest.main()
