"""Starts a measurement on a GitHub runner and fetches its result; makes worktrees for experiments."""
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from kit import table

LAB = "zohaib-a-ahmed/lucent-perf"
FORK = "zohaib-a-ahmed/Lucent-Obsidian"
UPSTREAM = "Ayoub-Yone/Lucent-Obsidian"
WORKFLOW = "measure.yml"
ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "local.json"


class Settings(NamedTuple):
    lucent_clone: str
    upstream_remote: str
    fork_remote: str
    private_branches: list


class Side(NamedTuple):
    repo: str
    ref: str
    sha: str | None = None  # set for a local branch: the commit that has to be pushed


def settings():
    try:
        return Settings(**json.loads(SETTINGS.read_text(encoding="utf-8")))
    except FileNotFoundError:
        sys.exit(f"{SETTINGS.name} is missing. README.md says what goes into it.")
    except TypeError as error:
        sys.exit(f"{SETTINGS.name} needs exactly these keys: {', '.join(Settings._fields)} ({error}).")


def _output(*command):
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"{' '.join(command[:4])} … failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def _git(cfg, *args):
    return _output("git", "-C", cfg.lucent_clone, *args)


def _git_answer(cfg, *args):
    """(yes, output) for git commands that answer yes with exit code 0 and no with 1; anything else is an error."""
    done = subprocess.run(["git", "-C", cfg.lucent_clone, *args], capture_output=True, text=True, encoding="utf-8")
    if done.returncode > 1:
        sys.exit(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.returncode == 0, done.stdout.strip()


def _commit(cfg, ref):
    found, sha = _git_answer(cfg, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return sha if found else None


def _upstream_main(cfg):
    return f"refs/remotes/{cfg.upstream_remote}/main"


def guard(cfg, branch):
    """The commit of a local branch that may be made public. Exits when it may not."""
    if not branch.startswith("perf/"):
        sys.exit(f"Refused: '{branch}' is not named perf/…, so it is not pushed. "
                 "Use perf/NAME, pr:N or upstream:REF.")
    sha = _commit(cfg, f"refs/heads/{branch}")
    if not sha:
        sys.exit(f"There is no local branch '{branch}' in the Lucent clone.")
    for private in cfg.private_branches:
        private_sha = _commit(cfg, f"refs/heads/{private}")
        if not private_sha:
            sys.exit(f"Refused: the private branch '{private}' from {SETTINGS.name} does not exist, "
                     f"so '{branch}' cannot be checked. Nothing was pushed.")
        for shared in _git_answer(cfg, "merge-base", "--all", sha, private_sha)[1].split():
            if not _git_answer(cfg, "merge-base", "--is-ancestor", shared, _upstream_main(cfg))[0]:
                sys.exit(f"Refused: '{branch}' contains commits of the private branch '{private}' "
                         f"({shared[:10]} is not in upstream main). Nothing was pushed.")
    return sha


def resolve(cfg, spec):
    """Where the workflow finds a version. A local branch has passed the guard afterwards, but is not pushed yet."""
    kind, _, value = spec.partition(":")
    if kind == "upstream" and value:
        return Side(UPSTREAM, value)
    if kind == "pr" and value.isdigit():
        return Side(UPSTREAM, f"refs/pull/{value}/head")
    return Side(FORK, spec, guard(cfg, spec))


def default_base(cfg, spec, head):
    """The upstream commit the head started from."""
    if head.sha:
        found, base = _git_answer(cfg, "merge-base", head.sha, _upstream_main(cfg))
        if not found:
            sys.exit(f"'{spec}' shares no commit with upstream main; give --base.")
    elif spec.startswith("pr:"):
        head_sha = _output("gh", "api", f"repos/{UPSTREAM}/pulls/{spec[3:]}", "--jq", ".head.sha")
        base = _output("gh", "api", f"repos/{UPSTREAM}/compare/main...{head_sha}", "--jq", ".merge_base_commit.sha")
    else:
        sys.exit("--base is required when the head is upstream:REF.")
    return Side(UPSTREAM, base)


def push(cfg, side):
    """Puts exactly the commit the guard has checked on the fork."""
    print(f"Pushing {side.ref} ({side.sha[:10]}) to {FORK}")
    _git(cfg, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
         "push", cfg.fork_remote, f"{side.sha}:refs/heads/{side.ref}")


def _runs():
    return [run["databaseId"] for run in json.loads(
        _output("gh", "run", "list", "-R", LAB, "--workflow", WORKFLOW, "--json", "databaseId", "--limit", "5"))]


def start(base, head, scenarios, repeats, extra, frames):
    """Starts the workflow and returns the id of its run."""
    earlier = max(_runs(), default=0)
    fields = {"base_repo": base.repo, "base_ref": base.ref, "head_repo": head.repo, "head_ref": head.ref,
              "scenarios": scenarios, "repeats": repeats, "settings": extra, "frames": str(frames).lower()}
    answer = _output("gh", "workflow", "run", WORKFLOW, "-R", LAB,
                     *(part for name, value in fields.items() for part in ("-f", f"{name}={value}")))
    if match := re.search(r"/actions/runs/(\d+)", answer):
        return int(match[1])
    for _ in range(30):  # GitHub lists a new run after a few seconds
        time.sleep(2)
        newest = max(_runs(), default=0)
        if newest > earlier:
            return newest
    sys.exit(f"The run was requested, but GitHub does not list it yet: https://github.com/{LAB}/actions")


def fetch(run_id, name):
    """Saves the result of a finished run in results/ and prints it. Returns the exit code of the run."""
    link = f"https://github.com/{LAB}/actions/runs/{run_id}"
    run = json.loads(_output("gh", "run", "view", str(run_id), "-R", LAB, "--json", "status,conclusion"))
    if run["status"] != "completed":
        sys.exit(f"The run is not finished ({run['status']}): {link}\n"
                 f"Later: python perf.py ci --fetch {run_id}")
    with tempfile.TemporaryDirectory() as folder:
        done = subprocess.run(["gh", "run", "download", str(run_id), "-R", LAB, "-n", "results", "-D", folder],
                              capture_output=True, text=True, encoding="utf-8")
        files = list(Path(folder).rglob("*.json"))
        if done.returncode or len(files) != 1:
            sys.exit(f"The run ended with '{run['conclusion']}' and has no result: {link}\n{done.stderr.strip()}")
        text = files[0].read_text(encoding="utf-8")
    result = json.loads(text)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name or result["sides"]["head"]["label"]).strip("-")
    stamp = re.sub(r"(\d+)-(\d+)-(\d+)T(\d+):(\d+).*", r"\1\2\3-\4\5", result["when"])
    target = ROOT / "results" / f"{stamp}-{slug}.json"
    target.parent.mkdir(exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"{table.console(result)}\n\nSaved as results/{target.name}. Run: {link}")
    if run["conclusion"] != "success":
        print(f"The run ended with '{run['conclusion']}': one of its jobs failed. See the link.")
        return 1
    return 0


def main(args):
    if args.fetch:
        return fetch(args.fetch, args.name)
    cfg = settings()
    head = resolve(cfg, args.head)
    base = resolve(cfg, args.base) if args.base else default_base(cfg, args.head, head)
    for side in {head, base}:  # both have been checked before anything is pushed
        if side.sha:
            push(cfg, side)
    run_id = start(base, head, args.scenarios, args.repeats, args.settings, args.frames)
    print(f"Base {base.repo} {base.ref}\nHead {head.repo} {head.ref}\n"
          f"Run  https://github.com/{LAB}/actions/runs/{run_id}")
    if args.no_wait:
        print(f"Later: python perf.py ci --fetch {run_id}" + (f" --name {args.name}" if args.name else ""))
        return 0
    # The exit code is not needed: `fetch` asks how the run ended, and a failed test job may still have a result.
    subprocess.run(["gh", "run", "watch", str(run_id), "-R", LAB, "--exit-status", "--interval", "30"],
                   stdout=None if sys.stdout.isatty() else subprocess.DEVNULL)
    return fetch(run_id, args.name)


def new(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        sys.exit("NAME may contain letters, digits, dots, dashes and underscores.")
    cfg = settings()
    folder = ROOT / "work" / name
    _git(cfg, "fetch", cfg.upstream_remote)
    _git(cfg, "worktree", "add", str(folder), "-b", f"perf/{name}", f"{cfg.upstream_remote}/main")
    print(f"Branch perf/{name}, folder work/{name}\nNext: change and commit there, then python perf.py ci --head perf/{name}")
