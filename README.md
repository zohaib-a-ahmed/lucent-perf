# lucent-perf

lucent-perf measures what the Windows taskbar app [Lucent Obsidian](https://github.com/Ayoub-Yone/Lucent-Obsidian) costs: processor time, wake-ups and memory.
It builds two versions of Lucent on a GitHub runner, puts both through the same scripted scenarios on one machine, and compares them.
Its purpose is to show whether a change makes Lucent cheaper before that change is offered upstream.

## The loop

1. **Find a cost.** Read the Lucent that is running with `python perf.py probe`, or measure a release with `ci`.
   The thread names show where the time goes.
2. **Start an experiment:** `python perf.py new less-polling`. This makes the branch `perf/less-polling` from upstream
   `main`, in the folder `work/less-polling`.
3. **Change one thing** there and commit it.
4. **Measure:** `python perf.py ci --head perf/less-polling`. The branch is pushed to the fork, measured against the
   upstream commit it started from, and the result is saved in `results/`.
5. **Write the result in [LEDGER.md](LEDGER.md),** also when the change did not help.
6. **Offer what is better:** `python perf.py report results/FILE.json` prints the text for a pull request.

## Commands

You need Windows, Python 3.13 or newer, `git`, and [`gh`](https://cli.github.com) signed in. There is nothing to install.

| Command | What it does |
| --- | --- |
| `python perf.py probe [--seconds 30] [--json FILE]` | Reads what the running Lucent costs. Changes nothing. |
| `python perf.py new NAME` | Makes a branch and a folder for an experiment. |
| `python perf.py ci --head REF [--base REF] [--name T] [--scenarios a,b] [--repeats N] [--settings JSON] [--no-wait]` | Measures on GitHub, waits, saves the result and shows it. |
| `python perf.py ci --fetch RUN_ID [--name T]` | Fetches the result of an earlier run. |
| `python perf.py compare RESULT.json` | Shows the tables of a result file. |
| `python perf.py report RESULT.json` | Prints the tables as Markdown for a pull request. |
| `python perf.py run --base DIR --head DIR …` | The measurement itself. The workflow calls it. It starts and stops Lucent and moves the pointer, so do not run it on a PC you are using. |

`REF` is one of:

- `perf/NAME`: a local branch. It is pushed to the fork first.
- `pr:N`: pull request N of upstream.
- `upstream:REF`: a branch, tag or commit of upstream, for example `upstream:v3.0.29`. This form needs `--base`.

Without `--base`, the head is compared with the commit where it left upstream `main`.

`new` and `ci` need a file `local.json` beside `perf.py`. It is not part of the repository:

```json
{
  "lucent_clone": "C:/path/to/your/clone/of/Lucent-Obsidian",
  "upstream_remote": "upstream",
  "fork_remote": "fork",
  "private_branches": ["my-private-branch"]
}
```

`upstream_remote` and `fork_remote` are the names of the git remotes in that clone. `private_branches` lists local
branches that must never become public. `ci` refuses to push a branch that contains their commits.

The names of the GitHub repositories are constants at the top of `kit/ci.py`. Change them to use your own fork.

## How a measurement works

Lucent starts the way a user's copy does, takes over the taskbar, and brings up its helper processes. Each run starts
with a fresh profile and goes through these scenarios:

| Scenario | What happens | Length |
| --- | --- | --- |
| `startup` | Lucent starts. Measured: the time to the first frame and to a visible dock, and processor time and memory after 15 s. | 15 s |
| `idle` | Nothing. The pointer is away from the dock. | 60 s |
| `windows` | Three plain windows open, take focus, maximize, restore, minimize, move and close on a fixed timeline. | 30 s |
| `fullscreen` | One window covers the whole screen. | 30 s |
| `hover` | The pointer moves along the dock and back at a fixed speed. | 15 s |
| `game` | As `fullscreen`, but Lucent takes the window for a game and goes into its game mode. | 30 s |
| `near` | Nothing, with the pointer lying still a little above the bar's window. | 30 s |
| `low` | Nothing, with the pointer lying still inside that window, above the bar. | 30 s |
| `on` | Nothing, with the pointer lying still on the bar. | 30 s |
| `aim` | As `game`, with a mouse that moves 500 times a second. Also measured: how long Windows needs to deliver a movement. | 30 s |
| `mouse` | The same moving mouse on the empty desktop. | 30 s |

Lucent runs with the settings of a new installation. `--settings '{"autoHideDock": true}'` measures it with others.
The names are the keys Lucent uses in its own database.

Base and head run in turn on the same machine, five times each by default. The order alternates: base first, then head
first. This way a slow phase of the machine affects both sides.

Before anything is measured, each side makes its profile again until two in a row are the same. A profile made while
the machine is still starting its own programs lacks cached icons, and every run from it would then do extra work.

The tables show the median of the runs. A difference gets a verdict by this rule:

- **better** or **worse**: the ranges of the two sides do not overlap, and the medians differ by more than twice the
  larger scatter and by at least 1 %. The scatter is half the distance between the lowest and the highest run of one
  side.
- **same**: everything else.
- **too few runs**: a side has fewer than three runs.

The measurement itself is checked with an A/A run: the same version on both sides. Every verdict must then be `same`.

## What it can see

Two A/A runs with five repeats showed how much the totals move by themselves on GitHub's machines. A change that is
larger than this gets a verdict on any machine; a calm machine also shows smaller ones:

| Metric | idle | windows | fullscreen | hover |
| --- | --- | --- | --- | --- |
| CPU time | 18 % | 21 % | 21 % | 12 % |
| Wake-ups | 5 % | 4 % | 15 % | 26 % |
| Private memory | 13 % | 11 % | 11 % | 2 % |

At startup: 11 % for the first frame, 11 % for CPU time.

A change inside one small process is easier to see in that process's own rows than in the totals.

The `game` scenario has one A/A run, with seven repeats. Its wake-ups moved by 4 % and its CPU time by 2 %, but single
runs of the same version were up to 60 % apart in CPU time, so only a large change gets a verdict there.

Five A/A runs in a row had no wrong verdict. One can still happen: repeat a run whose verdict surprises you, or use
`--repeats 7`.

## How to read a table

- Lower is better in every row.
- **Base** and **Head** are medians. **Change** is head against base in percent.
- **Spread** is the lowest and the highest run of each side. A wide spread means the number is not steady.
- A line "Incomplete" above the tables names runs that failed. The result file says why.
- **Verdict** is the column that counts. A large percentage with the verdict `same` is noise.
- **CPU time (ms/min)** is the processor time used per minute, all Lucent processes together. 600 ms/min is 1 % of one
  processor core.
- Rows that start with **Dock**, **Guardian** or **Key helper** show one of Lucent's processes alone; the rows above
  them are the totals of all processes.
- **Wake-ups (/min)** counts how often a thread was put on a processor. Many wake-ups keep a laptop's processor from
  sleeping, even when each one is short.
- Under `idle`, a second table shows the five threads that cost most. It covers Lucent's main process.

## Limits

- GitHub's machines have no graphics card. Windows draws with the processor there, so drawing costs CPU time, and the
  graphics rows count that software drawing. `probe` shows a real card's numbers on a PC that has one.
- Numbers from different runs are not comparable, because GitHub's machines differ. Compare only inside one result file.
- A run with five repeats of all scenarios takes about 75 minutes: up to 12 for a build that is not cached, and 63 for
  the measurement.
- The scenarios use a small screen and a fresh profile. A real setup costs more or less than that.

## License

MIT, see [LICENSE](LICENSE). Lucent Obsidian is a separate project with its own license.
