"""keal gap-report OUT_DIR: write docs/gap-report.md from the run in OUT_DIR and the
`*External.lean` fills. The tool logs are not read."""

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
    """A target's outcome."""

    CLEAN = "clean"  # Lean emitted, both tools exit 0, no sorry
    TOOL_ERRORS = "tool-errors"  # Lean emitted, no sorry, a tool reported errors
    LEAN_ERRORS = "lean-errors"  # Lean synced, `lake build` rejects it
    SORRY = "sorry"  # Lean emitted, some of it `sorry`
    ABORTED = "aborted"  # a tool crashed; its output may be truncated
    NO_LEAN = "no-lean"  # Aeneas produced nothing
    NO_LLBC = "no-llbc"  # Charon produced nothing
    NOT_RUN = "not-run"  # filtered out by --only


# No usable model: not synced.
HARD_BLOCKERS = frozenset({Verdict.NO_LLBC, Verdict.NO_LEAN, Verdict.SORRY, Verdict.ABORTED})

VERDICT_HELP = {
    Verdict.CLEAN: "Lean emitted, both tools exit 0, no `sorry`",
    Verdict.TOOL_ERRORS: "Lean emitted, no `sorry`, a tool exited 1 or Charon flagged "
    "errors in the llbc",
    Verdict.LEAN_ERRORS: "Lean synced, no `sorry`, `lake build` rejects it (checked once "
    "`keal setup lean` has fetched Mathlib)",
    Verdict.SORRY: "Lean emitted, some of it `sorry`",
    Verdict.ABORTED: "a tool crashed (signal or any other non-zero exit)",
    Verdict.NO_LEAN: "Aeneas produced nothing",
    Verdict.NO_LLBC: "Charon produced nothing",
    Verdict.NOT_RUN: "filtered out by --only",
}

# Any other non-zero exit is a crash. Charon flags errors in the llbc instead.
ERROR_EXIT = 1

REPORT = "docs/gap-report.md"
POST_PATCH_DIR = "patches/post"

# Set by bind().
ROOT = LIB = MODEL_DIR = None

# Aeneas's output, synced by extract.py.
GENERATED = (
    "Types.lean",
    "Funs.lean",
    "TypesExternal_Template.lean",
    "FunsExternal_Template.lean",
)

RUN_FILE = "run.json"

# Stripped first, so a comment cannot fake a `sorry` or axiom.
LEAN_COMMENT = re.compile(r"/-.*?-/|--[^\n]*", re.DOTALL)
SORRY = re.compile(r"\bsorry\b")
AXIOM = re.compile(r"(?<![\w.])axiom\s+([^\s:({\[]+)")
DEFINED = re.compile(
    r"(?<![\w.])(?:def|abbrev|opaque|structure|inductive|class|theorem)\s+([^\s:({\[]+)")
# A gap per fill: defined there, kept as an axiom, or neither (lake build then fails).
FILLED, TRUSTED, MISSING = "filled", "trusted", "missing"


def declares(names: set, name: str) -> bool:
    """Whether `names` has `name`, maybe declared inside its namespace."""
    return any(name == n or name.endswith("." + n) for n in names)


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


def bind():
    """Bind this module to the project around the working directory."""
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
    """A patch's `<key>: ...` line."""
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
    if not run:  # filtered out
        return {"verdict": Verdict.NOT_RUN, "charon": "not run", "aeneas": "not run",
                "lean_files": [], "n_sorry": 0, "gaps": [], "axioms": [], "crashed": [],
                "patched": [],
                "logs": []}
    llbc, dest = out / f"{name}.llbc", out / MODEL_DIR / name

    lean = sorted(dest.glob("*.lean")) if dest.is_dir() else []
    # Gaps: the template's axioms. Axioms: what the model assumes, its fills' and any generated.
    n_sorry, gaps, axioms = 0, set(), set()
    for f in lean:
        text = f.read_text(errors="replace")
        code = LEAN_COMMENT.sub("", text)
        if not f.name.endswith("External_Template.lean"):
            n_sorry += len(SORRY.findall(code))
            axioms |= {(a, f.name) for a in AXIOM.findall(code)}
            continue
        # The fill in libs/, else the one `keal extract` starts it as.
        fill = ROOT / target["dest"] / f.name.replace("_Template", "")
        fill_code = LEAN_COMMENT.sub(
            "", fill.read_text(errors="replace") if fill.is_file() else known_fills(text))
        kept, defined = set(AXIOM.findall(fill_code)), set(DEFINED.findall(fill_code))
        axioms |= {(a, fill.name) for a in kept}
        gaps |= {(a, f.name, TRUSTED if declares(kept, a) else FILLED if declares(defined, a)
                  else MISSING) for a in AXIOM.findall(code)}

    rcs = {"Charon": run["charon_rc"], "Aeneas": run["aeneas_rc"]}
    crashed = [f"{t} {describe_rc(rc)}" for t, rc in rcs.items() if rc not in (None, 0, ERROR_EXIT)]
    errored = [t for t, rc in rcs.items() if rc == ERROR_EXIT]

    # Unreadable counts as flagged.
    llbc_errors = None
    if llbc.exists():
        with contextlib.suppress(Exception):
            flag = json.loads(llbc.read_bytes()).get("has_errors")
            llbc_errors = flag if isinstance(flag, bool) else None

    if not llbc.exists():
        verdict = Verdict.NO_LLBC
    elif not lean:
        verdict = Verdict.NO_LEAN
    elif crashed:  # a truncated model can look complete
        verdict = Verdict.ABORTED
    elif n_sorry:
        verdict = Verdict.SORRY
    elif run.get("lake_rc"):
        verdict = Verdict.LEAN_ERRORS
    elif errored or llbc_errors is not False:
        verdict = Verdict.TOOL_ERRORS
    else:
        verdict = Verdict.CLEAN

    logs = ([out / f"charon-{name}.log"] + ([out / f"aeneas-{name}.log"] if llbc.exists() else [])
            + ([out / f"lake-{name}.log"] if run.get("lake_rc") is not None else []))

    return {
        "verdict": verdict,
        "charon": tool_cell(rcs["Charon"], llbc_errors if llbc.exists() else False),
        "aeneas": tool_cell(rcs["Aeneas"]),
        "lean_files": [f.name for f in lean],
        "n_sorry": n_sorry,
        "gaps": sorted(gaps),
        "axioms": sorted(axioms),
        "crashed": crashed,
        "patched": [r["patch"] for r in target.get("post", [])],
        "logs": [p for p in logs if p.exists()],
    }


