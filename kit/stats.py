"""Medians, ranges and verdicts for the runs of one measurement. Lower is better for every metric."""
from statistics import median

MIN_RUNS = 3
MIN_CHANGE = 0.01  # of the base median: a count that hardly moves would otherwise flip on two handles more


def describe(values):
    return {"median": median(values), "min": min(values), "max": max(values)}


def verdict(base, head):
    """Whether head differs from base by more than the runs differ among themselves, and by at least 1 %."""
    if min(len(base), len(head)) < MIN_RUNS:
        return "too few runs"
    apart = max(head) < min(base) or max(base) < min(head)
    scatter = max(max(side) - min(side) for side in (base, head)) / 2
    difference = median(head) - median(base)
    if not apart or abs(difference) <= 2 * scatter or abs(difference) < MIN_CHANGE * abs(median(base)):
        return "same"
    return "better" if difference < 0 else "worse"


def _delta_pct(base, head):
    """Change in percent; None when the base is zero and the head is not."""
    if base == head:
        return 0.0
    return (head - base) / base * 100 if base else None


def _readings(reading):
    """(metric, value) of one scenario: the totals, then each process as "guardian: wakeups_per_min"."""
    yield from reading.get("metrics", {}).items()
    for process, metrics in reading.get("by_process", {}).items():
        for metric, value in metrics.items():
            yield f"{process}: {metric}", value


def summarize(runs: list) -> dict:
    """{scenario: {metric: {"base", "head", "delta_pct", "verdict"}}} for every metric both sides have values for."""
    values = {}
    for run in runs:
        for scenario, reading in run["scenarios"].items():
            for metric, value in _readings(reading):
                sides = values.setdefault(scenario, {}).setdefault(metric, {"base": [], "head": []})
                if value is not None:
                    sides[run["side"]].append(value)

    summary = {}
    for scenario, metrics in values.items():
        rows = summary[scenario] = {}
        for metric, sides in metrics.items():
            if sides["base"] and sides["head"]:
                base, head = describe(sides["base"]), describe(sides["head"])
                rows[metric] = {"base": base, "head": head,
                                "delta_pct": _delta_pct(base["median"], head["median"]),
                                "verdict": verdict(sides["base"], sides["head"])}
    return summary
