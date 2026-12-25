# Ledger

One line for every measured idea, newest at the bottom, with the decision: kept, dropped or sent upstream.

| Date | Idea | Branch or pull request | Result file | What changed in numbers | Decision |
| --- | --- | --- | --- | --- | --- |
| 2026-12-25 | A/A check: 3.0.29 against itself | `upstream:v3.0.29` | [20261225-aa-v3.0.29.json](results/20261225-aa-v3.0.29.json) | Every verdict `same`. Idle: 249 ms/min of CPU, 4,002 wake-ups/min, 60 MB private memory. | baseline |
| 2026-12-25 | Release 3.0.28 against 3.0.29 | `upstream:v3.0.28`, `upstream:v3.0.29` | [20261225-v3.0.28-v3.0.29.json](results/20261225-v3.0.28-v3.0.29.json) | Every verdict `same`: 3.0.29 costs what 3.0.28 cost. | baseline |
| 2026-12-25 | The guardian copy stays asleep: it ran the floating-window watcher, 7 wake-ups a second, with no window to watch | `perf/guardian-keeper` | [20261225-0638-guardian-keeper.json](results/20261225-0638-guardian-keeper.json) | Every verdict `same`. The lab still started Lucent with `--keep-taskbar`, and in that mode no guardian runs, so the change could not show. The lab now starts Lucent the way users do. | measure again |
| 2026-12-25 | The same change, with the guardian running in the lab | `perf/guardian-keeper` | [20261225-0719-guardian-keeper.json](results/20261225-0719-guardian-keeper.json) | Idle: 6,361 to 5,949 wake-ups/min (-6.5 %, `better`). A fullscreen app in front: 10,507 to 8,083 wake-ups/min (-23 %) and 349 to 302 ms/min of CPU (-14 %), both `better`. All else `same`. Upstream's tests pass. | kept; to be confirmed once the A/A check is clean in this mode |
