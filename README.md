# rust-fv-tool: formal verification of Rust in Lean 4

A reproducible pipeline that translates Rust to Lean 4 for proofs about the source itself:
Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into pure Lean functions.
Every input is pinned, so re-running it on a new commit re-derives the model instead of
inviting drift. Whatever falls outside Aeneas's supported subset is not silently lost: it
surfaces as a named hole in a committed inventory, `docs/gap-report.md`.

The pipeline, setup and layout of a verification project are in
[README-post-bootstrap.md](README-post-bootstrap.md): bootstrap fills its `{{...}}` placeholders
and makes it the project's README.

## Usage: verifying a Rust repo

To formally verify the Rust code in a given repo, a clone of the tool is bootstrapped from it
and becomes the verification project. Bootstrapping needs the
[Setup](README-post-bootstrap.md#setup) prerequisites.

```sh
git clone -o tool https://github.com/QED-it/rust-fv-tool my-verification && cd my-verification
git remote set-url --push tool no-push               # pull tool updates, never push there
scripts/bootstrap.py https://github.com/OWNER/REPO   # or OWNER/REPO; --help for the options
git add -A && git commit -m "Bootstrap OWNER/REPO"
git remote add origin <project repo> && git push -u origin main
```

`bootstrap.py` runs once. It pins the repo in `repos.lock`, builds Charon and Aeneas if missing
or stale (`setup.sh toolchain`, ~25m once), picks one target that extracts clean (or takes
`--target`), names the Lean library after the crate (or `--lib`), extracts it, then fetches the
Mathlib cache and runs `lake build`. `--help` says how the target is picked. Next:
[After bootstrap](README-post-bootstrap.md#after-bootstrap).

## Developing the tool

`main` is the bare tool, with nothing to extract: its CI runs the static checks, builds the
toolchain, fetches Mathlib and builds the Aeneas library, so the caches are warm for test
branches. Test a change with a clean bootstrap on a fresh `test/<name>` branch, never merged: CI
fails a `test/` or bootstrapped branch into `main`. `vendor/` and `.lake/` are unversioned and
survive branch switches, so the toolchain and Mathlib are built once.

```sh
scripts/setup.sh toolchain                          # once
git switch -c test/<name> main                      # or off the branch under test
scripts/bootstrap.py OWNER/REPO                     # jedisct1/rust-ed25519-compact works
git add -A && git commit -m "Bootstrap OWNER/REPO"
git push -u origin test/<name>                      # full CI, from main's warm caches
```

Tool fixes go on their own branch off `main`, never on the test branch. To clean up:

```sh
git switch -f main && git branch -D test/<name>     # -f drops an uncommitted bootstrap
git clean -fdx libs extractions docs patches        # what bootstrap left untracked or ignored
rm -rf vendor/<repo>                                # the source and its cargo build
git push origin --delete test/<name>                # if pushed
```
