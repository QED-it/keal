"""
keal extract: run Charon and Aeneas on each target, sync the models into libs/, write the gap
report.

    keal extract [OUT_DIR] [options]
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

# Set by bind().
ROOT = CHARON = AENEAS = None

TARGETS_FILE = "targets.toml"

# A target's model: libs/<Lib>/Model/<Target>/, module <Lib>.Model.<Target>.
LIB_DIR = "libs"
MODEL_DIR = None  # set by bind()

# Target names become Lean module components.
MODULE_NAME = re.compile(r"[A-Z][A-Za-z0-9]*")

# Charon's pattern flags; each also takes an `_extra` list.
CHARON_FLAGS = ("opaque", "exclude", "include")
# The keys a [[target]] or [defaults] may set.
TARGET_KEYS = {"name", "repo", "crate", "start_from", "proves",
               *CHARON_FLAGS, *(f + "_extra" for f in CHARON_FLAGS)}

# Pre-patches apply to vendor/<repo>/, post-patches to the generated Lean.
PRE_PATCH_DIR = "patches/pre"
POST_PATCH_DIR = gap_report.POST_PATCH_DIR


def bind():
    """Tie the module, and gap_report, to the project around the working directory."""
    global ROOT, CHARON, AENEAS, MODEL_DIR
    gap_report.bind()
    ROOT, MODEL_DIR = gap_report.ROOT, gap_report.MODEL_DIR
    CHARON, AENEAS = ROOT / "vendor/charon/bin/charon", ROOT / "vendor/aeneas/bin/aeneas"


# --- environment ----------------------------------------------------------

# Rust build variables read from the environment, recorded in run.json.
RUST_ENV = re.compile(r"RUSTFLAGS|CARGO_ENCODED_RUSTFLAGS|CARGO_BUILD_(RUSTFLAGS|TARGET)"
                      r"|CARGO_TARGET_\w+_RUSTFLAGS|RUSTC|RUSTC_(WORKSPACE_)?WRAPPER")


def build_env() -> dict:
    """The environment of the tools and the shell scripts."""
    env = os.environ | project.sh_env(ROOT)
    env["CARGO_INCREMENTAL"] = "0"
    # rustup's cargo first: Charon calls a bare `cargo`.
    shims = [str(Path.home() / d) for d in (".cargo/bin", ".elan/bin")]
    env["PATH"] = os.pathsep.join([*shims, env.get("PATH", "")])
    env["OCAMLRUNPARAM"] = ",".join(filter(None, [env.get("OCAMLRUNPARAM"), "b=1"]))
    return env


# --- targets.toml ---------------------------------------------------------


def lock_names() -> set:
    """The repo names in repos.lock."""
    lines = (ROOT / "repos.lock").read_text().splitlines()
    return {ln.split()[0] for ln in lines if ln.strip() and not ln.startswith("#")}


def check_keys(where: str, table: dict, allowed: set):
    """Exit on an unknown key."""
    if unknown := set(table) - allowed:
        sys.exit(f"{where}: unknown key(s) {', '.join(sorted(unknown))}")


def parse_targets() -> dict:
    """The validated targets: run.json's skeleton."""
    data = tomllib.loads((ROOT / TARGETS_FILE).read_text())
    check_keys(TARGETS_FILE, data, {project.VERSION_KEY, "features", "defaults", "target"})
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
        if t["repo"] not in pinned:
            sys.exit(f"{where}: repo {t['repo']!r} is not in repos.lock")
        for pr in t.setdefault("proves", []):
            if not isinstance(pr, dict) or set(pr) != {"theorem", "item"}:
                sys.exit(f"{where}: a `proves` entry is {{ theorem = ..., item = ... }}")

        args = []
        for p in t.get("start_from", []):
            # Charon splits this flag on commas.
            if "," in p:
                sys.exit(f"{where}: {p!r} must not contain ','")
            args += ["--start-from", p]
        for key in CHARON_FLAGS:
            for p in t.get(key, []) + t.get(key + "_extra", []):
                args += ["--" + key, p]

        targets.append(t | {"dest": f"{LIB_DIR}/{MODEL_DIR}/{name}", "args": args, "cargo": cargo})

    check_patch_dirs(seen, pinned)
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
    """Exit on a patch outside patches/pre/<repo>/ and patches/post/, or for no target."""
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
    """Apply the target's post-patches to the Lean in `dest`, in order; exit if one fails."""
    applied = []
    if not any(dest.glob("*.lean")):
        return applied
    # Inside a work tree, git apply silently skips paths outside it: keep it out of ours.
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

