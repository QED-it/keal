"""
The project a command works on: the nearest directory at or above the working one that holds
targets.toml and repos.lock. The package holds no project state of its own, so one installed
`keal` serves every project. A new project starts as a copy of template/ (init).
"""

import os
import shutil
import sys
import tomllib
from pathlib import Path

from keal import __version__

# Both files make a directory a Keal project.
MARKERS = ("targets.toml", "repos.lock")
# The packaged shell scripts, run with bash: an installed file need not be executable.
SH = Path(__file__).resolve().parent / "sh"
# A new project's files. A path component `dot-x` there is `.x` in the project: packaging
# tools skip dot-files, and a real .gitignore or .github/ would act on this repo.
TEMPLATE = Path(__file__).resolve().parent / "template"
DOT = "dot-"
# targets.toml's pin of Keal itself, as the template spells it unset: init fills it in.
VERSION_KEY = "keal_version"
UNSET = f'{VERSION_KEY} = ""'
# Made by init, not copied: a wheel holds no symlinks. Claude Code reads .claude/.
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
    """Exit unless this keal is the one `root` pins. The gap report CI checks is a function of
    the tool too: two versions on one project would disagree over a file both write."""
    try:
        want = tomllib.loads((root / MARKERS[0]).read_text()).get(VERSION_KEY)
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"{MARKERS[0]}: {e}")
    if want == __version__:
        return
    pinned = f"pins keal {want}" if want else f"pins no keal: it has no {VERSION_KEY}"
    sys.exit(f"keal: this is keal {__version__}, and {root / MARKERS[0]} {pinned}.\n"
             + (f"Install keal {want}, or to" if want else "To") + f" move the project to this "
             f'one set {VERSION_KEY} = "{__version__}" there, then re-run keal extract.')


def sh(script: str, *args: str) -> list[str]:
    """The command line of a packaged shell script; it needs sh_env() in its environment."""
    return [shutil.which("bash") or "/bin/bash", str(SH / script), *args]


def sh_env(root: Path | None) -> dict[str, str]:
    """What the shell scripts read: the project they work on, and the Python that runs keal
    (`"$KEAL_PYTHON" -m keal` is this keal, on PATH or not)."""
    return {"KEAL_PYTHON": sys.executable} | ({"KEAL_ROOT": str(root)} if root else {})


def template_files() -> list[tuple[Path, Path]]:
    """Each template file with its path in a project, `dot-` components made `.` ones."""
    files = []
    for src in sorted(TEMPLATE.rglob("*")):
        rel = src.relative_to(TEMPLATE)
        if src.is_file() and "__pycache__" not in rel.parts and src.name != ".DS_Store":
            parts = ["." + p.removeprefix(DOT) if p.startswith(DOT) else p for p in rel.parts]
            files.append((src, Path(*parts)))
    return files


def init(dest: Path) -> list[Path]:
    """Write the template into `dest`, a new project's root: the files written, relative to it.
    Exits rather than replace a file that is already there."""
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
