"""Write docs/gap-report.md from the extraction run in OUT_DIR: keal gap-report OUT_DIR.

Every figure comes from run.json's exit codes, the files on disk or the llbc's `has_errors`;
the tool logs are never read. extract.py imports the verdict from here.
"""

import argparse
import contextlib
import json
import re
import signal
import sys
import tomllib
from collections import defaultdict
from enum import StrEnum
from pathlib import Path

from keal import project


class Verdict(StrEnum):
    """Outcome of one target, as printed in the report."""

    CLEAN = "clean"  # Lean emitted, both tools exit 0, no sorry
    TOOL_ERRORS = "tool-errors"  # Lean emitted, no sorry, a tool reported errors
    SORRY = "sorry"  # Lean emitted, some of it `sorry`
    ABORTED = "aborted"  # a tool crashed; its output may be truncated
    NO_LEAN = "no-lean"  # Aeneas produced nothing
    NO_LLBC = "no-llbc"  # Charon produced nothing
    NOT_RUN = "not-run"  # filtered out by --only


# No usable model came out: not synced.
HARD_BLOCKERS = frozenset({Verdict.NO_LLBC, Verdict.NO_LEAN, Verdict.SORRY, Verdict.ABORTED})

VERDICT_HELP = {
    Verdict.CLEAN: "Lean emitted, both tools exit 0, no `sorry`",
    Verdict.TOOL_ERRORS: "Lean emitted, no `sorry`, a tool exited 1 or Charon flagged "
    "errors in the llbc",
    Verdict.SORRY: "Lean emitted, some of it `sorry`",
    Verdict.ABORTED: "a tool crashed (signal or any other non-zero exit)",
    Verdict.NO_LEAN: "Aeneas produced nothing",
    Verdict.NO_LLBC: "Charon produced nothing",
    Verdict.NOT_RUN: "filtered out by --only",
}

# Aeneas exits 1 on errors; Charon exits 0 and sets the llbc's `has_errors`. Any other
# non-zero exit is a crash (Aeneas 2, Charon 101).
ERROR_EXIT = 1

REPORT = "docs/gap-report.md"
POST_PATCH_DIR = "patches/post"

# The project, set by bind(): its root, the Lean library (the lakefile's default target) and
# where a run stages each target's Lean, OUT/MODEL_DIR/<Target>/, also the module path.
ROOT = LIB = MODEL_DIR = None

# Aeneas writes these under OUT/MODEL_DIR/<Target>/; extract.py syncs them.
GENERATED = (
    "Types.lean",
    "Funs.lean",
    "TypesExternal_Template.lean",
    "FunsExternal_Template.lean",
)

RUN_FILE = "run.json"  # extract.py's handover

# Stripped first, so a comment cannot fake a `sorry` or axiom.
LEAN_COMMENT = re.compile(r"/-.*?-/|--[^\n]*", re.DOTALL)
SORRY = re.compile(r"\bsorry\b")
# Unanchored: indented, modified or attributed axioms, and a name wrapped onto the next line.
AXIOM = re.compile(r"(?<![\w.])axiom\s+([^\s:({\[]+)")


def bind():
    """Tie the module to the project around the working directory. Called by each command's
    main(), not at import, so `--help` works outside a project."""
    global ROOT, LIB, MODEL_DIR
    ROOT = project.root()
    LIB = tomllib.loads((ROOT / "lakefile.toml").read_text())["defaultTargets"][0]
    MODEL_DIR = f"{LIB}/Model"


def describe_rc(rc) -> str:
    if rc is None:
        return "not run"
    if rc >= 0:
        return f"exit {rc}"
    try:
        nm = signal.Signals(-rc).name
    except ValueError:
        nm = "unknown"
    hint = " - likely stack overflow" if -rc in (signal.SIGSEGV, signal.SIGBUS) else ""
    return f"killed by {nm}{hint}"


def tool_cell(rc, flagged=False) -> str:
    """`flagged` is the llbc's `has_errors`: True, False, or None when unreadable."""
    if rc is None:
        return "not run"
    if rc not in (0, ERROR_EXIT):
        return describe_rc(rc)
    if rc == ERROR_EXIT or flagged is True:
        return "errors"
    return "errors?" if flagged is None else "ok"


def patch_header(p: Path, key: str) -> str:
    """A patch's one `<key>: ...` line: `Gap:` (what it fixes) or, post-patches, `Targets:`."""
    vals = re.findall(rf"^{key}: (.+)$", p.read_text(), re.MULTILINE)
    if len(vals) != 1:
        sys.exit(f"{p.relative_to(ROOT)}: expected one `{key}:` line, found {len(vals)}")
    return vals[0].strip()


def post_patches() -> list[tuple[str, Path]]:
    """(target, patch) per `Targets:` entry, in patch-name order."""
    return [(t.strip(), p) for p in sorted((ROOT / POST_PATCH_DIR).glob("*.patch"))
            for t in patch_header(p, "Targets").split(",")]


