"""
keal check: the checks CI runs. Run after an extraction.

    keal check [check ...]
"""

import argparse
import difflib
import shutil
import subprocess
import sys
import tomllib

from keal import gap_report

ROOT = None  # set by main()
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
    return run(sys.executable, "-m", "keal", "extract", "--dry-run", stdout=subprocess.DEVNULL)


def extraction() -> bool:
    """libs/ and the gap report are as committed."""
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


# Per test, a rewrite of the Rust output before the comparison.
REWRITES = {}


def difftest() -> bool:
    """Each test's Lean half, <name>/<name>.lean, and Rust half, <name>/main.rs, print the
    same lines."""
    names = sorted(p.parent.name for p in (ROOT / DIFFTEST).glob("*/main.rs"))
    if not names:
        print(f"no tests under {DIFFTEST}")
        return True
    # Seed from the source's Cargo.lock.
    repo = tomllib.loads((ROOT / "targets.toml").read_text())["defaults"]["repo"]
    shutil.copyfile(ROOT / "vendor" / repo / "Cargo.lock", ROOT / DIFFTEST / "Cargo.lock")
    passed = True
    for name in names:
        rewrite = REWRITES.get(name, lambda lines: lines)
        lean_path, rust_path = f"{DIFFTEST}/{name}/{name}.lean", f"{DIFFTEST}/{name}/main.rs"
        lean = output("lake", "lean", lean_path)
        rust = rewrite(output("cargo", "run", "-q", "--manifest-path", f"{DIFFTEST}/Cargo.toml",
                              "--bin", name))
        diff = "\n".join(difflib.unified_diff(lean, rust, lean_path, rust_path, lineterm=""))
        print(diff or f"ok   {name}: {len(lean)} lines match")
        passed &= not diff
    return passed


def blocked() -> list[str]:
    """The targets with no model in libs/, as the gap report's hard blockers."""
    try:
        ts = tomllib.loads((ROOT / "targets.toml").read_text()).get("target", [])
    except (OSError, tomllib.TOMLDecodeError):  # the targets check says why
        return []
    models = ROOT / "libs" / gap_report.MODEL_DIR
    return [t["name"] for t in ts if not (models / t["name"]).is_dir()]


# In run order.
CHECKS = {
    "targets": targets,
    "extraction": extraction,
    "native-decide": native_decide,
    "difftest": difftest,
}


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    width = max(map(len, CHECKS))
    ap = argparse.ArgumentParser(
        description="Run the checks CI runs, or the named ones. Stops at the first failure.",
        epilog="checks:\n" + "\n".join(f"  {n:<{width}}  {' '.join(fn.__doc__.split())}"
                                        for n, fn in CHECKS.items()),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("checks", nargs="*", metavar="check", help="a check to run (default: all)")
    names = ap.parse_args().checks or list(CHECKS)
    global ROOT
    gap_report.bind()
    ROOT = gap_report.ROOT
    unknown = [n for n in names if n not in CHECKS]
    if unknown:
        print(f"unknown check: {' '.join(unknown)} (one of: {' '.join(CHECKS)})", file=sys.stderr)
        return 2
    for name in names:
        print(f"==> {name}")
        if not CHECKS[name]():
            sys.exit(f"{name} failed")
    if names := blocked():  # not a failure: the gap report tracks them
        print(f"note: {len(names)} blocked target(s), no model: {', '.join(names)} "
              f"({gap_report.REPORT})")
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
