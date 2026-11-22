# scripts

Run in this order:

| Script | Purpose |
| --- | --- |
| `bootstrap.py` | Once, on a fresh clone of the tool: pin a Rust repo, build the toolchain if missing or stale, pick and extract one target, fetch the Mathlib cache, `lake build`. |
| `setup.sh` | Once, on a clone of the project (`bootstrap.py` covers both stages); both stages unless one is named. `toolchain`: clone the `repos.lock` pins into `vendor/` (+ `patches/pre/`), build Charon (Rust) and Aeneas (OCaml) if missing or stale, then delete their build trees (`KEEP_BUILD=1` keeps them). `lean`: Mathlib cache, extract every target, `lake build` (the Aeneas Lean library, then `libs/`: every proof kernel-checked). |
| `extract.py` | After changing `targets.toml`, a patch or a `repos.lock` pin: for each target, translate its Rust to Lean (Charon, then Aeneas), apply `patches/post/`, copy a usable model into `libs/<Lib>/Model/<Target>/`; then write the gap report to `docs/gap-report.md`, marked not for commit after a partial or `--local` run. |
| `ci_checks.py` | Before pushing, after any modification or extraction: run every repo-wide check CI runs, the difftests included; exit 1 if any fails. |

Called by the above (and CI), rarely run by hand:

| Script | Called by |
| --- | --- |
| `fetch.sh` | `repos`: `bootstrap.py`, `setup.sh toolchain`, `extract.py` (skipped by `extract.py --local`). `mathlib`: `bootstrap.py`, `setup.sh lean` |
| `gap_report.py` | imported by `extract.py`; `gap_report.py OUT_DIR` re-renders the gap report |
