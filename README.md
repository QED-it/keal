<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/keal-mark-dark.svg">
    <img src=".github/assets/keal-mark.svg" width="112" alt="Keal logo">
  </picture>
</p>

<h1 align="center">Keal</h1>
<p align="center"><code>/kiːl/</code>, like "keel"</p>

<p align="center"><strong>Formal verification of Rust in Lean 4</strong></p>

<p align="center"><em>Don't ship without a Keal.</em></p>

---

> Keal is currently experimental: commands, file layouts and the pinned toolchain may
> change between versions.

**Keal = Keel + Lean.** A keel is the spine of a ship: it runs the full length of the hull, holds
the frames together and keeps the vessel upright. It sits below the waterline, out of sight, and
nothing ships without one. Keal is the spine of a Rust verification project, built in Lean: it
ties the source, the extraction toolchain, the Lean model and the proofs into one structure that
stays true as the code moves.

## What Keal does

Keal helps you structure and extract Rust into Lean. It orchestrates
[Charon](https://github.com/AeneasVerif/charon) and [Aeneas](https://github.com/AeneasVerif/aeneas),
which extract Rust to Lean, and ships a project structure that acts as the backbone of a Rust
verification project in Lean 4. Large crates usually use some Rust that the extraction tools do
not cover, so Keal also ships a methodology for patching what does not extract, and agent skills
that help apply it. [Inside Keal](https://qed-it.com/services/formal-verification/keal/) gives an
overview with diagrams.

- **It extracts.** Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into
  pure Lean functions. The proofs are about a machine-derived Lean 4 model of the Rust source,
  not a hand-written model.
- **It pins.** The source, Charon, Aeneas, Lean and Mathlib are pinned by commit, so re-running
  on a new commit re-derives the model instead of inviting drift. What no file pins, the
  platform and cargo's environment above all, is
  [named and recorded](src/keal/template/README.md#what-is-pinned-what-is-not) with each run.
- **It names the gaps.** Whatever falls outside Aeneas's supported subset is not silently lost:
  it surfaces as a named hole in a committed inventory, `docs/gap-report.md`, and each hole is
  closed on the record, by a patch, a hand-written fill or a trusted axiom.
- **It applies patches to what does not extract.** Keal does not write patches: it applies the
  ones committed to the project. An extraction gap is closed by a minimal patch: a rewrite of
  the Rust before Charon (preferred), or of the Lean after Aeneas (fallback). By the methodology,
  each patch names the gap it closes on its `Gap:` line, which the gap report lists, and records
  what was tried; a Rust rewrite ships tests over every branch and a mutation check. Every run
  resets the source to its pin and re-applies every patch: one that stops applying fails the run
  instead of drifting.
- **It ships agent skills.** `extract-pre` and `extract-post`, in `.agent/skills/`, guide a
  coding agent through closing one extraction gap at a time with a patch, under the same rules:
  the same operations on all inputs, no dropped guard, no new axiom, no hand-written model
  without your approval. They are optional and invoked explicitly. An agent's patch is reviewed
  like anyone's, so the skills speed up extraction without lowering the bar.
- **It records every run.** Each extraction leaves an audit trail: every Charon and Aeneas call
  with its exact command line and exit code, their full logs and the intermediate files. Anyone
  can review how the Lean was produced, and re-run any step by hand. A proof is only as good as
  the run that produced its model.
- **It structures the project.** Pins, targets, patches, the generated model, the hand-written
  fills, specs and proofs, differential tests: each has its place, and CI checks them all on
  every pull request and every push to `main`.

## The moving pieces

```
  repos.lock, targets.toml        the pins (source, Charon, Aeneas); what to extract
              |
              |  keal extract: reset the source to its pin, apply patches/pre/,
  +---------->|  Charon, Aeneas, apply patches/post/; every call recorded in extractions/
  |           |
  |           v
  |  libs/<Lib>/Model/<Target>/   the generated Lean model
  |  docs/gap-report.md           what did not extract, each gap by name
  |           |
  |           |  close one gap: by hand, or with the agent skills in .agent/skills/
  |           |
  |           v
  |  patches/pre/, patches/post/  a Rust rewrite (preferred) or a Lean replay (fallback),
  |           |                   naming its gap, with its evidence
  |           |
  +-----------+  review: pull request, keal check, CI
              |
              |  the gaps left are filled in Lean
              v
         your Lean                fills, specs, proofs
              |
              |  lake build
              v
  kernel-checked theorems about the Rust source
```

| Piece | What it is |
| --- | --- |
| `repos.lock` | the pins: the source under verification, Charon, Aeneas |
| `targets.toml` | what to extract: one Charon + Aeneas run per target |
| `patches/pre/`, `patches/post/` | rewrites of the Rust before Charon, of the Lean after Aeneas, each naming the gap it closes |
| `.agent/skills/` | the `extract-pre` and `extract-post` agent skills: close one gap with a patch, under the rules above |
| `libs/<Lib>/` | the Lean library: the generated model, your fills, specs and proofs |
| `docs/gap-report.md` | the inventory of what did not extract, committed and reviewed in the diff |
| `extractions/` | the record of the last run: `run.json`, each tool's log, the intermediate files |
| `tests/difftest/` | differential tests: Lean and Rust on the same inputs, outputs compared |
| `.github/workflows/keal.yml` | CI: extraction, the checks and `lake build` on every pull request and push to `main` |

These are a project's files. `keal bootstrap` writes them from the template in
[src/keal/template/](src/keal/template/), and the installed `keal` command works on them: a
project holds no copy of Keal. Every piece is detailed in the template's
[README](src/keal/template/README.md), which becomes the README of each new project: setup,
layout, extraction, [what a run records](src/keal/template/README.md#what-a-run-records), and
the next steps.

## Install

Keal is a Python package with one command, `keal`. It needs Python 3.11+ and nothing beyond
the standard library:

```sh
pipx install git+https://github.com/QED-it/keal.git@v0.1.0   # or: uv tool install ...
keal --version
```

A project pins the Keal version it is built with (`keal_version` in its `targets.toml`), and
`keal` refuses to work on a project that pins another: install the one it names. A Keal version
is also written for one toolchain, the Charon, Aeneas and Lean pins of its template, and
`keal` refuses a project pinned to another one, printing the pins to set.

The rest of the prerequisites (`rustup`, `elan`, `opam`, GNU `make`) are what a project builds
with: [Setup](src/keal/template/README.md#setup).

## Usage: setup for a Rust repo

To formally verify the Rust code in a given repo, `keal bootstrap` starts a verification
project for it, in an empty directory outside any git repo: a project is a repo of its own,
which pins the source by URL and commit. Bootstrapping runs once, and everything else is built
on it.

```sh
mkdir my-verification && cd my-verification
keal bootstrap https://github.com/OWNER/REPO        # or OWNER/REPO; --help for the options
keal setup lean                                     # the Mathlib cache, then lake build
git remote add origin <project repo> && git push -u origin main
```

`keal bootstrap` writes the project's files and makes the directory a git repo. It pins the
source repo in `repos.lock`, builds Charon and Aeneas if missing or stale (`keal setup
toolchain`), picks one target that extracts clean (or takes `--target`), names it after its
item (or `--name`) and the Lean library after the crate (or `--lib`), extracts it, then
commits the project. `keal setup lean` builds the Lean side: the Mathlib cache, then `lake
build`. `--help` says how the target is picked.

**Next: [After bootstrap →](src/keal/template/README.md#after-bootstrap)**, or the
[tutorial](examples/ml-kem-compress/README.md): a small, complete project read step by step,
from the first extraction to proofs against the standard.

## The `keal` command

`keal` is the one entry point: `keal COMMAND --help` gives each command's options. It works
anywhere inside a Keal project: it finds the project root above the working directory, the
directory with `targets.toml` and `repos.lock`, and works on that project, at its pins, so one
installed `keal` serves every project.

| Command | When |
| --- | --- |
| `keal bootstrap URL` | Once, in an empty directory outside any repo: start and commit a project for a Rust repo. |
| `keal setup [toolchain\|lean]` | Once, on a clone of a project: build Charon + Aeneas, then the Lean side. |
| `keal extract` | After changing `targets.toml`, a patch or a pin: extract, sync `libs/`, write the gap report. |
| `keal check [check ...]` | Before each push: the checks CI runs. |
| `keal gap-report OUT_DIR` | Re-render the gap report of a finished run. |
| `keal fetch repos\|mathlib` | The pinned sources, or the Mathlib cache; the commands above run it. |

## Developing Keal

The package is `src/keal/` ([its README](src/keal/README.md) maps commands to modules), the
project template `src/keal/template/`. Install the checkout itself, so `keal` runs it:

```sh
git clone https://github.com/QED-it/keal.git && cd keal
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
python -m unittest discover tests
uvx --from 'ruff==0.16.7' ruff check src tests      # the lint CI runs
```

The tests stub Charon and Aeneas: a pipeline change is also tested end to end, in a scratch
project in `scratch/`. Git ignores it, so bootstrap starts there. Symlinks share one
toolchain and Mathlib in `scratch/.toolchain/`: the first project builds them (1.6 GB), the next
ones take about 30 MB each. Run one setup at a time.

```sh
mkdir -p scratch/.toolchain/{charon,aeneas,lake-packages}                  # once
link() { mkdir -p vendor .lake && ln -s ../../.toolchain/{charon,aeneas} vendor/ &&
         ln -s ../../.toolchain/lake-packages .lake/packages; }
mkdir scratch/NAME && cd scratch/NAME && link
keal bootstrap OWNER/REPO                           # e.g. jedisct1/rust-ed25519-compact
keal setup lean
# a teammate's clone: only what bootstrap committed
git clone -q . ../NAME-clone && cd ../NAME-clone && link && keal setup && keal check
```

`rm -rf scratch/NAME` deletes a test; after a toolchain or Mathlib pin bump, `rm -rf
scratch/.toolchain` and re-run the first line. Without `link`, a project builds its own
toolchain and Mathlib, as a user's does: the run to make before a release.

[examples/ml-kem-compress/](examples/ml-kem-compress/) is a real project, the tutorial's. CI
runs it end to end with the real toolchain, so it is also the place to try a change on: `keal
setup` there once, then `keal extract` and `keal check`.

A release is a version and its tag: set `__version__` in `src/keal/__init__.py` and
`keal_version` in the example's `targets.toml` (a test holds the two together), commit, then
`git tag v<version>` and push the tag. Projects install by that tag, and their CI does too.

## The story behind the logo

The logo is a hull with its keel beneath it. Funnily enough, the shape looks like the tee `⊤`
logical symbol.