def format_target(rec: dict) -> str:
    """One console line."""
    v = rec["verdict"]
    if v in HARD_BLOCKERS:
        extra = f" ({rec['n_sorry']} sorry)" if rec["n_sorry"] else ""
        return f"FAIL {v}: {VERDICT_HELP[v]}{extra}"
    return f"{v}: {len(rec['lean_files'])} Lean file(s)"


def main(out_dir=None) -> int:
    if out_dir is None:
        ap = argparse.ArgumentParser(
            description=f"Re-render {REPORT} from a finished extraction run: its {RUN_FILE}, "
            "llbcs and generated Lean, and the `*External.lean` fills. The tool logs are not "
            "read.")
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
    recs = {t["name"]: scan_target(out, t) for t in targets}
    for r in recs.values():
        r["n_filled"] = sum(state == FILLED for _, _, state in r["gaps"])

    L = []
    w = L.append
    w("# Translation outcome")
    w("")
    w("Generated by `keal extract` from a run of `targets.toml`.")
    w("Built from exit codes, the generated files and the `*External.lean` fills;")
    w("the tool logs are not read.")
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
    w("`sorry` counts occurrences in the post-patched Lean but `*External_Template.lean`,")
    w("comments excluded. `Axioms` counts those left in the model's fills and generated Lean,")
    w("`Gaps filled` the template axioms its fills define (section 3). `Post-patches` is the")
    w("number applied to the target's Lean (listed in section 5).")
    w("")
    w("| Target | Charon | Aeneas | sorry | Axioms | Gaps filled | Post-patches | Verdict |")
    w("| --- | --- | --- | ---: | ---: | ---: | ---: | --- |")
    for n, r in recs.items():
        w(f"| `{n}` | {r['charon']} | {r['aeneas']} | {r['n_sorry']} | {len(r['axioms'])} | "
          f"{r['n_filled']}/{len(r['gaps'])} | {len(r['patched'])} | {r['verdict']} |")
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
    w("Every `axiom` left in a target's `*External.lean` fills, and any in its generated Lean,")
    w("which is worth a look. A target with no fill yet counts the one `keal extract` starts:")
    w("the template, the known fills in. A fill's definitions can rest on axioms elsewhere in")
    w("`libs/`: `#print axioms` of a theorem is all it assumes.")
    w("")
    users, gaps = defaultdict(set), defaultdict(lambda: defaultdict(set))
    for n, r in recs.items():
        for a, f in r["axioms"]:
            users[(a, f)].add(n)
        for a, f, state in r["gaps"]:
            gaps[(a, f)][state].add(n)
    with_lean = {n for n, r in recs.items() if r["lean_files"]}

    def names(ns):
        rest = with_lean - ns
        if len(rest) < len(ns):
            return "all" + (f" but {names(rest)}" if rest else "")
        return ", ".join(f"`{n}`" for n in sorted(ns))

    if users or gaps:
        w(f"`all` = every target with Lean: {', '.join(f'`{n}`' for n in sorted(with_lean))}.")
        w("")
    for (a, f), ns in sorted(users.items()):
        w(f"- `{a}` ({f}) - needed by {names(ns)}")
    if users:
        w("")
        w(f"**Total: {len(users)} axiom(s).**")
    else:
        w("_None in the fills or the generated Lean._")
    w("")
    w("Gaps: the `axiom`s of `*External_Template.lean`, what Aeneas left outside the model.")
    w("A fill closes one with a definition (the `extract-post` skill), or keeps it, trusted;")
    w("`missing`: the fill has neither, and `lake build` fails.")
    w("")
    for (a, f), by in sorted(gaps.items()):
        how = [f"{k} for {names(by[k])}" for k in (FILLED, TRUSTED, MISSING) if by[k]]
        w(f"- `{a}` ({f}) - {'; '.join(how)}")
    n_filled = sum(not by[TRUSTED] and not by[MISSING] for by in gaps.values())
    w("")
    w(f"**{len(gaps)} gap(s), {n_filled} filled for all.**" if gaps else "_No gap._")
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
    # Post-patches whose target did not run.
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
        f"{len(users)} axiom(s), {n_filled}/{len(gaps)} gap(s) filled, "
        f"{len(blocked)} hard blocker(s)"
        + (f", {len(inert)} post-patch(es) NOT APPLIED" if inert else "")
        + (f"; not for commit: {run['not_for_commit']}" if run["not_for_commit"] else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
