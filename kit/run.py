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
FIRST_LAUNCH = 20  # the unmeasured launch that makes the profile
QUIT_TIMEOUT = 30

WORK = Path(__file__).resolve().parent.parent / "tmp" / "run"  # emptied at every start
SETTINGS = {"hasCompletedSetup": True, "language": "en", "launchAtLogin": False}
# Up to 3.0.28 the app saves no settings on its first start. The number says they are not from an older version, so the
# app upgrades nothing and fills in its own defaults.
UNSAVED = {"schema": 11}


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

    def __init__(self, folder, profile):
        self.folder, self.exe, self.profile = folder, folder / EXE, profile
        self.env = {**os.environ, "APPDATA": str(profile / "Roaming"), "LOCALAPPDATA": str(profile / "Local")}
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


def make_template(side, folder):
    """A profile the app made itself, with the setup guide marked as done."""
    template = WORK / f"template-{side}"
    with Launch(folder, template) as launch:
        try:
            launch.wait_for_dock()
            time.sleep(FIRST_LAUNCH)
            launch.check_alive()
        except LaunchError:
            save_logs(f"{side}-first", template)
            raise
    with closing(sqlite3.connect(template / "Roaming/lucent-obsidian/lucent.db")) as db:
        row = db.execute("SELECT value FROM kv WHERE key = 'settings'").fetchone()
        settings = {**(json.loads(row[0]) if row else UNSAVED), **SETTINGS}
        db.execute("INSERT OR REPLACE INTO kv (key, value, updated_at) VALUES ('settings', ?, 0)", (json.dumps(settings),))
        db.commit()
    version = started_version(launch.log())
    (template / "Roaming/lucent/exit.log").unlink()
    return template, version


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
    return dock, {"seconds": result["seconds"], "metrics": {
        "first_frame_ms": first_frame_ms(launch.log()),
        "dock_visible_ms": visible_ms,
        "cpu_ms": result["metrics"]["cpu_ms_per_min"] * result["seconds"] / 60,
        "private_mb": result["metrics"]["private_mb"],
    }}


def one_run(side, repeat, folder, template, scenarios):
    """The `runs` entry of one launch. `error` is there only when something went wrong."""
    profile = WORK / f"{side}-{repeat}"
    shutil.copytree(template, profile)
    run = {"side": side, "repeat": repeat, "scenarios": {}}
    launch = Launch(folder, profile)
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
    folders = {"base": Path(args.base).resolve(), "head": Path(args.head).resolve()}
    win.use_real_pixels()
    snapshot()  # the first one loads Windows' counter library
    shutil.rmtree(WORK, ignore_errors=True)

    result = {
        "schema": 1,
        "when": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "machine": win.machine(),
        "sides": {},
        "config": {"scenarios": [name for name in SCENARIOS if name in scenarios], "repeats": args.repeats},
        "runs": [],
    }
    print(json.dumps(result["machine"]))
    templates = {}
    for side in SIDES:
        templates[side], version = make_template(side, folders[side])
        result["sides"][side] = {"label": getattr(args, f"label_{side}"), "sha": getattr(args, f"sha_{side}"),
                                 "version": version}
    print(subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Process | ? { $_.StartTime -and $_.SessionId -ne 0 } | Sort StartTime | % { $_.StartTime.ToString('HH:mm:ss') + ' ' + $_.Name }"], capture_output=True, text=True).stdout)
    for icon in templates["base"].rglob("313e69dd3bcd04ac.png"):
        print("removed", icon)
        icon.unlink()
    for repeat, side in launch_order(args.repeats):
        run = one_run(side, repeat, folders[side], templates[side], scenarios)
        result["runs"].append(run)
        print(f"{side} {repeat}: {run.get('error') or 'ok'}")
        for name, scenario in run["scenarios"].items():
            print(f"  {name}: {json.dumps(scenario['metrics'])}")

    result["summary"] = stats.summarize(result["runs"])
    Path(args.out).write_text(json.dumps(result, indent=1), "utf-8")
    if args.summary:
        Path(args.summary).write_text(table.markdown(result), "utf-8")
    return 1 if any("error" in run for run in result["runs"]) else 0
