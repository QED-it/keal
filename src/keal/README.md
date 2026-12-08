# The `keal` package

`cli.py` is the `keal` command (`pyproject.toml`'s entry point; `python -m keal` too). Each
command is a module here or a script in `sh/`: `keal bootstrap` runs `bootstrap.py`, `setup`
`sh/setup.sh`, `extract` `extract.py`, `check` `ci_checks.py`, `gap-report` `gap_report.py`,
`fetch` `sh/fetch.sh`. `project.py` finds the project a command works on, from the working
directory, checks it pins this keal and the toolchain this keal is written for, and writes a
new one from `template/`. Run in this order:

| Module | Purpose |
| --- | --- |
| `bootstrap.py` | Once, in an empty directory outside any git repo: write the project template, pin a Rust repo, build the toolchain if missing or stale, pick and extract one target, commit. The Lean build is `setup.sh lean`'s. |
| `setup.sh` | Once, on a clone of the project (`bootstrap.py` covers the toolchain stage); both stages unless one is named. `toolchain`: clone the `repos.lock` pins into `vendor/` (+ `patches/pre/`), build Charon (Rust) and Aeneas (OCaml) if missing or stale, then delete their build trees (`KEEP_BUILD=1` keeps them). `lean`: Mathlib cache, extract every target, `lake build` (the Aeneas Lean library, then `libs/`: every proof kernel-checked). |
| `extract.py` | After changing `targets.toml`, a patch or a `repos.lock` pin: for each target, translate its Rust to Lean (Charon, then Aeneas), apply `patches/post/`, copy a usable model into `libs/<Lib>/Model/<Target>/`, a missing `*External.lean` fill as its template with the known fills in, and `lake build` it once Mathlib is fetched; then write the gap report to `docs/gap-report.md`, marked not for commit after a partial or `--local` run. |
| `ci_checks.py` | Before pushing, after any modification or extraction: run every check the project's CI runs, the difftests included; exit 1 if any fails. |

Called by the above (and CI), rarely run by hand:

| Module | Called by |
| --- | --- |
| `fetch.sh` | `repos`: `bootstrap.py`, `setup.sh toolchain`, `extract.py` (skipped by `extract.py --local`). `mathlib`: `setup.sh lean` |
| `gap_report.py` | imported by `extract.py`; `keal gap-report OUT_DIR` re-renders the gap report |

The shell scripts take the project from `KEAL_ROOT` and this keal from `KEAL_PYTHON`
(`project.sh_env`), so they run through `keal`, not by hand.
