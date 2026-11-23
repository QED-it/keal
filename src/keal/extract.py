"""
keal extract: Run the source under verification through Charon + Aeneas, sync the
model into libs/, and regenerate the translation-gap inventory.

    keal extract [OUT_DIR] [options]

PIPELINE
--------
  repos.lock                        vendor/ must be at its pins (fetch.sh repos:
          |                         patches/pre/ re-applied, nothing re-fetched)
          v
  targets.toml                      the source of truth for WHAT is translated
          |
          v
  Charon (rustc driver)  ->  OUT/<target>.llbc       low-level borrow calculus
          |
          v
  Aeneas -backend lean   ->  OUT/<Lib>/Model/<target>/
          |                                          pure functional model; its
          |                                          *External_Template.lean are the
          |                                          trusted surface
          v
  patches/post/*.patch                               applied with `git apply` per
          |                                          `Targets:`, sorted; one that fails
          |                                          aborts the run
          v
  libs/<Lib>/Model/<target>/                         a usable model, copied in
          |
          v
  gap_report.py          ->  docs/gap-report.md      the committed inventory
"""

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from keal import __version__, gap_report, project

# The project and its translator binaries, set by bind().
ROOT = CHARON = AENEAS = None

# What is translated: one Charon + Aeneas run per [[target]].
TARGETS_FILE = "targets.toml"

# A target's generated Lean: LIB_DIR/MODEL_DIR/<Target>/ in the repo, OUT/MODEL_DIR/<Target>/
# in a run. MODEL_DIR is also the module path: <Lib>.Model.<Target>.<Stem>.
LIB_DIR = "libs"
MODEL_DIR = None  # gap_report's, set by bind()

# Target names become Lean module components.
MODULE_NAME = re.compile(r"[A-Z][A-Za-z0-9]*")

# Charon's pattern flags, each with an `_extra` list appended to it.
CHARON_FLAGS = ("opaque", "exclude", "include")
# What a [[target]] or [defaults] may set; any other key, e.g. a typo, is an error.
TARGET_KEYS = {"name", "repo", "crate", "start_from", "proves",
               *CHARON_FLAGS, *(f + "_extra" for f in CHARON_FLAGS)}

# Pre-extraction patches: PRE_PATCH_DIR/<repo>/*.patch, applied to the checkout by
# fetch.sh repos. Post-extraction: POST_PATCH_DIR/*.patch, applied to the generated Lean of
# its `Targets:` before it is scanned and synced. Each names what it fixes on a `Gap:` line -
# for a post-patch, the function as Aeneas prints it.
PRE_PATCH_DIR = "patches/pre"
POST_PATCH_DIR = gap_report.POST_PATCH_DIR


def bind():
    """Tie the module, and gap_report, to the project around the working directory."""
    global ROOT, CHARON, AENEAS, MODEL_DIR
    gap_report.bind()
    ROOT, MODEL_DIR = gap_report.ROOT, gap_report.MODEL_DIR
    CHARON, AENEAS = ROOT / "vendor/charon/bin/charon", ROOT / "vendor/aeneas/bin/aeneas"


# --- environment ----------------------------------------------------------

# What cargo and rustc also read from the environment: no file pins it, so run.json records it.
RUST_ENV = re.compile(r"RUSTFLAGS|CARGO_ENCODED_RUSTFLAGS|CARGO_BUILD_(RUSTFLAGS|TARGET)"
                      r"|CARGO_TARGET_\w+_RUSTFLAGS|RUSTC|RUSTC_(WORKSPACE_)?WRAPPER")


def build_env() -> dict:
    """The tools' environment, and the packaged shell scripts'. No opam: the built Aeneas links
    its libraries by absolute path."""
    env = os.environ | project.sh_env(ROOT)
    # A fresh `-C metadata` per target: incremental data is never reused, only piled up.
    env["CARGO_INCREMENTAL"] = "0"
    # Shims first, as in setup.sh: Charon shells out to a bare `cargo`, and a
    # Homebrew one is stable and ignores the RUSTUP_TOOLCHAIN Charon set. elan's for `lake`.
    shims = [str(Path.home() / d) for d in (".cargo/bin", ".elan/bin")]
    env["PATH"] = os.pathsep.join([*shims, env.get("PATH", "")])
    # OCaml exception backtraces; the last setting wins.
    env["OCAMLRUNPARAM"] = ",".join(filter(None, [env.get("OCAMLRUNPARAM"), "b=1"]))
    return env


