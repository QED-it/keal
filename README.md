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

Keal is a reproducible pipeline that translates Rust to Lean 4 for proofs about the source
itself: Charon lowers Rust to LLBC (borrows made explicit), Aeneas turns LLBC into pure Lean
functions. Every input is pinned, so re-running Keal on a new commit re-derives the model instead
of inviting drift. Whatever falls outside Aeneas's supported
subset is not silently lost: it surfaces as a named hole in a committed inventory,
`docs/gap-report.md`.

Keal is more than an extraction wrapper. It also sets out how a verification project is
organised: the repo layout, scope files, and where specs and proofs live. The pipeline, setup and
layout of a verification project are in [README-post-bootstrap.md](README-post-bootstrap.md):
bootstrap fills its `{{...}}` placeholders and makes it the project's README.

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
Mathlib cache and runs `lake build`. `--help` says how the target is picked. Next:
[After bootstrap](README-post-bootstrap.md#after-bootstrap).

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

## What a run records

A proof about the model is only as good as the run that produced the model: a wrong flag, a
skipped target or an ignored exit code, and every theorem downstream is about the wrong thing.
So `keal extract` hides nothing. It keeps a complete record of each run in `extractions/`
(gitignored; or the `OUT_DIR` it is given): what ran, on what, with which flags, and how it
ended. Each step can be re-run by hand from the record.

```
extractions/
  run.json                  the run as data: every target, its flags, its exit codes
  charon-<Target>.log       Charon's exact command line, then its output
  aeneas-<Target>.log       Aeneas's exact command line, then its output
  <Target>.llbc             Charon's output, Aeneas's input
  <Lib>/Model/<Target>/     Aeneas's Lean, post-patched, before the copy into libs/
```

### `run.json`

Written once, after the last target, so a `run.json` always describes a finished run: a run
that dies midway leaves none. Each target appears as resolved, not as written: `[defaults]`
merged in, `*_extra` appended. From the example project, trimmed:

```json
{
 "features": [],
 "targets": [
  {
   "repo": "zk-elgamal-proof",
   "crate": "zk-sdk",
   "opaque": ["curve25519_dalek::_", "...", "core::_", "alloc::_", "std::_"],
   "exclude": ["{serde_core::ser::Serialize<_>}", "{serde_core::de::Deserialize<_>}"],
   "include": ["core::option::Option", "..."],
   "name": "PedersenSlice",
   "start_from": ["crate::encryption::pedersen::PedersenCommitment", "..."],
   "proves": [],
   "dest": "libs/Example/Model/PedersenSlice",
   "args": ["--start-from", "crate::encryption::pedersen::PedersenCommitment", "...",
            "--opaque", "curve25519_dalek::_", "..."],
   "cargo": [],
   "run": {"charon_rc": 0, "aeneas_rc": 0},
   "post": []
  }
 ],
 "pre": [],
 "not_for_commit": ""
}
```

| Key | What it records |
| --- | --- |
| `features` | the cargo features every target is built with |
| `repo`, `crate` | where Charon ran: `vendor/<repo>/<crate>`, at the `repos.lock` pin |
| `start_from`, `opaque`, `exclude`, `include` | the item lists, after merging |
| `args` | the same lists as the exact Charon flags passed |
| `cargo` | the flags passed through to cargo (`--features ...`) |
| `dest` | where the model is synced in `libs/`, derived from the name |
| `proves` | the theorems the target claims, for the gap report |
| `run` | the exit codes, `charon_rc` and `aeneas_rc`: `0` ok; `1` errors; negative, killed by that signal (`-11` is SIGSEGV, usually a stack overflow); `127`, the tool could not start; `null`, not run (Aeneas runs only if Charon wrote an llbc) |
| `post` | the post-patches applied to the target's Lean, each with its `Gap:` line |
| `pre` | the pre-patches applied to `vendor/` before Charon, each with its `Gap:` line; empty after `--local` |
| `not_for_commit` | empty for a full run on the pinned source; otherwise why its report must not be committed (`--local run`, `partial run (...)`) |

### The logs

Each log starts with the exact command, working directory included (absolute paths in the
log), then the tool's stdout and stderr as it printed them. Pasted into a shell, the first line
re-runs that step:

```
$ cd vendor/<repo>/<crate> && vendor/charon/bin/charon cargo --preset=aeneas --sysroot=default \
    <args> --dest-file extractions/<Target>.llbc -- --locked <cargo>
$ vendor/aeneas/bin/aeneas -backend lean -split-files -use-lean-modules false -no-progress-bar \
    -print-error-emitters -print-error-diagnostics extractions/<Target>.llbc \
    -dest extractions -subdir <Lib>/Model/<Target>
```

The fixed flags, and why:

| Flag | Why |
| --- | --- |
| `--preset=aeneas` | Charon's output in the form Aeneas reads |
| `--sysroot=default` | std is not re-translated: it is opaque for every target |
| `-- --locked` | cargo resolves exactly the committed `Cargo.lock`: no silent dependency drift |
| `-split-files` | also writes `*External_Template.lean`: the holes, the trusted surface |
| `-use-lean-modules false`, `-subdir` | plain Lean files, importing each other by their path under `libs/` |
| `-print-error-emitters`, `-print-error-diagnostics` | each error names the part of Aeneas that raised it |

`keal extract --aeneas-args '...'` adds Aeneas flags for debugging; they show on the first line
too. The environment is set by `scripts/extract.py`, the same for every tool and every run:
`CARGO_INCREMENTAL=0`, `OCAMLRUNPARAM=b=1` (OCaml backtraces), `~/.cargo/bin` and `~/.elan/bin`
first on `PATH`, stdin from `/dev/null`, and a 64 MB stack (`ulimit -s 65520`), which Charon
needs.

### What is cleared, what is kept

Before a target runs, its llbc and staged Lean are deleted, so an earlier run's output cannot
pass for this one's; its logs are overwritten. Files of a target no longer in `targets.toml`
(renamed or removed) stay: `run.json` lists exactly what this run ran, so anything it does not
list is from an earlier run.

### From the record to the report

`docs/gap-report.md` is computed from `run.json`, the files on disk and the llbc's own error
flag, never by parsing the logs. Its "Where to look" section names the logs of every target
that is not clean, and `keal gap-report extractions` re-renders it from the record alone. The
report is committed, so a reviewer sees what changed in the diff; CI re-runs a full extraction
and fails if the committed report or `libs/` differ from it, and on a failure uploads
`extractions/` (llbcs aside) as the `extraction-diagnostics` artifact, kept 4 days.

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