# Charon's stack, raised with `ulimit`: macOS refuses setrlimit.
STACK_KB = 65520  # macOS's hard cap


def run_tool(cmd, log: Path, env: dict, cwd: Path | None = None) -> int:
    """Run a tool, its command line first in the log. Negative: killed by a signal."""
    shell = ["/bin/sh", "-c", f'ulimit -s {STACK_KB} 2>/dev/null; exec "$@"', "sh"]
    try:
        with log.open("wb") as fh:
            where = f"cd {shlex.quote(str(cwd))} && " if cwd else ""
            fh.write(f"$ {where}{shlex.join(cmd)}\n".encode())
            fh.flush()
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
        # A missing crate directory fails the target, not the run.
        log.write_text(f"keal extract: could not run {cmd[0]}: {e}\n")
        rc = 127
    return rc


def extract_one(t, out, aeneas, env):
    """Extract one target into `out`: (its run.json `run`, a console note)."""
    name = t["name"]
    llbc, dest = out / f"{name}.llbc", out / MODEL_DIR / name
    # A stale model would look like success.
    llbc.unlink(missing_ok=True)
    shutil.rmtree(dest, ignore_errors=True)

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


# The bodies of template axioms keal knows, written into a new fill in their place.
KNOWN_FILLS = project.TEMPLATE / "dot-agent/skills/extract-post/known-fills.lean"


def known_fills(txt: str) -> str:
    """`txt`, a template, with each axiom that has a known fill replaced by it."""
    for fill in KNOWN_FILLS.read_text().split("\n\n"):
        name = re.search(r"^def (\S+)", fill, re.M)
        at = name and re.search(rf'^@\[(?:[^]"]|"[^"]*")*\]\s*axiom {re.escape(name[1])}\s'
                                r".*?(?=\n\n|\n?\Z)", txt, re.M | re.S)
        if at:
            txt = txt[:at.start()] + fill.strip() + txt[at.end():]
    return txt


# Generated names, such as serde's `__N`, fail nameCheck.
LINTER_OFF = "set_option linter.style.longLine false\n"
EXTRA_LINTER_OFF = "set_option linter.style.nameCheck false\n"


def sync_dest(staging: Path, dest: Path):
    """Copy the generated files into libs/, turning off nameCheck in Types.lean and
    Funs.lean. A missing fill, `*External.lean`, starts as its template's axioms, the known
    fills in place of theirs; an existing one is hand-written and left alone."""
    copied = [n for n in gap_report.GENERATED if (staging / n).exists()]
    seeded = []
    dest.mkdir(parents=True, exist_ok=True)
    for n in copied:
        txt = (staging / n).read_text()
        if n in ("Types.lean", "Funs.lean"):
            if LINTER_OFF not in txt:
                sys.exit(f"{staging / n}: no `{LINTER_OFF.strip()}` to follow")
            txt = txt.replace(LINTER_OFF, LINTER_OFF + EXTRA_LINTER_OFF, 1)
        (dest / n).write_text(txt)
        fill = dest / n.replace("_Template", "")
        if fill.name != n and not fill.exists():
            fill.write_text(known_fills(txt))
            seeded.append(f"{fill.name} (new fill: commit it)")
    return copied + seeded