# --- targets.toml ---------------------------------------------------------


def lock_names() -> set:
    """Repo names pinned in repos.lock (`name url sha` lines, `#` comments)."""
    lines = (ROOT / "repos.lock").read_text().splitlines()
    return {ln.split()[0] for ln in lines if ln.strip() and not ln.startswith("#")}


def check_keys(where: str, table: dict, allowed: set):
    """Nothing reads an unknown key: a typo would be ignored quietly."""
    if unknown := set(table) - allowed:
        sys.exit(f"{where}: unknown key(s) {', '.join(sorted(unknown))}")


def parse_targets() -> dict:
    """targets.toml -> the run.json skeleton: its validated targets."""
    data = tomllib.loads((ROOT / TARGETS_FILE).read_text())
    check_keys(TARGETS_FILE, data, {project.VERSION_KEY, "features", "defaults", "target"})
    # One feature set for every target: names cargo joins with commas, so none in a name.
    features = data.get("features", [])
    if not isinstance(features, list) or not all(
            isinstance(f, str) and re.fullmatch(r"[^\s,]+", f) for f in features):
        sys.exit(f'{TARGETS_FILE}: features is a list of cargo feature names, e.g. ["std"]')
    cargo = ["--features", ",".join(features)] if features else []
    defaults = data.get("defaults", {})
    check_keys(f"{TARGETS_FILE} [defaults]", defaults, TARGET_KEYS)
    targets, seen = [], set()
    pinned = lock_names()

    for i, t in enumerate(data.get("target", []), 1):
        # A key the target does not set comes from [defaults].
        t = defaults | t
        where = f"{TARGETS_FILE} [{t.get('name', f'target {i}')}]"
        check_keys(where, t, TARGET_KEYS)
        for k in ("name", "repo", "crate"):
            if k not in t:
                sys.exit(f"{where}: missing key {k!r}")
        name = t["name"]
        if not MODULE_NAME.fullmatch(name):
            sys.exit(f"{where}: name must match [A-Z][A-Za-z0-9]*, as a Lean module component "
                     f"under {LIB_DIR}/{MODEL_DIR}/")
        if name in seen:
            sys.exit(f"{TARGETS_FILE}: duplicate target name {name!r}")
        seen.add(name)
        # Extraction reads vendor/<repo>/, so an unpinned one is unpinned source.
        if t["repo"] not in pinned:
            sys.exit(f"{where}: repo {t['repo']!r} is not in repos.lock")
        for pr in t.setdefault("proves", []):
            # The report reads them after the whole run: checked here instead.
            if not isinstance(pr, dict) or set(pr) != {"theorem", "item"}:
                sys.exit(f"{where}: a `proves` entry is {{ theorem = ..., item = ... }}")

        args = []
        for p in t.get("start_from", []):
            # Charon comma-splits this flag's value itself.
            if "," in p:
                sys.exit(f"{where}: {p!r} must not contain ','")
            args += ["--start-from", p]
        for key in CHARON_FLAGS:
            for p in t.get(key, []) + t.get(key + "_extra", []):
                args += ["--" + key, p]

        # `dest` is derived, not declared, so it and the module path cannot disagree.
        targets.append(t | {"dest": f"{LIB_DIR}/{MODEL_DIR}/{name}", "args": args, "cargo": cargo})

    check_patch_dirs(seen, pinned)
    # cli.py checked the pin: the version here is both the project's and the running one.
    return {"keal": __version__, "features": features, "targets": targets}


# --- patches --------------------------------------------------------------


def pre_patch_rows() -> list[dict]:
    """The pre-patches fetch.sh repos applied."""
    return [
        {"repo": r, "patch": p.name, "gap": gap_report.patch_header(p, "Gap")}
        for r in sorted(lock_names())
        for p in sorted((ROOT / PRE_PATCH_DIR / r).glob("*.patch"))
    ]


