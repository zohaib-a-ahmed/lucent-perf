"""Starts two builds of Lucent in turn, puts both through the same scenarios and writes the result file."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from kit import scenes, stats, table, win
from kit.sample import cost, snapshot

EXE = "lucent-obsidian.exe"
DOCK_CLASS = "LucentObsidianDock"
SCENARIOS = ["startup", *scenes.SCENES]
SIDES = ("base", "head")

DOCK_TIMEOUT = 60  # seconds
STARTUP = 15
SETTLE = 10
FIRST_LAUNCH = 20  # the unmeasured launches that make the profiles
TEMPLATE_ATTEMPTS = 6
QUIT_TIMEOUT = 30

WORK = Path(__file__).resolve().parent.parent / "tmp" / "run"  # emptied at every start
SETTINGS = {"hasCompletedSetup": True, "language": "en", "launchAtLogin": False}
# Up to 3.0.28 the app saves no settings on its first start. The number says they are not from an older version, so the
# app upgrades nothing and fills in its own defaults.
UNSAVED = {"schema": 11}


def frames_between(log, start, end):
    """How many frames the app's timing log has between two moments, in seconds since 1970."""
    times = (int(line.split(" ", 1)[0]) / 1000 for line in log.splitlines() if " render " in line)
    return sum(start <= at < end for at in times)


class LaunchError(Exception):
    """This launch did not work; the message says why."""


def launch_order(repeats):
    """[(repeat, side)]: base first, then head first, and so on, so that a drifting machine is fair to both."""
    return [(n, side) for n in range(1, repeats + 1) for side in (SIDES if n % 2 else SIDES[::-1])]


def started_version(log):
    """The version from the app's own log, or None."""
    match = re.search(r"lucent-obsidian: started (\S+)", log)
    return match and match[1]


def first_frame_ms(log):
    """Process start to first frame from the app's own log; None when it is missing or the app could not tell."""
    match = re.search(r"lucent-obsidian: startup .*\bprocess_to_first_frame_ms=(\d+)", log)
    return match and int(match[1])


class Launch:
    """One running copy of the app with a profile folder of its own. Leaving the `with` block closes it.
    It starts the way a user's copy starts: it takes over the taskbar, which also brings up its guardian process."""

    def __init__(self, folder, profile, count_frames=False):
        self.folder, self.exe, self.profile = folder, folder / EXE, profile
        self.env = {**os.environ, "APPDATA": str(profile / "Roaming"), "LOCALAPPDATA": str(profile / "Local")}
        if count_frames:
            self.env["LUCENT_PERF"] = "1"  # the app then logs every frame that takes longer than 4 ms
        self.leftovers = 0

    def __enter__(self):
        for name in ("Roaming", "Local"):
            (self.profile / name).mkdir(parents=True, exist_ok=True)
        win.park_pointer()
        self.stderr = open(self.profile / "stderr.log", "wb")
        self.started = time.perf_counter()
        self.process = subprocess.Popen([self.exe], env=self.env, cwd=self.folder,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.stderr)
        return self

    def __exit__(self, *_):
        try:
            subprocess.run([self.exe, "--quit"], env=self.env, timeout=QUIT_TIMEOUT, check=False)
        except subprocess.TimeoutExpired:
            pass  # what is still running is counted and ended below
        left = win.processes_in(self.folder)
        self.leftovers = len(left)
        for pid in left:
            win.end_process(pid)
        self.process.wait(QUIT_TIMEOUT)
        self.stderr.close()

    def log(self):
        try:
            return (self.profile / "Roaming/lucent/exit.log").read_text("utf-8", "replace")
        except FileNotFoundError:
            return ""

    def frame_log(self):
        try:
            return (self.profile / "Roaming/lucent-obsidian/perf.log").read_text("utf-8", "replace")
        except FileNotFoundError:
            return ""

    def check_alive(self):
        if self.process.poll() is not None:
            raise LaunchError(f"the app ended with code {self.process.returncode}")

    def wait_for_dock(self):
        """(window, milliseconds since the start) of the first visible dock."""
        while (now := time.perf_counter()) < self.started + DOCK_TIMEOUT:
            if window := win.visible_window(DOCK_CLASS):
                return window, (now - self.started) * 1000
            self.check_alive()
            time.sleep(0.005)
        raise LaunchError(f"no visible dock after {DOCK_TIMEOUT} s")


def contents(profile):
    """What the app has put into a profile, without the values: file names and database keys.

    Which tray icons it remembers is left out: Windows shows and removes some of its own all the time.
    """
    data = profile / "Roaming/lucent-obsidian"
    names = {str(file.relative_to(data)) for file in data.rglob("*") if file.is_file()}
    with closing(sqlite3.connect(data / "lucent.db")) as db:
        names |= {f"kv {key}" for key, in db.execute("SELECT key FROM kv")}
    return names


def make_template(side, attempt, folder, extra):
    """(profile, contents, version): a profile the app made itself, with the setup guide marked as done and the
    `extra` settings."""
    template = WORK / f"template-{side}-{attempt}"
    with Launch(folder, template) as launch:
        try:
            launch.wait_for_dock()
            time.sleep(FIRST_LAUNCH)
            launch.check_alive()
        except LaunchError:
            save_logs(f"{side}-first-{attempt}", template)
            raise
    with closing(sqlite3.connect(template / "Roaming/lucent-obsidian/lucent.db")) as db:
        row = db.execute("SELECT value FROM kv WHERE key = 'settings'").fetchone()
        settings = {**(json.loads(row[0]) if row else UNSAVED), **SETTINGS, **extra}
        db.execute("INSERT OR REPLACE INTO kv (key, value, updated_at) VALUES ('settings', ?, 0)", (json.dumps(settings),))
        db.commit()
    version = started_version(launch.log())
    (template / "Roaming/lucent/exit.log").unlink()
    return template, contents(template), version