def scan_target(out: Path, target: dict) -> dict:
    name, run = target["name"], target.get("run")
    if not run:  # filtered out: ignore old artefacts
        return {"verdict": Verdict.NOT_RUN, "charon": "not run", "aeneas": "not run",
                "lean_files": [], "n_sorry": 0, "axioms": [], "crashed": [], "patched": [],
                "logs": []}
    llbc, dest = out / f"{name}.llbc", out / MODEL_DIR / name

    lean = sorted(dest.glob("*.lean")) if dest.is_dir() else []
    n_sorry, axioms = 0, set()
    for f in lean:
        code = LEAN_COMMENT.sub("", f.read_text(errors="replace"))
        if not f.name.endswith("External_Template.lean"):
            n_sorry += len(SORRY.findall(code))
        axioms |= {(a, f.name) for a in AXIOM.findall(code)}

    rcs = {"Charon": run["charon_rc"], "Aeneas": run["aeneas_rc"]}
    crashed = [f"{t} {describe_rc(rc)}" for t, rc in rcs.items() if rc not in (None, 0, ERROR_EXIT)]
    errored = [t for t, rc in rcs.items() if rc == ERROR_EXIT]

    # None (unreadable, or the field gone after a Charon upgrade) counts as flagged: fails
    # closed. Broad catch: one bad llbc (a RecursionError, say) must not crash the report.
    llbc_errors = None
    if llbc.exists():
        with contextlib.suppress(Exception):
            flag = json.loads(llbc.read_bytes()).get("has_errors")
            llbc_errors = flag if isinstance(flag, bool) else None

    if not llbc.exists():
        verdict = Verdict.NO_LLBC
    elif not lean:
        verdict = Verdict.NO_LEAN
    elif crashed:  # ahead of the Lean: a truncated model can look complete
        verdict = Verdict.ABORTED
    elif n_sorry:
        verdict = Verdict.SORRY
    elif errored or llbc_errors is not False:
        verdict = Verdict.TOOL_ERRORS
    else:
        verdict = Verdict.CLEAN

    # Without an llbc, any Aeneas log is an earlier run's.
    logs = [out / f"charon-{name}.log"] + ([out / f"aeneas-{name}.log"] if llbc.exists() else [])

    return {
        "verdict": verdict,
        "charon": tool_cell(rcs["Charon"], llbc_errors if llbc.exists() else False),
        "aeneas": tool_cell(rcs["Aeneas"]),
        "lean_files": [f.name for f in lean],
        "n_sorry": n_sorry,
        "axioms": sorted(axioms),
        "crashed": crashed,
        "patched": [r["patch"] for r in target.get("post", [])],
        "logs": [p for p in logs if p.exists()],
    }


def format_target(rec: dict) -> str:
    """One console line; extract.py appends any non-zero exit codes."""
    v = rec["verdict"]
    if v in HARD_BLOCKERS:
        extra = f" ({rec['n_sorry']} sorry)" if rec["n_sorry"] else ""
        return f"FAIL {v}: {VERDICT_HELP[v]}{extra}"
    return f"{v}: {len(rec['lean_files'])} Lean file(s)"


