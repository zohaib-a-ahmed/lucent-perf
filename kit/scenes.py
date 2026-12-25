"""The scripted scenarios. Every launch gets the same calls at the same moments."""
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

from kit import win
from kit.sample import cost, snapshot

ROOT = Path(__file__).resolve().parent.parent
# Lucent takes a program for a game by its path. This is the folder and name of a packaged Unreal game.
GAME = ROOT / "tmp" / "run" / "Binaries" / "Win64" / "Dummy-Win64-Shipping.exe"

PAUSE = 3  # seconds after a scenario, so that its end does not leak into the next one

SWEEP_START, SWEEP_END, SWEEP_STEP = 0.75, 12.75, 0.015  # seconds
BAR_MIDDLE = 52  # from the bottom of the bar's window to the middle of the bar, at 100 % scaling
ABOVE_BAR = 120  # pixels; Lucent looks for the pointer more often within 240 of the window
AIM_END, AIM_STEP = 29.0, 0.002  # seconds; many gaming mice report every 1 or 2 ms


class SceneError(Exception):
    """The scenario did not happen as written, so its numbers would mean nothing."""


def sleep_until(moment):
    time.sleep(max(0, moment - time.perf_counter()))


def measure(seconds, act=lambda start: None):
    before = snapshot()
    start = time.perf_counter()
    act(start)
    sleep_until(start + seconds)
    return cost(before, snapshot())


def idle(dock):
    return measure(60)


def with_dummy(timeline, seconds, program=sys.executable, during=lambda start: None, at_the_end=lambda: None):
    """Measures while `kit/dummy.py` acts out that timeline and `during` runs. `at_the_end` runs while its last window
    is still there."""
    with subprocess.Popen([program, "-m", "kit.dummy", timeline], cwd=ROOT, text=True,
                          env={**os.environ, "PYTHONHOME": sys.base_prefix},  # a copied Python finds its library by it
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as dummy:
        if dummy.stdout.readline().strip() != "ready":
            raise SceneError("the test windows did not start")

        def go(start):
            dummy.stdin.write("go\n")
            dummy.stdin.flush()
            during(start)

        result = measure(seconds, go)
        at_the_end()
        refused = dummy.stdout.readline().strip()
    if refused != "0":
        raise SceneError(f"Windows refused to bring a test window to the front {refused or 'and it stopped'} times")
    return result


def windows(dock):
    return with_dummy("windows", 30)


def fullscreen(dock):
    return with_dummy("fullscreen", 30)


def game_program():
    """A copy of Python that Lucent takes for a game."""
    if not GAME.exists():
        GAME.parent.mkdir(parents=True, exist_ok=True)
        home = Path(sys.base_prefix)
        for library in home.glob("*.dll"):
            shutil.copy(library, GAME.parent)
        shutil.copy(home / "python.exe", GAME)
    return GAME


def game(dock, during=lambda start: None):
    def check():
        if not win.in_game_mode(dock):
            raise SceneError("Lucent did not take the test program for a game")

    return with_dummy("fullscreen", 30, game_program(), during, check)


def with_moving_mouse(scene):
    """The result of `scene(during)` while the mouse moves all the time in the middle of the screen. Windows hands a
    movement on once every program that listens to the mouse has answered, so the time it takes is the delay they
    cause."""
    width, height = win.screen_size()
    took = []

    def shake(start):
        win.move_pointer(width // 2, height // 2)
        step = 0
        while (at := start + step * AIM_STEP) < start + AIM_END:
            sleep_until(at)
            before = time.perf_counter()
            win.nudge_mouse(4 if step % 100 < 50 else -4, 0)  # to the right and back, over and over
            took.append((time.perf_counter() - before) * 1e6)
            step += 1
            if step == 50 and win.pointer()[0] == width // 2:
                raise SceneError("the mouse did not move")

    result = scene(shake)
    win.park_pointer()
    result["metrics"]["mouse_us"] = statistics.median(took)
    result["metrics"]["mouse_slow_us"] = statistics.quantiles(took, n=100)[98]
    return result


def aim(dock):
    return with_moving_mouse(lambda during: game(dock, during))


def mouse(dock):
    return with_moving_mouse(lambda during: measure(30, during))


def hover(dock):
    rect, (_, height) = win.window_rect(dock), win.screen_size()
    y = rect.bottom - round(BAR_MIDDLE * win.window_scale(dock))
    left, right = rect.left, rect.right - 1
    steps = round((SWEEP_END - SWEEP_START) / SWEEP_STEP)
    touched = False

    def sweep(start):
        nonlocal touched
        win.move_pointer((left + right) // 2, height - 1)  # the bar hides itself; the screen edge brings it back
        for i in range(steps + 1):
            sleep_until(start + SWEEP_START + i * SWEEP_STEP)
            there = 1 - abs(2 * i / steps - 1)  # 0 at the left end, 1 at the right end, back to 0
            win.move_pointer(round(left + (right - left) * there), y)
            touched = touched or win.takes_the_pointer(dock)
        win.park_pointer()

    result = measure(15, sweep)
    if not touched:
        raise SceneError("the pointer never touched the bar")
    return result


def near(dock):
    """The pointer lies still a little above the bar's window, as it does while someone reads."""
    rect = win.window_rect(dock)
    win.move_pointer((rect.left + rect.right) // 2, rect.top - ABOVE_BAR)
    result = measure(30)
    win.park_pointer()
    return result


def low(dock):
    """The pointer lies still inside the bar's window, which is as wide as the screen and taller than the bar."""
    rect = win.window_rect(dock)
    win.move_pointer((rect.left + rect.right) // 2, rect.top + 10)
    result = measure(30)
    win.park_pointer()
    return result


def on(dock):
    """The pointer lies still on the bar."""
    rect, (_, height) = win.window_rect(dock), win.screen_size()
    x = (rect.left + rect.right) // 2
    win.move_pointer(x, height - 1)  # the bar hides itself; the screen edge brings it back
    time.sleep(1)
    win.move_pointer(x, rect.bottom - round(BAR_MIDDLE * win.window_scale(dock)))
    time.sleep(2)
    result = measure(30)
    touched = win.takes_the_pointer(dock)
    win.park_pointer()
    if not touched:
        raise SceneError("the pointer did not rest on the bar")
    return result


SCENES = {"idle": idle, "windows": windows, "fullscreen": fullscreen, "hover": hover, "game": game, "near": near,
          "low": low, "on": on, "aim": aim, "mouse": mouse}
