"""The project a command works on, and a new project's files."""

import json
import os
import shutil
import sys
import tomllib
from pathlib import Path

from keal import __version__

# The files that mark a project's root.
MARKERS = ("targets.toml", "repos.lock")
SH = Path(__file__).resolve().parent / "sh"
# A new project's files; a `dot-x` path component becomes `.x`.
TEMPLATE = Path(__file__).resolve().parent / "template"
DOT = "dot-"
VERSION_KEY = "keal_version"
UNSET = f'{VERSION_KEY} = ""'
# The toolchain pins a project shares with the template.
TOOLCHAIN_REPOS = ("aeneas", "charon")
LEAN_TOOLCHAIN, LAKE_MANIFEST = "lean-toolchain", "lake-manifest.json"
# Symlinks, made by init: a wheel holds none.
LINKS = {".claude": ".agent"}


def find_root(start: Path | None = None) -> Path | None:
    """The nearest Keal project at or above `start`, the working directory by default."""
    cwd = (start or Path.cwd()).resolve()
    return next((d for d in (cwd, *cwd.parents) if all((d / m).is_file() for m in MARKERS)), None)


def root() -> Path:
    """The project around the working directory; exits when there is none."""
    found = find_root()
    if found is None:
        sys.exit(f"keal: not inside a Keal project (no {' + '.join(MARKERS)} at or above "
                 f"{Path.cwd()})")
    return found


def check_version(root: Path) -> None:
    """Exit unless `root` pins this keal and its toolchain."""
    try:
        want = tomllib.loads((root / MARKERS[0]).read_text()).get(VERSION_KEY)
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"{MARKERS[0]}: {e}")
    if want == __version__:
        check_toolchain(root)
        return
    pinned = f"pins keal {want}" if want else f"pins no keal: it has no {VERSION_KEY}"
    sys.exit(f"keal: this is keal {__version__}, and {root / MARKERS[0]} {pinned}.\n"
             + (f"Install keal {want}, or to" if want else "To") + f" move the project to this "
             f'one set {VERSION_KEY} = "{__version__}" there, then re-run keal extract.')


def lock_rows(lock: Path) -> dict[str, list[str]]:
    """repos.lock's entries: name -> [url, commit]."""
    rows = (ln.split() for ln in lock.read_text().splitlines())
    return {r[0]: r[1:] for r in rows if r and not r[0].startswith("#")}


def lean_packages(manifest: Path) -> dict[str, tuple]:
    """lake-manifest.json's packages: name -> (source, rev)."""
    return {p["name"]: (p.get("url") or p.get("dir"), p.get("rev"))
            for p in json.loads(manifest.read_text())["packages"]}


def check_toolchain(root: Path) -> None:
    """Exit unless `root` pins the template's toolchain, printing the pins to set."""
    pins = lock_rows(root / MARKERS[1])
    lines = {ln.split()[0]: ln for ln in (TEMPLATE / MARKERS[1]).read_text().splitlines()
             if ln.split() and ln.split()[0] in TOOLCHAIN_REPOS}
    fixes = [f"{MARKERS[1]}:\n    {ln}" for name, ln in lines.items()
             if pins.get(name) != ln.split()[1:]]
    lean, mine = (TEMPLATE / LEAN_TOOLCHAIN).read_text().strip(), root / LEAN_TOOLCHAIN
    if not mine.is_file() or mine.read_text().strip() != lean:
        fixes.append(f"{LEAN_TOOLCHAIN}:\n    {lean}")
    # A project may add packages of its own.
    want = lean_packages(TEMPLATE / LAKE_MANIFEST)
    try:
        have = lean_packages(root / LAKE_MANIFEST)
    except (OSError, ValueError, KeyError):
        have = {}
    if stale := sorted(n for n, pin in want.items() if have.get(n) != pin):
        fixes.append(f"{LAKE_MANIFEST}: the entries of {', '.join(stale)}, as in\n    "
                     f"{TEMPLATE / LAKE_MANIFEST}")
    if fixes:
        sys.exit(f"keal: keal {__version__} is written for another toolchain than {root} pins. "
                 f"Set:\n  " + "\n  ".join(fixes) + "\nthen rm -rf the bumped vendor/ repos, "
                 "keal setup, and keal extract.")


def sh(script: str, *args: str) -> list[str]:
    """The command line of a packaged shell script."""
    return [shutil.which("bash") or "/bin/bash", str(SH / script), *args]


def sh_env(root: Path | None) -> dict[str, str]:
    """The shell scripts' environment: the project, and the Python running keal."""
    return {"KEAL_PYTHON": sys.executable} | ({"KEAL_ROOT": str(root)} if root else {})


def template_files() -> list[tuple[Path, Path]]:
    """Each template file with its path in a project."""
    files = []
    for src in sorted(TEMPLATE.rglob("*")):
        rel = src.relative_to(TEMPLATE)
        if src.is_file() and "__pycache__" not in rel.parts and src.name != ".DS_Store":
            parts = ["." + p.removeprefix(DOT) if p.startswith(DOT) else p for p in rel.parts]
            files.append((src, Path(*parts)))
    return files


def init(dest: Path) -> list[Path]:
    """Write the template into `dest`, replacing nothing. Returns the files written."""
    files = template_files()
    taken = [rel for _, rel in files if (dest / rel).exists()]
    taken += [Path(link) for link in LINKS if os.path.lexists(dest / link)]
    if taken:
        sys.exit(f"{dest}: not empty enough for a new Keal project, it already has: "
                 + ", ".join(map(str, taken)))
    for src, rel in files:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest / rel)
    targets = dest / MARKERS[0]
    targets.write_text(targets.read_text().replace(UNSET, f'{VERSION_KEY} = "{__version__}"', 1))
    for link, to in LINKS.items():
        os.symlink(to, dest / link)
    return [rel for _, rel in files] + [Path(link) for link in LINKS]