def main(out_dir=None) -> int:
    if out_dir is None:  # run as a command; extract.py passes its own
        ap = argparse.ArgumentParser(
            description=f"Re-render {REPORT} from a finished extraction run: its {RUN_FILE}, "
            "llbcs and generated Lean. The tool logs are not read.")
        ap.add_argument("out_dir", metavar="OUT_DIR",
                        help=f"the run's work dir, holding {RUN_FILE} (keal extract's default: "
                        "extractions)")
        out_dir = ap.parse_args().out_dir
        bind()
    out = Path(out_dir).resolve()
    if not (out / RUN_FILE).exists():
        sys.exit(f"{out}: no {RUN_FILE}: no extraction finished there")

    run = json.loads((out / RUN_FILE).read_text())
    targets = run["targets"]
    recs = {t["name"]: scan_target(out, t) for t in targets}  # targets.toml order

    L = []
    w = L.append
    w("# Translation outcome")
    w("")
    w("Generated by `keal extract` from a run of `targets.toml`.")
    w("Built from exit codes and generated files only; the tool logs are not read.")
    w("For what failed and why, open the logs listed in section 4.")
    w("")
    if run["not_for_commit"]:
        w(f"**Not for commit: {run['not_for_commit']}.** CI checks this file against a full run.")
        w("")

    w("## 1. Run summary")
    w("")
    w("`verdict`: " + "; ".join(f"`{v}` = {h}" for v, h in VERDICT_HELP.items()) + ".")
    w("")
    w("`Charon`, `Aeneas`: `ok` = exit 0; `errors` = exit 1 or Charon's llbc `has_errors`;")
    w("`errors?` = flag unreadable; `not run` = no exit code; otherwise the exit code or signal.")
    w("")
    w("`sorry` and axioms are occurrences detected in the post-patched Lean, comments")
    w("excluded; `sorry` is not counted in `*External_Template.lean`. `Post-patches` is")
    w("the number applied to the target's Lean (listed in section 5).")
    w("")
    w("| Target | Charon | Aeneas | sorry | Axioms | Post-patches | Verdict |")
    w("| --- | --- | --- | ---: | ---: | ---: | --- |")
    for n, r in recs.items():
        w(f"| `{n}` | {r['charon']} | {r['aeneas']} | {r['n_sorry']} | "
          f"{len(r['axioms'])} | {len(r['patched'])} | {r['verdict']} |")
    w("")
    blocked = [n for n, r in recs.items() if r["verdict"] in HARD_BLOCKERS]
    if blocked:
        w("**Hard blockers (no usable model): " + ", ".join(f"`{n}`" for n in blocked) + "**")
        w("")

    w("## 2. Theorem coverage")
    w("")
    w("A theorem is in play only if its target has a usable model and the item it")
    w("names was translated - the second half is not checked here.")
    w("")
    w("| Theorem | Target | Verdict | Item |")
    w("| --- | --- | --- | --- |")
    for t in targets:
        for p in t["proves"]:
            w(f"| {p['theorem']} | `{t['name']}` | {recs[t['name']]['verdict']} | {p['item']} |")
    unmapped = [t["name"] for t in targets if not t["proves"]]
    if unmapped:
        w("")
        w("No `proves` mapping yet: " + ", ".join(f"`{n}`" for n in unmapped) + ".")
    w("")

    w("## 3. Trusted surface")
    w("")
    w("Every `axiom` in the generated Lean: assumed, not proved. Template axioms are")
    w("the external boundary; an axiom in `Funs.lean` or `Types.lean` is worth a look.")
    w("")
    users = defaultdict(set)
    for n, r in recs.items():
        for a, f in r["axioms"]:
            users[(a, f)].add(n)
    with_lean = {n for n, r in recs.items() if r["lean_files"]}

    def names(ns):
        return ", ".join(f"`{n}`" for n in sorted(ns))

    if users:
        w(f"`all` = every target with Lean: {names(with_lean)}.")
        w("")
    for (a, f), ns in sorted(users.items()):
        rest = with_lean - ns  # the shorter side is printed
        by = names(ns) if len(rest) >= len(ns) else "all" + (f" but {names(rest)}" if rest else "")
        w(f"- `{a}` ({f}) - needed by {by}")
    if users:
        w("")
        w(f"**Total: {len(users)} axiom(s).**")
    else:
        w("_None emitted._")
    w("")

    w("## 4. Where to look")
    w("")
    look = [(n, r) for n, r in recs.items() if r["verdict"] not in (Verdict.CLEAN, Verdict.NOT_RUN)]
    for n, r in look:
        logs = ", ".join(f"`{p.name}`" for p in r["logs"]) or "no log"
        why = "; ".join([r["verdict"], *r["crashed"]])
        w(f"- `{n}` ({why}): {logs}")
    if not look:
        w("_Nothing: every target that ran is clean._")
    w("")

    w("## 5. Patches")
    w("")
    w("Pre-patches change the source before Charon. Post-patches change the generated")
    w("Lean before it is scanned.")
    w("")
    for r in run["pre"]:
        w(f"- pre `{r['repo']}`: `{r['patch']}` fixes {r['gap']}")
    by_patch = defaultdict(list)
    for t in targets:
        for r in t.get("post", []):
            by_patch[(r["patch"], r["gap"])].append(f"`{t['name']}`")
    for (patch, gap), ns in by_patch.items():
        w(f"- post {', '.join(ns)}: `{patch}` patches `{gap}`")
    # extract.py applies a post-patch only when its target runs: report the rest.
    applied = {(t["name"], r["patch"]) for t in targets for r in t.get("post", [])}
    inert = [(t, p) for t, p in post_patches() if (t, p.name) not in applied]
    for t, p in inert:
        v = recs.get(t, {}).get("verdict", "no such target")
        w(f"- post `{t}`: `{p.name}` **not applied** - target is `{v}`")
    if not (run["pre"] or by_patch or inert):
        w("_None._")
    w("")

    (ROOT / REPORT).parent.mkdir(exist_ok=True)
    (ROOT / REPORT).write_text("\n".join(L) + "\n")
    print(
        f"==> report written to {REPORT}: {len(recs)} target(s), "
        f"{len(users)} axiom(s), {len(blocked)} hard blocker(s)"
        + (f", {len(inert)} post-patch(es) NOT APPLIED" if inert else "")
        + (f"; not for commit: {run['not_for_commit']}" if run["not_for_commit"] else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
