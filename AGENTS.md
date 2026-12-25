# Rules for agents in this repository

`README.md` explains the tool. These rules say how to work with it.

- **Heavy work runs only on GitHub.** Builds, tests and measurements of Lucent go through `python perf.py ci`.
  Do not run `cargo` or `python perf.py run` on the owner's PC. `probe` is allowed there: it only reads.
- **Do not touch the Lucent that is running on the owner's PC.** Do not start a second one.
- **Experiment branches start from upstream `main` and are named `perf/<name>`.** Make them with `python perf.py new <name>`.
  `ci` pushes no other branch, and it refuses a branch that contains commits of a private branch. Do not work around that check.
- **One idea per branch.** Two ideas in one branch cannot be told apart in the numbers.
- **Every run gets a line in `LEDGER.md`,** also a run that did not help. Commit the result file with it.
- **A result counts only with the verdict rule.** Say "better" or "worse" only where the table says so.
  A difference marked `same` is not an improvement, however good the percentage looks.
- **Compare only inside one result file.** Numbers from different runs come from different machines.
- **The owner decides about pull requests.** Do not open one, and do not comment upstream, without being asked.
- **Nothing here runs by itself.** Do not add schedules or triggers on push.
- **This repository is public.** Do not commit personal paths, names or private settings. `local.json` stays out of git.
- The code uses Python's standard library only. `python -m unittest discover -s tests` must pass before a commit.
