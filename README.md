# rust-fv-tool: formal verification of Rust in Lean 4

A reproducible pipeline that translates Rust to Lean 4 for proofs about the source itself:
Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into pure Lean functions.
Every input is pinned, so re-running it on a new commit re-derives the model instead of
inviting drift. Whatever falls outside Aeneas's supported subset is not silently lost: it
surfaces as a named hole in a committed inventory, `docs/gap-report.md`.

## Usage: verifying a Rust repo
<!-- tool only: scripts/bootstrap.py drops this section -->

To formally verify the Rust code in a given repo, a clone of the tool is bootstrapped from it
and becomes the verification project. Bootstrapping needs the [Setup](#setup) prerequisites.

```sh
git clone -o tool https://github.com/QED-it/rust-fv-tool my-verification && cd my-verification
git remote set-url --push tool no-push               # pull tool updates, never push there
scripts/bootstrap.py https://github.com/OWNER/REPO   # or OWNER/REPO; --help for the options
git add -A && git commit -m "Bootstrap OWNER/REPO"
git remote add origin <project repo> && git push -u origin main
```

`bootstrap.py` runs once. It pins the repo in `repos.lock`, builds Charon and Aeneas if missing
(`setup.sh toolchain`, ~25m once), picks one target that extracts clean (or takes `--target`),
names the Lean library after the crate (or `--lib`), extracts it, then fetches the Mathlib cache
and runs `lake build`. `--help` says how the target is picked. Next:
[After bootstrap](#after-bootstrap).

## Pipeline

```
                    repos.lock + patches/pre/   the pinned source, with Rust rewrites
                                |
                          targets.toml          named items in; std and dependencies opaque
                                |  charon
                              LLBC
                                |  aeneas
              +-----------------+-----------------+
              v                                   v
    Types.lean, Funs.lean        {Types,Funs}External_Template.lean
     the extracted model           the named holes: what the model
              |                         calls but cannot see
              |                                   |
              |                       {Types,Funs}External.lean
              |                      hand-written: axiomatized,
              |                         or a Lean definition
              |                                   |
              +-----------------+-----------------+
                                v
             proofs about the model, kernel-checked
```

- **The boundary is chosen up front.** Extraction starts from named items (Charon's
  `--start-from`) with dependency crates opaque, so the cut lands at a clean type seam and each
  target's LLBC stays small enough for Aeneas.
- **The holes come named.** Aeneas's `-split-files` emits `*External_Template.lean`, listing
  exactly what to supply. Fills go in the committed `*External.lean` beside them.
- **Gaps are closed on the record.** A pre-patch rewrites the Rust before Charon, a post-patch
  the Lean after Aeneas; each names its gap on a `Gap:` line, listed in the inventory.

## Setup

Works on macOS and Linux. Prerequisites, installed once:

- `rustup` - provides Charon's pinned Rust nightly automatically.
- `elan` - Lean toolchain manager (installs Lean v4.35.0, pinned by `lean-toolchain`).
- `opam` (2.5+) - OCaml package manager for Aeneas; setup creates an `aeneas-<pin>` switch
  (OCaml 5.3.0) whose only repository is a pinned opam-repository commit, so the resolved
  package set cannot drift. Projects on the same pin share it.
- GNU `make` >= 4 - the default `make` on Linux; on macOS `brew install make` provides `gmake`.
- `python` >= 3.11

System libraries (e.g. `gmp` for zarith) are installed by opam through the platform's package
manager. A clone of the project builds from the pinned commits:

```sh
./scripts/setup.sh              # both stages, in order
./scripts/setup.sh toolchain    # 1. fetch vendor/, build Charon + Aeneas (Rust + OCaml)
./scripts/setup.sh lean         # 2. Mathlib cache, extraction, lake build
```

Stage 2 needs stage 1's `vendor/aeneas` (a Lake path dependency) and binaries, and a target. It
fetches only the Mathlib oleans the sources import, then compiles the Aeneas Lean library from
source: a long build, paid once, as later `lake build`s reuse `.lake/`.

Before pushing, run the checks CI runs: `scripts/ci_checks.py`.

`git pull tool main` merges later changes from the tool,
[QED-it/rust-fv-tool](https://github.com/QED-it/rust-fv-tool). A clone of the project adds the
`tool` remote once:

```sh
git remote add tool https://github.com/QED-it/rust-fv-tool
git remote set-url --push tool no-push               # pull tool updates, never push there
```

## Layout

```
repos.lock                 the pinned repos: toolchain + source (shallow checkouts in vendor/)
targets.toml               what is extracted: one Charon + Aeneas run per target
patches/pre/<repo>/        Rust rewrites, applied by scripts/fetch.sh repos
patches/post/              Lean rewrites of the generated model, applied by extract.py
libs/<Lib>/Model/<Target>/ Aeneas output (gitignored) + hand-written *External.lean fills
tests/difftest/            differential tests: a Lean half and a Rust half per test
extractions/               work dir: llbcs, logs, run.json, staged Lean (gitignored)
docs/gap-report.md         the gap inventory (committed; review it in the diff)
scripts/                   the pipeline; scripts/README.md says which to run when
```

More targets go in `targets.toml` by hand. Target names are Lean module components - CamelCase,
`[A-Z][A-Za-z0-9]*` - so target `Foo`'s model is module `<Lib>.Model.Foo.Funs`. `extract.py`
enforces that and derives every path from the target name; the library name is the lakefile's
default target.

Each run resets `vendor/` to its pins + `patches/pre/`; a checkout off its pin is an error, a
patch that stops applying fails the run. `extract.py --local` skips the reset, so its
inventory is not for commit.

## Extraction

```sh
python scripts/extract.py                   # every target
python scripts/extract.py --only TARGET     # one target
python scripts/extract.py --local           # vendor/ as is; inventory not for commit
python scripts/extract.py --dry-run         # list and validate, no toolchain needed
python scripts/gap_report.py extractions    # re-render the inventory of a finished run
```

A run writes its work files to `extractions/`, copies each usable model into
`libs/<Lib>/Model/<Target>/`, leaving hand-written files there untouched, and writes the
inventory to `docs/gap-report.md`. A partial or `--local` run's inventory is marked not for
commit; CI checks the committed one against a full run. The pipeline's only edits to generated
code are the post-patches and one linter option (`sync_dest` in `scripts/extract.py`).

## Guardrails

CI (`.github/workflows/lean.yml`) builds Charon + Aeneas, extracts every target and runs
`lake build`. Its checks live in `scripts/ci_checks.py`, which runs the same way locally:
`targets.toml`, `libs/` and the gap report against a fresh extraction, the `native_decide` ban,
ruff and the difftests.

## After bootstrap

The bootstrap target is a smoke test: the simplest item that extracts clean. From there:

1. Add the items to verify to `targets.toml`, their dependency crates opaque
   (`opaque_extra = ["<crate>::_"]`), and iterate with `extract.py --only`.
2. Close each target the gap report does not call `clean` with a patch, pre (Rust) preferred
   over post (Lean): the `extract-gap` skill (`.agent/skills/`).
3. Replace the template axioms in the `*External.lean` fills with Lean definitions where
   possible (`extract-post`); the rest stay trusted.
4. Write proofs in `libs/<Lib>/` beside `Model/`, each listed as a `proves` entry of its target.
5. Add difftests in `tests/difftest/`: a fill or the model against the Rust on the same inputs.
6. Run `scripts/ci_checks.py` before each push.
7. To bump the source: its new commit in `repos.lock`, `rm -rf vendor/<repo>`, then
   `extract.py`.

## Developing the tool
<!-- tool only: scripts/bootstrap.py drops this section -->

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
