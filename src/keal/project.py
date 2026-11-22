"""
The project a command works on: the nearest directory at or above the working one that holds
targets.toml and repos.lock. The package holds no project state of its own, so one installed
`keal` serves every project. A new project starts as a copy of template/ (init).
"""

import os
import shutil
import sys
from pathlib import Path

# Both files make a directory a Keal project.
MARKERS = ("targets.toml", "repos.lock")
# The packaged shell scripts, run with bash: an installed file need not be executable.
SH = Path(__file__).resolve().parent / "sh"
# A new project's files. A path component `dot-x` there is `.x` in the project: packaging
# tools skip dot-files, and a real .gitignore or .github/ would act on this repo.
TEMPLATE = Path(__file__).resolve().parent / "template"
DOT = "dot-"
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
    for link, to in LINKS.items():
        os.symlink(to, dest / link)
    return [rel for _, rel in files] + [Path(link) for link in LINKS]
