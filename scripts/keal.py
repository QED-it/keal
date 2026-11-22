#!/usr/bin/env python3
"""
keal: formal verification of Rust in Lean 4. One entry point for the pipeline's scripts.

    keal COMMAND [ARGS ...]
    keal COMMAND --help

Run anywhere inside a Keal project (a fresh clone of Keal, or a bootstrapped one): keal finds
the project root above the working directory and runs that project's own scripts, at its pins.
`keal` at the repo root is a link to this file; put one on PATH once, e.g.
`ln -sf "$PWD/keal" ~/.local/bin/keal`, and every project's `keal` resolves to its own copy.
"""

import os
import runpy
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent  # scripts/
# command -> (script under scripts/, one-line summary), in the order a project uses them.
COMMANDS = {
    "bootstrap": ("bootstrap.py", "once, on a fresh clone of Keal: connect a Rust repo"),
    "setup": ("setup.sh", "on a clone of a project: [toolchain|lean], with none both"),
    "extract": ("extract.py", "translate the targets to Lean, sync libs/, write the gap report"),
    "check": ("ci_checks.py", "the checks CI runs, or the named ones; before each push"),
    "gap-report": ("gap_report.py", "re-render the gap report of a finished run: OUT_DIR"),
    "fetch": ("fetch.sh", "repos | mathlib: the pinned sources, or the Mathlib cache"),
}


def is_root(d: Path) -> bool:
    return (d / "targets.toml").is_file() and (d / "scripts" / "keal.py").is_file()


def find_root() -> Path | None:
    """The nearest Keal project at or above the working directory."""
    cwd = Path.cwd().resolve()
    return next((d for d in (cwd, *cwd.parents) if is_root(d)), None)


def usage(out=sys.stdout) -> None:
    print("usage: keal COMMAND [ARGS ...]   (keal COMMAND --help for its options)\n", file=out)
    width = max(map(len, COMMANDS))
    for name, (_, summary) in COMMANDS.items():
        print(f"  {name:<{width}}  {summary}", file=out)


def main() -> int:
    args = sys.argv[1:]
    root = find_root()
    # Another project: hand over to its own, pinned, keal before reading the command, so its
    # command list and help apply, not this copy's. Both sides resolved: a symlinked scripts/
    # would otherwise re-exec this same file forever.
    if root is not None:
        target = (root / "scripts" / "keal.py").resolve()
        if target != Path(__file__).resolve():
            os.execv(sys.executable, [sys.executable, str(target), *args])

    if not args or args[0] in ("-h", "--help", "help"):
        usage()
        return 0
    cmd, rest = args[0], args[1:]
    if cmd not in COMMANDS:
        print(f"keal: unknown command {cmd!r}\n", file=sys.stderr)
        usage(sys.stderr)
        return 2
    if root is None:
        sys.exit(f"keal: not inside a Keal project (no targets.toml + scripts/keal.py at or "
                 f"above {Path.cwd()})")

    script = HERE / COMMANDS[cmd][0]
    if script.suffix == ".sh":
        bash = shutil.which("bash") or "/bin/bash"
        os.execv(bash, [bash, str(script), *rest])
    # In this process, so usage lines read `keal CMD`; the scripts import their siblings
    # (gap_report), hence scripts/ on sys.path, as when run directly.
    sys.path.insert(0, str(HERE))
    sys.argv = [prog := f"keal {cmd}", *rest]
    # run_path sets argv[0] to the script's path, which argparse would show: `keal CMD` instead.
    import argparse

    init = argparse.ArgumentParser.__init__

    def init_keal(self, *a, **kw):
        kw.setdefault("prog", prog)
        init(self, *a, **kw)

    argparse.ArgumentParser.__init__ = init_keal
    runpy.run_path(str(script), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