# Present once `keal setup lean` (keal fetch mathlib) has run.
MATHLIB_OLEANS = ".lake/packages/mathlib/.lake/build/lib/lean/Mathlib"


def lake_build(name: str, dest: Path, out: Path, env: dict) -> int | None:
    """`lake build` the synced model in `dest`: its exit code, None without Mathlib's oleans."""
    if not (ROOT / MATHLIB_OLEANS).is_dir():
        return None
    mods = [f"{MODEL_DIR}/{name}/{f.stem}".replace("/", ".") for f in sorted(dest.glob("*.lean"))]
    return run_tool(["lake", "build", *mods], out / f"lake-{name}.log", env, cwd=ROOT)


def remove_generated(dest: Path):
    """Delete the generated files in `dest`."""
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

        rec = gap_report.scan_target(out, t)
        print(f"    {gap_report.format_target(rec)}{note}")

        # A failed extraction leaves no model.
        removed = remove_generated(ROOT / dest)
        if rec["verdict"] not in gap_report.HARD_BLOCKERS:
            print(f"    synced to {dest}: {', '.join(sync_dest(staging, ROOT / dest))}")
            rc = t["run"]["lake_rc"] = lake_build(name, ROOT / dest, out, env)
            print("    lake build: " + (
                "skipped, no Mathlib oleans (keal setup lean)" if rc is None else "ok" if rc == 0
                else f"FAIL {gap_report.Verdict.LEAN_ERRORS}: see lake-{name}.log"))
        else:
            if removed:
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
        help="extract vendor/ as it is, without resetting it to its pins; the report is "
        "marked not for commit",
    )
    ap.add_argument(
        "--no-report",
        action="store_true",
        help=f"extract and sync only, leaving {gap_report.REPORT} untouched (setup.sh lean)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help=f"validate {TARGETS_FILE} and the patch layout, then stop",
    )
    ap.add_argument(
        "--aeneas-args",
        default="",
        metavar="ARGS",
        help="extra Aeneas flags, e.g. --aeneas-args='-sequential -log Translate'",
    )
    args = ap.parse_args()
    bind()

    run = parse_targets()
    only = {n.strip() for n in args.only.split(",") if n.strip()}
    unknown = only - {t["name"] for t in run["targets"]}
    if unknown:
        ap.error("--only: no such target(s): " + ", ".join(sorted(unknown)))

    print(f"==> {TARGETS_FILE}")
    print(f"    cargo features: {', '.join(['default', *run['features']])}")
    for t in run["targets"]:
        mark = "" if not only or t["name"] in only else "  (filtered out)"
        print(f"    {t['name']} ({t['crate']}) -> {t['dest']}{mark}")
    print()

    if args.dry_run:
        print(f"==> dry run: {TARGETS_FILE} valid")
        return 0

    # Reset vendor/ to its pins and patches/pre/.
    fetch = project.sh("fetch.sh", "repos")
    if not args.local and subprocess.run(fetch, env=build_env(), check=False).returncode:
        return 1

    for p in (CHARON, AENEAS):
        if not p.exists():
            print(f"missing {p}: run keal setup toolchain first", file=sys.stderr)
            return 1

    out = Path(args.out_dir or ROOT / "extractions").resolve()
    out.mkdir(parents=True, exist_ok=True)
    # Written at the end: a crashed run leaves none.
    run_file = out / gap_report.RUN_FILE
    run_file.unlink(missing_ok=True)
    run["pre"] = [] if args.local else pre_patch_rows()
    # Only a full run on the pinned source gives a report to commit.
    filtered = len(run["targets"]) - len(only) if only else 0
    if args.local:
        run["not_for_commit"] = "--local run"
    elif filtered:
        run["not_for_commit"] = f"partial run ({filtered} filtered out)"
    else:
        run["not_for_commit"] = "" if run["targets"] else "nothing ran"

    env = build_env()
    # Not pinned, so recorded.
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