def check_patch_dirs(names: set, pinned: set):
    """A misfiled patch would never apply, and never complain. Runs under --dry-run."""
    dirs = {POST_PATCH_DIR} | {f"{PRE_PATCH_DIR}/{r}" for r in pinned}
    for p in (ROOT / "patches").rglob("*.patch"):
        if p.parent.relative_to(ROOT).as_posix() not in dirs:
            sys.exit(f"{p.relative_to(ROOT)}: expected {PRE_PATCH_DIR}/<repo in repos.lock>/ "
                     f"or {POST_PATCH_DIR}/")
        gap_report.patch_header(p, "Gap")
    for t, p in gap_report.post_patches():
        if t not in names:
            sys.exit(f"{p.relative_to(ROOT)}: no target {t!r} in {TARGETS_FILE}")


def apply_post_patches(name: str, dest: Path) -> list[dict]:
    """Apply one target's patches, in sorted order, to the generated Lean in `dest`.
    Returns {patch, gap} per patch applied.

    One that does not apply is our own breakage, not a translation gap: the run stops
    rather than scan or sync an unpatched model. No Lean: nothing to patch.
    """
    applied = []
    if not any(dest.glob("*.lean")):
        return applied
    # `git apply`, not patch(1): one behavior on every platform (GNU and macOS patch
    # disagree over hunk context), all-or-nothing, and no .orig/.rej. Inside a work tree
    # it drops paths outside the cwd - silently, exit 0 - and OUT is in one
    # (`extractions/`), so the ceiling keeps git from finding it.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(dest.parent)}
    for p in (p for t, p in gap_report.post_patches() if t == name):
        r = subprocess.run(
            ["git", "apply", "-p1", str(p)],
            cwd=dest,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode:
            sys.exit(f"{p.relative_to(ROOT)} does not apply in {dest}:\n{r.stdout}{r.stderr}")
        applied.append({"patch": p.name, "gap": gap_report.patch_header(p, "Gap")})
    return applied


# --- running the tools ----------------------------------------------------

# Charon needs more than the default 8MB stack. Set through a shell: CPython's
# setrlimit cannot raise RLIMIT_STACK on macOS, the `ulimit` builtin can.
STACK_KB = 65520  # macOS's hard cap; Linux's is unlimited


def run_tool(cmd, log: Path, env: dict, cwd: Path | None = None) -> int:
    """Run one tool, its command on the log's first line; a negative code = killed by signal."""
    shell = ["/bin/sh", "-c", f'ulimit -s {STACK_KB} 2>/dev/null; exec "$@"', "sh"]
    try:
        with log.open("wb") as fh:
            where = f"cd {shlex.quote(str(cwd))} && " if cwd else ""
            fh.write(f"$ {where}{shlex.join(cmd)}\n".encode())
            fh.flush()  # ahead of the tool's own output
            # stdin from /dev/null: cargo otherwise eats the driver's input.
            p = subprocess.run(
                shell + cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=fh,
                stderr=subprocess.STDOUT,
                check=False,
            )
        rc = p.returncode
    except OSError as e:
        # Only a missing cwd (vendor/<repo>/<crate>) raises: the shell turns a bad binary into
        # exit 126 or 127. One target fails, not the run.
        log.write_text(f"keal extract: could not run {cmd[0]}: {e}\n")
        rc = 127
    return rc


def extract_one(t, out, aeneas, env):
    """Extract one target into OUT; `aeneas` is the command with any --aeneas-args.
    Returns (the target's run.json `run`, console note)."""
    name = t["name"]
    llbc, dest = out / f"{name}.llbc", out / MODEL_DIR / name
    # Clear both: a stale Lean dir from a previous run would look like success.
    llbc.unlink(missing_ok=True)
    shutil.rmtree(dest, ignore_errors=True)

    # `-- --locked`: the crate graph must resolve exactly as the committed Cargo.lock; it lists
    # every optional dependency, so `--features` resolves within it.
    # `--sysroot=default`: skip Charon's full-MIR sysroot; std is opaque for every target.
    crc = run_tool(
        [str(CHARON), "cargo", "--preset=aeneas", "--sysroot=default"]
        + t["args"]
        + ["--dest-file", str(llbc), "--", "--locked", *t["cargo"]],
        out / f"charon-{name}.log",
        env,
        cwd=ROOT / "vendor" / t["repo"] / t["crate"],
    )

    arc = None
    if llbc.exists():
        # -split-files also emits *External_Template.lean: the trusted surface.
        # -subdir: written to `dest`, importing each other by the module path under libs/.
        aeneas_cmd = [
            *aeneas,
            "-backend", "lean",
            "-split-files",
            "-use-lean-modules", "false",
            "-no-progress-bar",
            "-print-error-emitters",
            "-print-error-diagnostics",
            str(llbc),
            "-dest", str(out),
            "-subdir", f"{MODEL_DIR}/{name}",
        ]
        arc = run_tool(aeneas_cmd, out / f"aeneas-{name}.log", env)

    rcs = f"charon {gap_report.describe_rc(crc)}, aeneas {gap_report.describe_rc(arc)}"
    note = "" if crc == 0 and arc == 0 else f"  [{rcs}]"
    return {"charon_rc": crc, "aeneas_rc": arc}, note


# Aeneas silences its own list of linters; `nameCheck` also fires on generated names, e.g.
# the `__N` defs of serde's anonymous consts.
LINTER_OFF = "set_option linter.style.longLine false\n"
EXTRA_LINTER_OFF = "set_option linter.style.nameCheck false\n"


def sync_dest(staging: Path, dest: Path):
    """Copy the generated files into libs/, leaving hand-written ones alone.

    NOTE: this edits generated code. `Types.lean` and `Funs.lean` get `EXTRA_LINTER_OFF`
    after Aeneas's own linter options.
    """
    copied = [n for n in gap_report.GENERATED if (staging / n).exists()]
    dest.mkdir(parents=True, exist_ok=True)
    for n in copied:
        txt = (staging / n).read_text()
        if n in ("Types.lean", "Funs.lean"):
            if LINTER_OFF not in txt:
                # Fails loudly if Aeneas stops emitting the `longLine` option.
                sys.exit(f"{staging / n}: no `{LINTER_OFF.strip()}` to follow")
            txt = txt.replace(LINTER_OFF, LINTER_OFF + EXTRA_LINTER_OFF, 1)
        (dest / n).write_text(txt)
    return copied


def remove_generated(dest: Path):
    """Delete the generated files a previous sync left in dest; hand-written ones stay."""
    removed = [n for n in gap_report.GENERATED if (dest / n).exists()]
    for n in removed:
        os.remove(dest / n)
    return removed


# --- the run --------------------------------------------------------------


def extract_targets(run: dict, out: Path, only: set, aeneas: list, env: dict):
    """Extract each target into `out` and sync each usable model into libs/."""
    for t in run["targets"]:
        name, dest = t["name"], t["dest"]
        if only and name not in only:
            print(f"==> not run (--only): {name}")
            continue

        print(f"==> extract: {name}")
        t["run"], note = extract_one(t, out, aeneas, env)
        staging = out / MODEL_DIR / name
        t["post"] = apply_post_patches(name, staging)
        if t["post"]:
            note += "  post: " + ", ".join(r["patch"] for r in t["post"])

        # Count this target now, so the run reports as it goes.
        rec = gap_report.scan_target(out, t)
        print(f"    {gap_report.format_target(rec)}{note}")

        # Replace the target's model in libs/ with this run's; a failed extraction leaves none.
        removed = remove_generated(ROOT / dest)
        if rec["verdict"] not in gap_report.HARD_BLOCKERS:
            print(f"    synced to {dest}: {', '.join(sync_dest(staging, ROOT / dest))}")
        else:
            if removed:
                # The fills stay and import the model: `lake build` fails with a bad import.
                print(f"    removed old model from {dest}: {', '.join(removed)}")
            print(f"    not synced to {dest}: {rec['verdict']}")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=f"Run Charon + Aeneas over the targets in {TARGETS_FILE}.",
    )
    ap.add_argument(
        "out_dir",
        nargs="?",
        help="work dir: llbcs, logs, staged Lean, run.json (default: extractions/, gitignored)",
    )
    ap.add_argument(
        "--only",
        default="",
        help="comma-separated target names; the others are recorded as 'not run'",
    )
    ap.add_argument(
        "--local",
        action="store_true",
        help="extract vendor/ as it is, local edits included: skip fetch.sh repos (no pin "
        "check, no reset, patches/pre/ not re-applied), e.g. to try a pre-patch before "
        "writing it; the report is marked not for commit",
    )
    ap.add_argument(
        "--no-report",
        action="store_true",
        help=f"extract and sync only, leaving {gap_report.REPORT} untouched (setup.sh lean)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help=f"validate {TARGETS_FILE} and the patch layout, then stop (no toolchain needed)",
    )
    ap.add_argument(
        "--aeneas-args",
        default="",
        metavar="ARGS",
        help="extra Aeneas flags, for debugging, e.g. --aeneas-args='-sequential -log "
        "Translate,Interp' (-sequential: an ordered log, but it stops at the first crash)",
    )
    args = ap.parse_args()
    bind()

    run = parse_targets()
    only = {n.strip() for n in args.only.split(",") if n.strip()}
    unknown = only - {t["name"] for t in run["targets"]}
    if unknown:
        ap.error("--only: no such target(s): " + ", ".join(sorted(unknown)))

    print(f"==> {TARGETS_FILE}")
    # In the job log too: Charon's command line, with --features, is only in its log file.
    print(f"    cargo features: {', '.join(['default', *run['features']])}")
    for t in run["targets"]:
        mark = "" if not only or t["name"] in only else "  (filtered out)"
        print(f"    {t['name']} ({t['crate']}) -> {t['dest']}{mark}")
    print()

    if args.dry_run:
        print(f"==> dry run: {TARGETS_FILE} valid")
        return 0

    # Re-applies patches/pre/; a checkout off its pin stops the run.
    fetch = project.sh("fetch.sh", "repos")
    if not args.local and subprocess.run(fetch, env=build_env(), check=False).returncode:
        return 1

    for p in (CHARON, AENEAS):
        if not p.exists():
            print(f"missing {p}: run keal setup toolchain first", file=sys.stderr)
            return 1

    out = Path(args.out_dir or ROOT / "extractions").resolve()
    out.mkdir(parents=True, exist_ok=True)
    # Written once, at the end: a run that dies midway leaves none to report from.
    run_file = out / gap_report.RUN_FILE
    run_file.unlink(missing_ok=True)
    # fetch.sh repos applied them; --local skipped it, so nothing says they are in vendor/.
    run["pre"] = [] if args.local else pre_patch_rows()
    # Only a complete run on the pinned source gives the report to commit: --local may have
    # extracted vendor/ edits that no patch carries yet. CI's full run checks the committed one.
    filtered = len(run["targets"]) - len(only) if only else 0
    if args.local:
        run["not_for_commit"] = "--local run"
    elif filtered:
        run["not_for_commit"] = f"partial run ({filtered} filtered out)"
    else:
        run["not_for_commit"] = "" if run["targets"] else "nothing ran"

    env = build_env()
    # Not pinned: Charon compiles the crate for this machine, with these variables.
    run["host"] = f"{platform.system()} {platform.machine()}"
    run["env"] = {k: v for k, v in sorted(env.items()) if RUST_ENV.fullmatch(k)}
    if run["env"]:
        print(f"==> not pinned, from the environment: {', '.join(run['env'])}\n")

    aeneas = [str(AENEAS), *shlex.split(args.aeneas_args)]
    extract_targets(run, out, only, aeneas, env)
    run_file.write_text(json.dumps(run, indent=1) + "\n")

    print()
    if not args.no_report:
        gap_report.main(out)
    print(f"==> models in {out}/{MODEL_DIR}/<target>/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
