"""Renders one result file as text for the console or as Markdown."""
import json
import re
from statistics import median

NAMES = {
    "cpu_ms_per_min": "CPU time (ms/min)",
    "wakeups_per_min": "Wake-ups (/min)",
    "private_mb": "Private memory (MB)",
    "working_set_mb": "Working set (MB)",
    "handles": "Handles",
    "threads": "Threads",
    "processes": "Processes",
    "gpu_ms_per_min": "Graphics time (ms/min)",
    "gpu_mb": "Graphics memory (MB)",
    "mouse_us": "A mouse movement (µs)",
    "mouse_slow_us": "The slowest 1 % take over (µs)",
    "first_frame_ms": "First frame (ms)",
    "dock_visible_ms": "Dock visible (ms)",
    "cpu_ms": "CPU time (ms)",
}
METRIC_HEADER = ["Metric", "Base", "Head", "Change", "Spread (base / head)", "Verdict"]
THREAD_HEADER = ["Thread", "Base CPU (ms/min)", "Head CPU (ms/min)", "Base wake-ups (/min)", "Head wake-ups (/min)"]
TOP_THREADS = 5


def label(metric):
    """The readable name of a metric; "guardian: wakeups_per_min" becomes "Guardian: wake-ups (/min)"."""
    process, _, name = metric.rpartition(": ")
    text = NAMES.get(name, name)
    if not process:
        return text
    return f"{process[0].upper()}{process[1:]}: {text if text.startswith('CPU') else text[0].lower() + text[1:]}"


def number(value):
    if value == int(value) or abs(value) >= 100:
        return f"{value:,.0f}"
    return f"{value:,.1f}" if abs(value) >= 1 else f"{value:.2f}"


def _side(side):
    label, sha = side["label"], side.get("sha") or ""
    if re.fullmatch(r"[0-9a-f]{40}", label):
        label = label[:10]
    return label if not sha or sha.startswith(label) else f"{label} ({sha[:10]})"


def _heading(result):
    machine, sides = result["machine"], result["sides"]
    where = "a GitHub runner" if machine["where"] == "github" else "a local machine"
    graphics = ", ".join(machine["gpu"]) or "none"
    failed = [f"{run['side']} {run['repeat']}" for run in result["runs"] if "error" in run]
    changed = ", ".join(f"{name} = {json.dumps(value)}" for name, value in result["config"].get("settings", {}).items())
    return [
        f"Base {_side(sides['base'])} against head {_side(sides['head'])}, {result['config']['repeats']} runs each.",
        f"Measured on {where}: {machine['os']}, {machine['cpu']}, {machine['logical_cpus']} logical CPUs, "
        f"{number(machine['ram_gb'])} GB memory, graphics: {graphics}, screen {machine['screen']}.",
        *([f"Lucent's settings differ from a new installation: {changed}."] if changed else []),
        *([f"Incomplete: these runs failed: {', '.join(failed)}."] if failed else []),
    ]


def _metric_rows(metrics):
    for metric, row in metrics.items():
        base, head, delta = row["base"], row["head"], row["delta_pct"]
        spread = " / ".join(f"{number(side['min'])} to {number(side['max'])}" for side in (base, head))
        yield [label(metric), number(base["median"]), number(head["median"]),
               "n/a" if delta is None else f"{delta:+.1f}%", spread, row["verdict"]]


def _thread_rows(result, scenario):
    """The threads that cost most on either side, by the median of the runs. A thread missing from a run cost nothing."""
    runs = {"base": [], "head": []}
    for run in result["runs"]:
        if threads := run["scenarios"].get(scenario, {}).get("by_thread"):
            runs[run["side"]].append(threads)
    if not runs["base"] or not runs["head"]:
        return []

    def middle(side, name, field):
        return median(threads.get(name, {}).get(field, 0) for threads in runs[side])

    rows = {name: [middle(side, name, field) for field in ("cpu_ms_per_min", "wakeups_per_min") for side in runs]
            for name in {name for side in runs.values() for threads in side for name in threads}}
    top = sorted(rows, key=lambda name: (-max(rows[name][:2]), name))[:TOP_THREADS]
    return [[name, *map(number, rows[name])] for name in top]


def _tables(result):
    """(title, header, rows) of every table, in the order they are shown."""
    for scenario, metrics in result["summary"].items():
        yield scenario, METRIC_HEADER, list(_metric_rows(metrics))
        if scenario == "idle" and (rows := _thread_rows(result, scenario)):
            yield "idle, the threads that cost most", THREAD_HEADER, rows


def grid(header, rows):
    """Plain text table: first column to the left, the others to the right."""
    widths = [max(map(len, column)) for column in zip(header, *rows)]
    return "\n".join(
        "  ".join(cell.ljust(width) if i == 0 else cell.rjust(width) for i, (cell, width) in enumerate(zip(row, widths)))
        for row in [header, ["-" * width for width in widths], *rows])


def console(result: dict) -> str:
    return "\n".join([*_heading(result), *(f"\n{title}\n{grid(header, rows)}" for title, header, rows in _tables(result))])


def markdown(result: dict) -> str:
    def line(cells):
        return "| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |"

    blocks = ["  \n".join(_heading(result))]  # two spaces: a line break inside the paragraph
    for title, header, rows in _tables(result):
        rule = "| --- |" + " ---: |" * (len(header) - 1)
        blocks.append("\n".join([f"### {title}", "", line(header), rule, *map(line, rows)]))
    return "\n\n".join(blocks) + "\n"
