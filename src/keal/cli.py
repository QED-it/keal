"""
keal: formal verification of Rust in Lean 4. One entry point for the pipeline's commands.

    keal COMMAND [ARGS ...]
    keal COMMAND --help

Run anywhere inside a Keal project: keal finds the project root above the working directory
(keal/project.py) and works on that project, at its pins, its pin of keal included.
`keal bootstrap` starts one.
"""

import importlib
import os
import sys

from keal import __version__, project

# command -> (module of this package or script under sh/, one-line summary), in the order a
# project uses them.
COMMANDS = {
    "bootstrap": ("bootstrap", "once, in an empty directory: a new project for a Rust repo"),
    "setup": ("setup.sh", "on a clone of a project: [toolchain|lean], with none both"),
    "extract": ("extract", "translate the targets to Lean, sync libs/, write the gap report"),
    "check": ("ci_checks", "the checks CI runs, or the named ones; before each push"),
    "gap-report": ("gap_report", "re-render the gap report of a finished run: OUT_DIR"),
    "fetch": ("fetch.sh", "repos | mathlib: the pinned sources, or the Mathlib cache"),
}


def usage(out=sys.stdout) -> None:
    print("usage: keal COMMAND [ARGS ...]   (keal COMMAND --help for its options)\n", file=out)
    width = max(map(len, COMMANDS))
    for name, (_, summary) in COMMANDS.items():
        print(f"  {name:<{width}}  {summary}", file=out)
    print("\n  --version   print keal's version", file=out)


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        usage()
        return 0
    if args[0] in ("-V", "--version"):
        print(f"keal {__version__}")
        return 0
    cmd, rest = args[0], args[1:]

    # A project is worked on only by the keal it pins; --help is no work. Checked first: an
    # unknown command may be the pinned keal's.
    root = project.find_root()
    if root and not {"-h", "--help"} & set(rest):
        project.check_version(root)
    if cmd not in COMMANDS:
        print(f"keal: unknown command {cmd!r}\n", file=sys.stderr)
        usage(sys.stderr)
        return 2

    target = COMMANDS[cmd][0]
    if target.endswith(".sh"):
        # The script names the project it needs itself, so its --help works anywhere. An
        # inherited KEAL_ROOT is not ours: dropped.
        env = {k: v for k, v in os.environ.items() if k != "KEAL_ROOT"}
        line = project.sh(target, *rest)
        os.execve(line[0], line, env | project.sh_env(root))
    # argparse names the program after argv[0]: usage lines read `keal CMD`.
    sys.argv = [f"keal {cmd}", *rest]
    return importlib.import_module(f"keal.{target}").main() or 0


if __name__ == "__main__":
    sys.exit(main())
