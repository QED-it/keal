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

**Keal = Keel + Lean.** A keel is the spine of a ship: it runs the full length of the hull, holds
the frames together and keeps the vessel upright. It sits below the waterline, out of sight, and
nothing ships without one. Keal is the spine of a Rust
verification project, built in Lean: it ties the source, the extraction toolchain, the Lean
model and the proofs into one structure that stays true as the code moves.

## What Keal does

Keal helps you structure and extract Rust into Lean. It orchestrates
[Charon](https://github.com/AeneasVerif/charon) and [Aeneas](https://github.com/AeneasVerif/aeneas),
which translate Rust to Lean, and ships a project structure that acts as the backbone of a Rust
verification project in Lean 4.

- **It translates.** Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into
  pure Lean functions. The proofs are about the Rust source itself, not a hand-written model.
- **It pins.** The source, Charon, Aeneas, Lean and Mathlib are pinned by commit, so re-running
  on a new commit re-derives the model instead of inviting drift. What no file pins, the
  platform and cargo's environment above all, is
  [named and recorded](README-post-bootstrap.md#what-is-pinned-what-is-not) with each run.
- **It names the gaps.** Whatever falls outside Aeneas's supported subset is not silently lost:
  it surfaces as a named hole in a committed inventory, `docs/gap-report.md`, and each hole is
  closed on the record, by a patch, a hand-written fill or a trusted axiom.
- **It records every run.** Each extraction leaves an audit trail: every Charon and Aeneas call
  with its exact command line and exit code, their full logs and the intermediate files. Anyone
  can review how the Lean was produced, and re-run any step by hand. A proof is only as good as
  the run that produced its model.
- **It structures the project.** Pins, targets, patches, the generated model, the hand-written
  fills, specs and proofs, differential tests: each has its place, and CI checks them all on
  every pull request and every push to `main`.

## The moving pieces

```
  repos.lock + targets.toml       the pinned source and toolchain; which items to translate
             |
             |  keal extract: Charon, then Aeneas, every call recorded in extractions/
             v
  libs/<Lib>/Model/<Target>/      the generated Lean model, and its named holes
             +
         your Lean                fills for the holes, specs, proofs
             |
             |  lake build
             v
  kernel-checked theorems about the Rust source
```

| Piece | What it is |
| --- | --- |
| `repos.lock` | the pins: the source under verification, Charon, Aeneas |
| `targets.toml` | what to translate: one Charon + Aeneas run per target |
| `patches/pre/`, `patches/post/` | rewrites of the Rust before Charon, of the Lean after Aeneas, each naming the gap it closes |
| `libs/<Lib>/` | the Lean library: the generated model, your fills, specs and proofs |
| `docs/gap-report.md` | the inventory of what did not translate, committed and reviewed in the diff |
| `extractions/` | the record of the last run: `run.json`, each tool's log, the intermediate files |
| `tests/difftest/` | differential tests: Lean and Rust on the same inputs, outputs compared |
| `keal`, `scripts/` | the commands, below |
| `.github/workflows/lean.yml` | CI: extraction, the checks and `lake build` on every pull request and push to `main` |

Every piece is detailed in [README-post-bootstrap.md](README-post-bootstrap.md), which becomes
the README of each bootstrapped project: setup, layout, extraction,
[what a run records](README-post-bootstrap.md#what-a-run-records), and the next steps.

## Usage: Setup for a Rust repo

To formally verify the Rust code in a given repo, a clone of Keal is bootstrapped from it and
becomes the verification project. Bootstrapping runs once, and everything
else is built on it. It needs the [Setup](README-post-bootstrap.md#setup) prerequisites.

```sh
git clone -o keal git@github.com:QED-it/keal.git my-verification && cd my-verification
git remote set-url --push keal no-push               # pull Keal updates, never push there
ln -s "$PWD/keal" ~/.local/bin/keal                  # once: `keal` on PATH (any PATH dir)
keal bootstrap https://github.com/OWNER/REPO         # or OWNER/REPO; --help for the options
git add -A && git commit -m "Bootstrap OWNER/REPO"
git remote add origin <project repo> && git push -u origin main
```

`keal bootstrap` runs once. It pins the repo in `repos.lock`, builds Charon and Aeneas if missing
or stale (`keal setup toolchain`, ~25m once), picks one target that extracts clean (or takes
`--target`), names the Lean library after the crate (or `--lib`), extracts it, then fetches the
Mathlib cache and runs `lake build`. `--help` says how the target is picked.

**Next: [After bootstrap →](README-post-bootstrap.md#after-bootstrap)**

## The `keal` command

`keal` is the one entry point: `keal COMMAND --help` gives each command's options. It works
anywhere inside a Keal project, finds the project root above the working directory and runs
that project's own copy, at its pins, so one `keal` on PATH serves every project.

| Command | When |
| --- | --- |
| `keal bootstrap URL` | Once, on a fresh clone of Keal: connect a Rust repo. |
| `keal setup [toolchain\|lean]` | Once, on a clone of a project: build Charon + Aeneas, then the Lean side. |
| `keal extract` | After changing `targets.toml`, a patch or a pin: translate, sync `libs/`, write the gap report. |
| `keal check [check ...]` | Before each push: the checks CI runs. |
| `keal gap-report OUT_DIR` | Re-render the gap report of a finished run. |
| `keal fetch repos\|mathlib` | The pinned sources, or the Mathlib cache; the commands above run it. |

The commands are the scripts in `scripts/`, which still run directly.

## Developing Keal

`main` is bare Keal, with nothing to extract: its CI runs the static checks, builds the
toolchain, fetches Mathlib and builds the Aeneas library, so the caches are warm for test
branches. Test a change with a clean bootstrap on a fresh `test/<name>` branch, never merged: CI
fails a `test/` or bootstrapped branch into `main`. `vendor/` and `.lake/` are unversioned and
survive branch switches, so the toolchain and Mathlib are built once.

```sh
keal setup toolchain                                # once
git switch -c test/<name> main                      # or off the branch under test
keal bootstrap OWNER/REPO                           # jedisct1/rust-ed25519-compact works
git add -A && git commit -m "Bootstrap OWNER/REPO"
git push -u origin test/<name>                      # full CI, from main's warm caches
```

Fixes to Keal go on their own branch off `main`, never on the test branch. To clean up:

```sh
git switch -f main && git branch -D test/<name>     # -f drops an uncommitted bootstrap
git clean -fdx libs extractions docs patches        # what bootstrap left untracked or ignored
rm -rf vendor/<repo>                                # the source and its cargo build
git push origin --delete test/<name>                # if pushed
```

## The Story Behind the Logo

The logo is a hull with its keel beneath it. Funnily enough, the shape looks like the tee `⊤` logical symbol.