def settled(earlier, latest, same_build):
    """Whether both sides made the same profile twice in a row; one build must also make the same one on both sides.

    Each argument is {side: contents}."""
    return earlier == latest and (not same_build or latest["base"] == latest["head"])


def make_templates(folders, same_build, extra):
    """{side: (profile, version)}.

    Programs that start with Windows are still appearing during the first launches. A profile made before one of them
    misses its icon, and then every launch from that profile has to fetch it. So both sides make new profiles until
    nothing changes any more.
    """
    earlier = None
    for attempt in range(1, TEMPLATE_ATTEMPTS + 1):
        made = {side: make_template(side, attempt, folders[side], extra) for side in SIDES}
        latest = {side: made[side][1] for side in SIDES}
        for side in SIDES:
            print(f"profile {attempt} {side}: {', '.join(sorted(latest[side]))}")
        if settled(earlier, latest, same_build):
            return {side: (made[side][0], made[side][2]) for side in SIDES}
        earlier = latest
    raise LaunchError(f"the first profiles still differ after {TEMPLATE_ATTEMPTS} attempts")


def save_logs(name, profile):
    target = WORK / "logs" / name
    target.mkdir(parents=True)
    for log in (profile / "Roaming/lucent/exit.log", profile / "stderr.log"):
        if log.exists():
            shutil.copy(log, target)


def measure_startup(launch):
    before = snapshot()
    dock, visible_ms = launch.wait_for_dock()
    scenes.sleep_until(launch.started + STARTUP)
    result = cost(before, snapshot())
    return dock, {**result, "metrics": {
        "first_frame_ms": first_frame_ms(launch.log()),
        "dock_visible_ms": visible_ms,
        "cpu_ms": result["metrics"]["cpu_ms_per_min"] * result["seconds"] / 60,
        "private_mb": result["metrics"]["private_mb"],
    }}


def one_run(side, repeat, folder, template, scenarios, count_frames):
    """The `runs` entry of one launch. `error` is there only when something went wrong."""
    profile = WORK / f"{side}-{repeat}"
    shutil.copytree(template, profile)
    run = {"side": side, "repeat": repeat, "scenarios": {}}
    launch = Launch(folder, profile, count_frames)
    try:
        with launch:
            dock, startup = measure_startup(launch)
            if "startup" in scenarios:
                run["scenarios"]["startup"] = startup
            time.sleep(SETTLE)
            for name, scene in scenes.SCENES.items():
                if name in scenarios:
                    result = scene(dock)
                    launch.check_alive()
                    if count_frames:
                        frames = frames_between(launch.frame_log(), result["started"], result["started"] + result["seconds"])
                        result["metrics"]["frames_per_min"] = frames * 60 / result["seconds"]
                    run["scenarios"][name] = result
                    time.sleep(scenes.PAUSE)
    except (LaunchError, scenes.SceneError) as error:
        tail = "\n".join(launch.log().splitlines()[-15:])
        run["error"] = f"{error}\n{tail}"
        save_logs(f"{side}-{repeat}", profile)
    if launch.leftovers:
        run["leftovers"] = launch.leftovers
    return run


def main(args):
    scenarios = args.scenarios.split(",")
    if unknown := set(scenarios) - set(SCENARIOS):
        raise SystemExit(f"unknown scenarios: {', '.join(sorted(unknown))}")
    extra = json.loads(args.settings)
    folders = {"base": Path(args.base).resolve(), "head": Path(args.head).resolve()}
    win.use_real_pixels()
    snapshot()  # the first one loads Windows' counter library
    shutil.rmtree(WORK, ignore_errors=True)

    result = {
        "schema": 1,
        "when": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "machine": win.machine(),
        "sides": {},
        "config": {"scenarios": [name for name in SCENARIOS if name in scenarios], "repeats": args.repeats,
                   "settings": extra},
        "runs": [],
    }
    print(json.dumps(result["machine"]))
    templates = make_templates(folders, bool(args.sha_base) and args.sha_base == args.sha_head, extra)
    for side in SIDES:
        result["sides"][side] = {"label": getattr(args, f"label_{side}"), "sha": getattr(args, f"sha_{side}"),
                                 "version": templates[side][1]}
    for repeat, side in launch_order(args.repeats):
        run = one_run(side, repeat, folders[side], templates[side][0], scenarios, args.frames)
        result["runs"].append(run)
        print(f"{side} {repeat}: {run.get('error') or 'ok'}")
        for name, scenario in run["scenarios"].items():
            print(f"  {name}: {json.dumps(scenario['metrics'])}")

    result["summary"] = stats.summarize(result["runs"])
    Path(args.out).write_text(json.dumps(result, indent=1), "utf-8")
    if args.summary:
        Path(args.summary).write_text(table.markdown(result), "utf-8")
    return 1 if any("error" in run for run in result["runs"]) else 0
