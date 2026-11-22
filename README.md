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
nothing ships without one. Keal is the spine of a Rust verification project, built in Lean: it
ties the source, the extraction toolchain, the Lean model and the proofs into one structure that
stays true as the code moves.

Keal is a reproducible pipeline that translates Rust to Lean 4 for proofs about the source
itself: Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into pure Lean
functions. Every input is pinned, so re-running Keal on a new commit re-derives the model instead
of inviting drift. Whatever falls outside Aeneas's supported subset is not silently lost: it
surfaces as a named hole in a committed inventory, `docs/gap-report.md`.

Keal is more than an extraction wrapper. It also sets out how a verification project is
organised: the repo layout, scope files, and where specs and proofs live. The pipeline, setup and
layout of a verification project are in [README-post-bootstrap.md](README-post-bootstrap.md):
bootstrap fills its `{{...}}` placeholders and makes it the project's README.

## Usage: setup for a Rust repo

To formally verify the Rust code in a given repo, a clone of Keal is bootstrapped from it and
becomes the verification project. Bootstrapping runs once, and everything else is built on it.
It needs the [Setup](README-post-bootstrap.md#setup) prerequisites.

```sh
git clone -o keal git@github.com:QED-it/keal.git my-verification && cd my-verification
git remote set-url --push keal no-push               # pull Keal updates, never push there
mkdir -p ~/.local/bin && ln -sf "$PWD/keal" ~/.local/bin/keal  # once: `keal` on PATH
keal bootstrap https://github.com/OWNER/REPO         # or OWNER/REPO; --help for the options
git add -A && git commit -m "Bootstrap OWNER/REPO"
git remote add origin <project repo> && git push -u origin main
```

`keal bootstrap` runs once. It pins the repo in `repos.lock`, builds Charon and Aeneas if missing
or stale (`keal setup toolchain`, ~25m once), picks one target that extracts clean (or takes
`--target`), names the Lean library after the crate (or `--lib`), extracts it, then fetches the
Mathlib cache and runs `lake build`. `--help` says how the target is picked. Next:
[After bootstrap](README-post-bootstrap.md#after-bootstrap).

## The `keal` command

`keal` is the one entry point: `keal COMMAND --help` gives each command's options. It works
anywhere inside a Keal project, finds the project root above the working directory and runs
that project's own copy, at its pins, so one `keal` on PATH serves every project. That link
points into the clone it was made from: moving or deleting the clone breaks `keal` everywhere
until it is re-linked. Any directory on PATH works: `~/.local/bin` is not on macOS's default PATH.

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

## The story behind the logo

The logo is a hull with its keel beneath it. Funnily enough, the shape looks like the tee `⊤`
logical symbol.
