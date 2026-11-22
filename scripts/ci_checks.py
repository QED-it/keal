#!/usr/bin/env python3
"""
scripts/ci_checks.py: the repo-wide checks CI runs (.github/workflows/lean.yml), so a local run
fails where CI would. Run after an extraction (keal setup or keal extract).

    keal check [check ...]

With names, only those checks (CI runs each where it belongs, so the cheap ones fail fast); with
none, all of them. Stops at the first failing check, with exit 1.
"""

import argparse
import difflib
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import gap_report

ROOT = Path(__file__).resolve().parent.parent
DIFFTEST = "tests/difftest"


def run(*cmd: str, **kw) -> bool:
    """Run `cmd` in the repo root; True if it succeeds."""
    return subprocess.run(cmd, cwd=ROOT, **kw).returncode == 0


def output(*cmd: str) -> list[str]:
    """`cmd`'s stdout lines, stripped; exits if `cmd` fails."""
    p = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    if p.returncode:
        sys.exit(f"{' '.join(cmd)} failed:\n{p.stdout}")
    return [ln.strip() for ln in p.stdout.splitlines()]


def targets() -> bool:
    """targets.toml parses and validates."""
    return run(sys.executable, "scripts/extract.py", "--dry-run", stdout=subprocess.DEVNULL)


def extraction() -> bool:
    """libs/ and the gap report are as committed: the last extraction changed or added nothing."""
    changed = output("git", "status", "--porcelain", "--", "libs", gap_report.REPORT)
    for ln in changed:
        print(ln)
    return not changed


def native_decide() -> bool:
    """No native_decide in the Lean sources under libs/."""
    hits = [
        f"{p.relative_to(ROOT)}:{n}: {line.strip()}"
        for p in sorted((ROOT / "libs").rglob("*.lean"))
        if ".lake" not in p.parts
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if "native_decide" in line
    ]
    for hit in hits:
        print(hit)
    return not hits


def lint() -> bool:
    """ruff on scripts/, keal.py included, at ruff.toml's required-version (needs uv)."""
    version = tomllib.loads((ROOT / "ruff.toml").read_text())["required-version"]
    return run("uvx", "--from", f"ruff{version}", "ruff", "check", "scripts/")


# A test's rewrite of its Rust output into the Lean's, where they differ, as
# {name: fn(lines) -> lines}; others compare as is.
REWRITES = {}


def difftest() -> bool:
    """Each test runs its Lean half, <name>/<name>.lean, and its Rust half, <name>/main.rs, on
    the same inputs; their outputs must match. Needs vendor/."""
    # Every directory with a Rust half is a test; Cargo.toml needs a [[bin]] for it.
    names = sorted(p.parent.name for p in (ROOT / DIFFTEST).glob("*/main.rs"))
    if not names:
        print(f"no tests under {DIFFTEST}")
        return True
    # Seeded from the source's, cargo keeps its versions and adds only the test-only crates.
    repo = tomllib.loads((ROOT / "targets.toml").read_text())["defaults"]["repo"]
    shutil.copyfile(ROOT / "vendor" / repo / "Cargo.lock", ROOT / DIFFTEST / "Cargo.lock")
    passed = True
    for name in names:
        rewrite = REWRITES.get(name, lambda lines: lines)
        lean_path, rust_path = f"{DIFFTEST}/{name}/{name}.lean", f"{DIFFTEST}/{name}/main.rs"
        lean = output("lake", "lean", lean_path)  # builds its imports first, if stale
        rust = rewrite(output("cargo", "run", "-q", "--manifest-path", f"{DIFFTEST}/Cargo.toml",
                              "--bin", name))
        diff = "\n".join(difflib.unified_diff(lean, rust, lean_path, rust_path, lineterm=""))
        print(diff or f"ok   {name}: {len(lean)} lines match")
        passed &= not diff
    return passed


# In run order: the slow difftest last.
CHECKS = {
    "targets": targets,
    "extraction": extraction,
    "native-decide": native_decide,
    "lint": lint,
    "difftest": difftest,
}


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)  # in order with the tools' output when piped (CI)
    width = max(map(len, CHECKS))
    ap = argparse.ArgumentParser(
        description="Run the repo-wide checks CI runs: the named ones, or with no name all of "
        "them, in the order below. Stops at the first failing check, with exit 1.",
        epilog="checks:\n" + "\n".join(f"  {n:<{width}}  {' '.join(fn.__doc__.split())}"
                                        for n, fn in CHECKS.items()),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    # Not `choices`: an unknown name keeps its one-line error.
    ap.add_argument("checks", nargs="*", metavar="check", help="a check to run (default: all)")
    names = ap.parse_args().checks or list(CHECKS)
    unknown = [n for n in names if n not in CHECKS]
    if unknown:
        print(f"unknown check: {' '.join(unknown)} (one of: {' '.join(CHECKS)})", file=sys.stderr)
        return 2
    for name in names:
        print(f"==> {name}")
        if not CHECKS[name]():
            sys.exit(f"{name} failed")
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
