# Rust -> Lean verification

Formal verification (Lean 4) of Rust code translated by Charon + Aeneas. The project's README
covers the pipeline, `scripts/bootstrap.py` connects the source repo.

## Working style

Be compact. No redundant or trivial info.

Plain ASCII punctuation in all prose and docs: `-` not an em dash, `->` not an arrow.

Never add a `Co-Authored-By` trailer or any Claude/AI attribution to commits or PRs.

## Testing
<!-- tool only: scripts/bootstrap.py drops this section -->

`main` is the bare tool: never bootstrap it. Test with a clean bootstrap on a fresh,
never-merged `test/<name>` branch, then clean up: README "Developing the tool".

## Scripts

`scripts/README.md` says which to run when. `scripts/*.py` have no dependencies beyond the
stdlib. Lint config is `ruff.toml`; CI runs the same check. After heavy edits, lint with ruff
(via `uvx`, so nothing is installed):

```sh
scripts/ci_checks.py lint
```

## Extraction

`vendor/` is unversioned and outlives branch switches. `fetch.sh repos` (run by `extract.py`)
resets each repo to its pin and re-applies `patches/pre/`, but untracked files survive. After
switching branches, check `git -C vendor/<repo> status --short`: patches are staged; any `??` or
unstaged edit is a leftover.

`docs/gap-report.md` is the inventory of what did not translate, written by `extract.py`;
commit only a full run's. Closing a gap: the `extract-pre` skill, `extract-post` as fallback.
