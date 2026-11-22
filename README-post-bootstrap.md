# Rust -> Lean verification of {{name}}

A [Keal](https://github.com/QED-it/keal) project: a reproducible pipeline that translates Rust to
Lean 4 for proofs about the source itself. Charon lowers Rust to LLBC (borrows made explicit),
Aeneas turns LLBC into pure Lean functions. Every input is pinned, so re-running it on a new
commit re-derives the model instead of inviting drift. Whatever falls outside Aeneas's supported
subset is not silently lost: it surfaces as a named hole in a committed inventory,
`docs/gap-report.md`.

Applied to the crate `{{crate}}` of [{{name}}]({{url}}): Lean library `{{lib}}`, bootstrapped at
`{{pin}}` with the target `{{target}}` = `{{path}}`. `repos.lock` holds the current pin,
`targets.toml` the targets.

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
ln -s "$PWD/keal" ~/.local/bin/keal   # once per machine: `keal` on PATH (any PATH dir)
keal setup              # both stages, in order
keal setup toolchain    # 1. fetch vendor/, build Charon + Aeneas (Rust + OCaml)
keal setup lean         # 2. Mathlib cache, extraction, lake build
```

`keal` runs the copy of whichever project it is called in, at that project's pins;
`keal --help` lists its commands.

Stage 2 needs stage 1's `vendor/aeneas` (a Lake path dependency) and binaries. It fetches only
the Mathlib oleans the sources import, then compiles the Aeneas Lean library from source: a long
build, paid once, as later `lake build`s reuse `.lake/`.

`git pull keal main` merges Keal's updates into the project. A clone of the project adds the
`keal` remote once:

```sh
git remote add keal https://github.com/QED-it/keal
git remote set-url --push keal no-push               # pull Keal updates, never push there
```

## Layout

```
repos.lock                 the pinned repos: toolchain + source (shallow checkouts in vendor/)
targets.toml               what is extracted: one Charon + Aeneas run per target
patches/pre/<repo>/        Rust rewrites, applied by `keal fetch repos`
patches/post/              Lean rewrites of the generated model, applied by `keal extract`
libs/<Lib>/Model/<Target>/ Aeneas output (gitignored) + hand-written *External.lean fills
tests/difftest/            differential tests: a Lean half and a Rust half per test
extractions/               work dir: llbcs, logs, run.json, staged Lean (gitignored)
docs/gap-report.md         the gap inventory (committed; review it in the diff)
keal, scripts/             the pipeline: `keal COMMAND`; scripts/README.md maps them
```

More targets go in `targets.toml` by hand. Target names are Lean module components - CamelCase,
`[A-Z][A-Za-z0-9]*` - so target `Foo`'s model is module `{{lib}}.Model.Foo.Funs`. `keal extract`
enforces that and derives every path from the target name; the library name is the lakefile's
default target.

Each run resets `vendor/` to its pins + `patches/pre/`; a checkout off its pin is an error, a
patch that stops applying fails the run. `keal extract --local` skips the reset, so its
inventory is not for commit.

## Extraction

```sh
keal extract                   # every target
keal extract --only TARGET     # one target
keal extract --local           # vendor/ as is; inventory not for commit
keal extract --dry-run         # list and validate, no toolchain needed
keal gap-report extractions    # re-render the inventory of a finished run
```

A run writes its work files to `extractions/`, copies each usable model into
`libs/{{lib}}/Model/<Target>/`, leaving hand-written files there untouched, and writes the
inventory to `docs/gap-report.md`. A partial or `--local` run's inventory is marked not for
commit; CI checks the committed one against a full run. The pipeline's only edits to generated
code are the post-patches and one linter option (`sync_dest` in `scripts/extract.py`).

`extractions/` is the record of the last run: `run.json` (every target as resolved, the exact
Charon flags, the exit codes, the patches applied), each tool's log headed by its exact command,
the llbcs and the staged Lean. Keal's README, [What a run
records](https://github.com/QED-it/keal#what-a-run-records), describes each file.

## Guardrails

CI (`.github/workflows/lean.yml`) builds Charon + Aeneas, extracts every target and runs
`lake build`. Its checks live in `scripts/ci_checks.py`, which runs the same way locally as
`keal check`:
`targets.toml`, `libs/` and the gap report against a fresh extraction, the `native_decide` ban,
ruff and the difftests.

## After bootstrap

The bootstrap target, `{{target}}`, is a smoke test: the simplest item that extracts clean.
From there:

1. Add the items to verify to `targets.toml`, their dependency crates opaque
   (`opaque_extra = ["<crate>::_"]`), and iterate with `keal extract --only`.
2. Close the gaps of each target not `clean` in the gap report with a patch, pre (Rust)
   preferred over post (Lean): the `extract-pre` and `extract-post` skills (`.agent/skills/`).
3. Replace the template axioms in the `*External.lean` fills with Lean definitions where
   possible (the `extract-post` skill); the rest stay trusted.
4. Write proofs in `libs/{{lib}}/` beside `Model/`, each listed as a `proves` entry of its
   target.
5. Add difftests in `tests/difftest/`: a fill or the model against the Rust on the same inputs.
6. Run `keal check` before each push.
7. To bump the source: its new commit in `repos.lock`, `rm -rf vendor/{{name}}`, then
   `keal extract`.

#### Bootstrapped by

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/keal-mark-dark.svg">
  <img src=".github/assets/keal-mark.svg" width="40" alt="Keal logo">
</picture>

[Keal](https://github.com/QED-it/keal), formal verification of Rust in Lean 4.
