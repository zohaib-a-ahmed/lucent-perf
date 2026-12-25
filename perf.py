"""Measures what Lucent Obsidian costs, before and after a change. See README.md."""
import argparse
import json
import sys
import time
from pathlib import Path

SCENARIOS = "startup,idle,windows,fullscreen,hover,game,near,low,on"
REPO_URL = "https://github.com/zohaib-a-ahmed/lucent-perf"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run(args):
    from kit import run as runner
    return runner.main(args)


def probe(args):
    from kit import sample, table
    before = sample.snapshot()
    if not before["processes"]:
        sys.exit(f"{sample.IMAGE} is not running.")
    time.sleep(args.seconds)
    result = sample.cost(before, sample.snapshot())

    metrics = [[table.NAMES[name], "n/a" if value is None else table.number(value)]
               for name, value in result["metrics"].items()]
    threads = sorted(result["by_thread"].items(), key=lambda item: -item[1]["cpu_ms_per_min"])
    print(f"{sample.IMAGE} over {result['seconds']:.1f} s\n")
    print(table.grid(["Metric", "All processes"], metrics), end="\n\n")
    print(table.grid(["Process", *map(table.label, ("cpu_ms_per_min", "wakeups_per_min", "private_mb", "threads"))],
                     [[name, *map(table.number, cost.values())] for name, cost in result["by_process"].items()]),
          end="\n\n")
    print(table.grid(["Thread (main process)", "CPU (ms/min)", "Wake-ups (/min)"],
                     [[name, *map(table.number, cost.values())] for name, cost in threads if any(cost.values())]))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1), encoding="utf-8")


def compare(args):
    from kit import table
    print(table.console(load(args.result)))


def report(args):
    from kit import table
    result = load(args.result)
    print(table.markdown(result))
    print(f"""### How this was measured

Both versions were built the same way and run in turn on one machine, {result['config']['repeats']} times each. The order
alternates: base first, then head first. Every run starts with a fresh profile and goes through the same scripted
scenarios: {', '.join(result['config']['scenarios'])}. The tables show medians. A difference counts as better or worse
only when the ranges of the two sides do not overlap and the medians differ by more than twice the larger scatter
(half the range of one side). Lower is better for every metric. Scripts and details: {REPO_URL}""")


def new(args):
    from kit import ci
    ci.new(args.name)


def ci(args):
    from kit import ci as github
    return github.main(args)


def parse(argv=None):
    parser = argparse.ArgumentParser(prog="perf.py", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(handler, text):
        sub = commands.add_parser(handler.__name__, help=text, description=text)
        sub.set_defaults(handler=handler)
        return sub

    def measurement(sub):
        sub.add_argument("--scenarios", default=SCENARIOS, help="comma-separated (default: all)")
        sub.add_argument("--repeats", type=int, default=5, help="runs per side (default: 5)")
        sub.add_argument("--settings", default="{}", metavar="JSON", help='Lucent settings, such as {"autoHideDock": true}')
        sub.add_argument("--frames", action="store_true", help="also count the frames Lucent draws; the logging costs a little")

    sub = command(run, "measure two builds; only on a machine where no other Lucent runs")
    sub.add_argument("--base", required=True, metavar="DIR", help="folder with the base lucent-obsidian.exe")
    sub.add_argument("--head", required=True, metavar="DIR", help="folder with the head lucent-obsidian.exe")
    measurement(sub)
    sub.add_argument("--out", default="results.json", metavar="FILE")
    sub.add_argument("--summary", metavar="FILE", help="also write the Markdown table here")
    for side in ("base", "head"):
        sub.add_argument(f"--label-{side}", default=side, metavar="TEXT")
        sub.add_argument(f"--sha-{side}", default="", metavar="SHA")

    sub = command(probe, "read what the running Lucent costs, without touching it")
    sub.add_argument("--seconds", type=float, default=30)
    sub.add_argument("--json", metavar="FILE")

    command(compare, "show the tables of a result file").add_argument("result", metavar="RESULT.json")
    command(report, "Markdown for a pull request").add_argument("result", metavar="RESULT.json")
    command(new, "make a worktree for an experiment, from upstream main").add_argument("name", metavar="NAME")

    sub = command(ci, "measure on a GitHub runner and fetch the result")
    source = sub.add_mutually_exclusive_group(required=True)
    source.add_argument("--head", metavar="REF", help="perf/NAME, pr:N or upstream:REF")
    source.add_argument("--fetch", type=int, metavar="RUN_ID", help="fetch the result of an earlier run")
    sub.add_argument("--base", metavar="REF", help="default: where head left upstream main")
    sub.add_argument("--name", metavar="TEXT", help="name of the result file")
    measurement(sub)
    sub.add_argument("--no-wait", action="store_true", help="only start the run")
    return parser.parse_args(argv)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    arguments = parse()
    sys.exit(arguments.handler(arguments))
