"""
keal bootstrap: start a Keal project for a Rust repo, once, with one target.

    keal bootstrap URL [--ref REF] [--crate DIR] [--target PATH...] [--name NAME] [--lib NAME]

Run it in an empty directory outside any git repo. Writes the project template, makes it a
git repo, pins URL at REF in repos.lock, builds the toolchain if needed, picks a target,
extracts it and commits the project. Next: `keal setup lean`.

Without --target, the candidates are the crate's free, non-generic, `unsafe`-free `pub fn`s,
simplest first. Up to 10 are extracted; the first clean one with no axioms wins, else the clean
one with the fewest. `keal bootstrap URL --target A B` makes one target of A and B, named
after A, or --name: each a path, `crate::module::function`, or `crate::module::Type::method`
for a method. It stays even if blocked, its gaps in the report; any other failure leaves the
template and the pin, for a rerun.
"""

import argparse
import contextlib
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from datetime import date
from pathlib import Path

from keal import extract, gap_report, project

# Set by bind().
ROOT = LOCK = TARGETS = LAKEFILE = MANIFEST = None
# The template's Lake package name.
PACKAGE = "verification"
TOOLCHAIN = {"aeneas", "charon"}
TRIES = 10
TRIALS = None  # set by bind()

ROOT_LEAN = "-- The `{lib}` root; lakefile.toml says why it imports no `Model/` module.\n"
# Set by bind(); `{{key}}` placeholders.
README, PLACEHOLDER = None, re.compile(r"\{\{(\w+)\}\}")


def bind():
    """Bind this module and extract to the project around the working directory."""
    global ROOT, LOCK, TARGETS, LAKEFILE, MANIFEST, TRIALS, README
    extract.bind()
    ROOT = extract.ROOT
    LOCK, TARGETS = ROOT / "repos.lock", ROOT / extract.TARGETS_FILE
    LAKEFILE, MANIFEST = ROOT / "lakefile.toml", ROOT / "lake-manifest.json"
    TRIALS = ROOT / "extractions/bootstrap"
    README = ROOT / "README.md"


def camel(s: str) -> str:
    """`ed25519-compact` -> `Ed25519Compact`: a Lean module component."""
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[-_]+", s))


def run(*cmd, **kw) -> str | None:
    """Run `cmd` in the tools' environment and return its stdout; exit if it fails."""
    cmd = [str(c) for c in cmd]
    kw = {"env": extract.build_env(), "stdout": subprocess.PIPE} | kw
    p = subprocess.run(cmd, text=True, **kw)
    if p.returncode:
        sys.exit(f"failed (exit {p.returncode}): {' '.join(cmd)}")
    return p.stdout


# --- the Rust source, as text ---------------------------------------------

# Comments and literals, blanked so only code is scanned. Block comments nest: blanked()
# finds their end.
NOISE = re.compile(r"""//[^\n]*|/\*|r(#*)".*?"\1"""
                   r"""|b?"(?:\\.|[^"\\])*"|b?'(?:\\.[^']*|[^'\\])'""", re.S)
BLOCK = re.compile(r"/\*|\*/")
UNSAFE = re.compile(r"\bunsafe\b")
ATTR = re.compile(r"#\[[^\]]*\]")
CFG = re.compile(r"#\[\s*cfg\s*\((.*)\)\s*\]", re.S)
FEATURE = re.compile(r'\bfeature\s*=\s*"([^"]*)"')
PRIMITIVE = {"bool", "char", "str", "mut", "f32", "f64",
             *(f"{s}{n}" for s in "ui" for n in ("8", "16", "32", "64", "128", "size"))}


def blanked(path: Path) -> str:
    text, out, i = path.read_text(), [], 0
    while m := NOISE.search(text, i):
        end, depth = m.end(), int(m[0] == "/*")
        while depth and (b := BLOCK.search(text, end)):
            end, depth = b.end(), depth + (1 if b[0] == "/*" else -1)
        end = len(text) if depth else end  # unterminated
        out += [text[i:m.start()], re.sub(r"[^\n]", " ", text[m.start():end])]
        i = end
    return "".join(out) + text[i:]


def spelled(code: str, raw: str) -> list[str]:
    """The attributes in `code`, a blanked span, as `raw` spells them."""
    return [raw[a.start():a.end()] for a in ATTR.finditer(code)]


def functions(path: Path) -> list[dict]:
    """Each `fn` with a body in `path`."""
    code, raw = blanked(path), path.read_text()
    fns = []
    for m in re.finditer(r"\bfn\s+(\w+)", code):
        depth, open_ = 0, None
        for open_ in re.compile(r"[][(){};]").finditer(code, m.end()):
            depth += (open_[0] in "([") - (open_[0] in ")]")
            if not depth and open_[0] in "{;":
                break  # the signature's end
        if not open_ or open_[0] != "{":
            continue  # no body
        depth, end = 0, len(code)
        for b in re.compile(r"[{}]").finditer(code, open_.start()):
            depth += 1 if b[0] == "{" else -1
            if not depth:
                end = b.end()
                break
        start = max(code.rfind(c, 0, m.start()) for c in ";{}") + 1
        fns.append({
            "name": m[1],
            "depth": code.count("{", 0, start) - code.count("}", 0, start),
            "prefix": code[start:m.start()],
            "attrs": spelled(code[start:m.start()], raw[start:m.start()]),
            "sig": code[m.start():open_.start()],
            "body": code[open_.start():end],
        })
    return fns


# --- cfg: True, False, or None when the features do not settle it ---------


def all3(vals: list) -> bool | None:
    return False if False in vals else None if None in vals else True


def any3(vals: list) -> bool | None:
    return True if True in vals else None if None in vals else False


def predicate(toks: list[str], on: set[str]) -> bool | None:
    """Consume and evaluate the cfg predicate at the front of `toks`."""
    name = toks.pop(0)
    if toks and toks[0] == "=":
        value = toks[1].strip('"')
        del toks[:2]
        return value in on if name == "feature" else None
    if not toks or toks[0] != "(":
        return False if name == "test" else None
    toks.pop(0)
    args = []
    while toks[0] != ")":
        args.append(predicate(toks, on))
        if toks[0] == ",":
            toks.pop(0)
    toks.pop(0)
    if name == "not":
        return None if args[0] is None else not args[0]
    return all3(args) if name == "all" else any3(args) if name == "any" else None


def cfg(attrs: list[str], on: set[str]) -> bool | None:
    """Whether every `#[cfg(...)]` among `attrs` holds with the features `on`."""
    vals = []
    for a in attrs:
        if m := CFG.fullmatch(a):
            try:
                vals.append(predicate(re.findall(r'\w+|"[^"]*"|[(),=]', m[1]), on))
            except IndexError:  # malformed
                vals.append(None)
    return all3(vals)


def enabled(manifest: dict, features: list[str]) -> set[str]:
    """`features`, `default`, and every feature they enable."""
    table, on, todo = manifest.get("features", {}), set(), ["default", *features]
    while todo:
        if (f := todo.pop()) not in on:
            on.add(f)
            todo += [e.split("/")[0] for e in table.get(f, [])
                     if not e.startswith("dep:") and "?/" not in e]
    return on


def mod_cfg(src: Path, parts: list[str], on: set[str]) -> tuple[bool | None, list[str]]:
    """Whether module `parts` and its parents are compiled in, and their `mod` attributes."""
    vals, attrs = [], []
    for i, name in enumerate(parts):
        up = src.joinpath(*parts[:i])
        decl = re.compile(rf"((?:#\[[^\]]*\]\s*)*)(?:pub(?:\([^)]*\))?\s+)?mod\s+{name}\s*;")
        decls = []
        for f in [up / "mod.rs", up.with_suffix(".rs")] if i else [src / "lib.rs", src / "main.rs"]:
            if f.is_file():
                code, raw = blanked(f), f.read_text()
                decls += [spelled(m[1], raw[m.start(1):m.end(1)]) for m in decl.finditer(code)]
        if decls:
            vals.append(any3([cfg(d, on) for d in decls]))
            attrs += [a for d in decls for a in d]
    return all3(vals), attrs


def candidates(crate: Path, on: set[str]) -> tuple[list[str], Counter]:
    """The candidate paths, simplest first, and per disabled feature how many it would add."""
    src, ranked, off = crate / "src", [], Counter()
    for path in sorted(src.rglob("*.rs")):
        parts = list(path.relative_to(src).with_suffix("").parts)
        if parts[0] == "bin":
            continue
        if parts[-1] == "mod" or parts in (["lib"], ["main"]):
            parts.pop()
        outer, outer_attrs = mod_cfg(src, parts, on)
        for f in functions(path):
            quals = ATTR.sub("", f["prefix"]).split()
            if (f["depth"] or quals not in (["pub"], ["pub", "const"])
                    or UNSAFE.search(f["prefix"] + f["sig"] + f["body"])
                    or any("test" in a for a in ATTR.findall(f["prefix"]) if not CFG.fullmatch(a))
                    or re.match(r"fn\s+\w+\s*<", f["sig"])
                    or re.search(r"\b(impl|dyn)\b|\*\s*(const|mut)\b", f["sig"])):
                continue
            value = all3([outer, cfg(f["attrs"], on)])
            if value is False:  # compiled out
                more = on | {n for a in outer_attrs + f["attrs"] for n in FEATURE.findall(a)}
                if all3([mod_cfg(src, parts, more)[0], cfg(f["attrs"], more)]) is not False:
                    off.update(more - on)
                continue
            # Rank: settled cfg, then fewer named types in the signature, then a shorter body.
            types = re.sub(r"\bfn\s+\w+|'\w+|\b\w+\s*:(?!:)", " ", f["sig"])
            score = (value is None,
                     len(set(re.findall(r"[A-Za-z_]\w*", types)) - PRIMITIVE),
                     len("".join(f["body"].split())))
            ranked.append((score, "::".join(["crate", *parts, f["name"]])))
    return [p for _, p in sorted(ranked)], off


def unsafe_items(llbc: Path, ws: Path) -> list[str]:
    """Translated crate functions with `unsafe` in their span, as file:line."""
    tc = json.loads(llbc.read_bytes())["translated"]
    files = {f["id"]: f["name"].get("Local") for f in tc["files"]}
    lines, hits = {}, []
    for d in filter(None, tc["fun_decls"]):
        if not d["item_meta"]["is_local"]:
            continue
        span = next(iter(d["item_meta"]["span"].values()))["data"]
        name, beg, end = files.get(span["file_id"]), span["beg"]["line"], span["end"]["line"]
        if name not in lines:
            p = ws / name if name else None
            lines[name] = blanked(p).splitlines() if p and p.is_file() else None
        if lines[name] is None or UNSAFE.search("\n".join(lines[name][beg - 1:end])):
            hits.append(f"{name}:{beg}")
    return hits


# --- the steps ------------------------------------------------------------


def resolve(url: str, ref: str) -> str:
    """REF's commit."""
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return ref
    refs = [ln.split("\t") for ln in run("git", "ls-remote", url, ref).splitlines()]
    shas = [s for s, r in refs if r.endswith("^{}")] or [s for s, _ in refs]
    if not shas:
        sys.exit(f"{url}: no ref {ref!r}")
    return shas[0]


def members(ws: Path, manifest: dict) -> list[str]:
    """A cargo workspace's member crates, globs expanded and `exclude` dropped, relative to ws."""
    table = manifest.get("workspace", {})
    exclude = {(ws / e).resolve() for e in table.get("exclude", [])}
    found = []
    for pattern in table.get("members", []):
        for d in sorted(ws.glob(pattern)) if any(c in pattern for c in "*?[") else [ws / pattern]:
            rel = d.relative_to(ws).as_posix()
            if (d / "Cargo.toml").is_file() and d.resolve() not in exclude and rel not in found:
                found.append(rel)
    return found


def pin_lockfile(name: str, repo: Path, crate: Path) -> Path:
    """Add a missing Cargo.lock as a pre-patch. Returns the cargo workspace root."""
    manifest = run("cargo", "locate-project", "--workspace", "--message-format", "plain",
                   cwd=crate)
    ws = Path(manifest.strip()).parent
    rel = (ws / "Cargo.lock").resolve().relative_to(repo.resolve()).as_posix()
    if run("git", "-C", repo, "ls-files", "--", rel):
        return ws
    run("cargo", "generate-lockfile", cwd=crate)
    run("git", "-C", repo, "add", "-f", rel)
    patch = ROOT / extract.PRE_PATCH_DIR / name / "00-cargo-lock.patch"
    patch.parent.mkdir(parents=True, exist_ok=True)
    diff = run("git", "-C", repo, "diff", "--cached", "--no-ext-diff", "--no-color",
               "--src-prefix=a/", "--dst-prefix=b/", "--", rel)
    patch.write_text(f"Gap: the missing Cargo.lock, which `cargo --locked` needs (bootstrap.py, "
                     f"{date.today()})\n\n{diff}")
    run(*project.sh("fetch.sh", "repos"), stdout=None)
    return ws


def git_top(here: Path) -> Path | None:
    """The root of the git work tree `here` is in, if any."""
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here, capture_output=True,
                       text=True)
    return None if p.returncode else Path(p.stdout.strip()).resolve()


def start_project() -> None:
    """Make the working directory a Keal project, unless it is one (a rerun)."""
    here, found = Path.cwd().resolve(), project.find_root()
    if found == here:
        return
    if found:
        sys.exit(f"inside the Keal project at {found}: a new project starts in an empty "
                 f"directory outside it")
    top = git_top(here)
    # A directory the repo ignores is outside it, as keal's own scratch/ is.
    if top and top != here and not subprocess.run(["git", "check-ignore", "-q", here],
                                                  cwd=top).returncode:
        top = None
    if top and top != here:
        sys.exit(f"inside the git repo at {top}: start the project in an empty directory "
                 f"outside it")
    print(f"==> new Keal project in {here}")
    project.init(here)
    if not top:
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
        print("    git init, on main: CI runs on its pushes")


def try_targets(paths: list[str], write, ws: Path):
    """The best clean candidate as (axioms, name, path), or None."""
    TRIALS.mkdir(parents=True, exist_ok=True)
    env, best = extract.build_env(), None
    for path in paths[:TRIES]:
        name = camel(path.rsplit("::", 1)[-1])
        if not extract.MODULE_NAME.fullmatch(name):
            continue
        write(name, [path])
        t = extract.parse_targets()["targets"][0]
        t["run"], _ = extract.extract_one(t, TRIALS, [str(extract.AENEAS)], env)
        rec = gap_report.scan_target(TRIALS, t)
        clean = rec["verdict"] == gap_report.Verdict.CLEAN
        unsafe = unsafe_items(TRIALS / f"{name}.llbc", ws) if clean else []
        print(f"    {path}: {rec['verdict']}, {len(rec['axioms'])} axiom(s)"
              + (f", unsafe at {', '.join(unsafe)}" if unsafe else ""))
        if clean and not unsafe and (best is None or len(rec["axioms"]) < best[0]):
            best = (len(rec["axioms"]), name, path)
            if not best[0]:
                break
    return best


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 2)[-1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", help="git URL, or OWNER/REPO on GitHub")
    ap.add_argument("--ref", help="branch, tag or commit to pin (default: HEAD)")
    ap.add_argument("--crate", default=".", help="the crate's directory in the repo (default: .)")
    ap.add_argument("--target", action="extend", nargs="+", metavar="PATH",
                    help="the items to extract, e.g. crate::module::function or "
                         "crate::module::Type::method")
    ap.add_argument("--name", help="the target's name (default: its first item's, in CamelCase)")
    ap.add_argument("--lib", help="the Lean library name (default: the crate's, in CamelCase)")
    args = ap.parse_args()
    if args.name and not extract.MODULE_NAME.fullmatch(args.name):
        sys.exit(f"--name: {args.name!r} is not a Lean module name, [A-Z][A-Za-z0-9]*")
    start_project()
    bind()

    url = args.url
    if re.fullmatch(r"[\w.-]+/[\w.-]+", url):
        url = f"https://github.com/{url}"
    name = url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
    bare = TARGETS.read_text()
    bare_lake = {f: f.read_text() for f in (LAKEFILE, MANIFEST)}
    if tomllib.loads(bare).get("target") or extract.lock_names() - TOOLCHAIN - {name}:
        sys.exit("already bootstrapped: a new project starts in an empty directory")
    if name in TOOLCHAIN:
        sys.exit(f"{name!r} is a toolchain repo")

    print(f"==> pin {url}")
    rows = [ln.split() for ln in LOCK.read_text().splitlines()
            if ln.strip() and not ln.startswith("#")]
    pin = next((r[1:] for r in rows if r[0] == name), None)  # from a failed run
    if pin is None:
        pin = [url, resolve(url, args.ref or "HEAD")]
        with LOCK.open("a") as fh:
            fh.write(f"{name:<19} {url:<52} {pin[1]}\n")
    elif pin[0] != url or (args.ref and resolve(url, args.ref) != pin[1]):
        sys.exit(f"an earlier run pinned {pin[0]} @ {pin[1]}: git checkout repos.lock && "
                 f"rm -rf vendor/{name} patches/pre/{name}, then re-run")
    else:
        print(f"    kept from an earlier run: {pin[1]}")
    run(*project.sh("fetch.sh", "repos"), stdout=None)
    repo = ROOT / "vendor" / name
    crate, shown = repo / args.crate, Path("vendor", name, args.crate).as_posix()
    if not (crate / "Cargo.toml").is_file():
        sys.exit(f"{shown}: no Cargo.toml: pass --crate, the crate's directory")
    manifest = tomllib.loads((crate / "Cargo.toml").read_text())
    if "package" not in manifest:
        found = [Path(args.crate, m).as_posix() for m in members(crate, manifest)]
        if not found:
            sys.exit(f"{shown}: a workspace with no member crates: pass --crate, the crate's "
                     f"directory")
        sys.exit(f"{shown}: a workspace: re-run here with --crate, one of: {', '.join(found)}\n"
                 f"    e.g. keal bootstrap {args.url} --crate {found[0]}")
    lib = args.lib or camel(manifest["package"]["name"])
    if not extract.MODULE_NAME.fullmatch(lib):
        sys.exit(f"library name {lib!r} must match [A-Z][A-Za-z0-9]*: pass --lib")
    ws = pin_lockfile(name, repo, crate)

    print("==> build the toolchain if missing or stale")
    run(*project.sh("setup.sh", "toolchain"), stdout=None)

    keys = f'repo = "{name}"\ncrate = "{args.crate}"\n'
    head = bare.replace("[defaults]\n", "[defaults]\n" + keys, 1)

    def write(target: str, paths: list[str]):
        items = ", ".join(f'"{p}"' for p in paths)
        TARGETS.write_text(head + f'\n[[target]]\nname = "{target}"\nstart_from = [{items}]\n')

    # Until a model is in, any exit restores the template files, so a rerun can start over.
    try:
        if args.target:
            paths = args.target
            target = args.name or camel(paths[0].rsplit("::", 1)[-1])
            if not extract.MODULE_NAME.fullmatch(target):
                sys.exit(f"--target: {target!r} is not a Lean module name, "
                         f"[A-Z][A-Za-z0-9]*: pass --name")
        else:
            on = enabled(manifest, extract.parse_targets()["features"])
            paths, off = candidates(crate, on)
            print(f"==> pick a target: {len(paths)} candidate(s)"
                  + (f", up to {TRIES} tried" if paths else ""))
            if off:
                print("    not tried, behind features not enabled: "
                      + ", ".join(f"{n} ({k})" for n, k in sorted(off.items()))
                      + "; targets.toml `features` enables them")
            if not paths:
                sys.exit(f"{shown}: no free, non-generic, `unsafe`-free `pub fn` to try: re-run "
                         f"here with --target, e.g. --target crate::module::function")
            best = try_targets(paths, write, ws)
            if not best:
                sys.exit(f"no candidate extracted clean and unsafe-free: pass --target "
                         f"(logs in {TRIALS.relative_to(ROOT)}/)")
            _, target, path = best
            target, paths = args.name or target, [path]
        path = ", ".join(paths)
        write(target, paths)

        print(f"==> library {lib}, target {target} = {path}")
        package = re.sub(r"[^A-Za-z0-9_-]", "-", name) + f"-{PACKAGE}"
        LAKEFILE.write_text(LAKEFILE.read_text().replace(f'"{gap_report.LIB}', f'"{lib}')
                            .replace(f'name = "{PACKAGE}"', f'name = "{package}"', 1))
        # The manifest holds a Lean Name: `-` needs «», as Lake writes it.
        MANIFEST.write_text(MANIFEST.read_text().replace(f'"name": "{PACKAGE}"',
                                                         f'"name": "«{package}»"', 1))
        (ROOT / "libs").mkdir(exist_ok=True)
        (ROOT / "libs" / f"{lib}.lean").write_text(ROOT_LEAN.format(lib=lib))
        run(sys.executable, "-m", "keal", "extract", stdout=None)
        model = ROOT / "libs" / lib / "Model" / target
        # A target --target names stays, blocked or not: its gaps are the project's first work.
        if not model.is_dir() and not args.target:
            sys.exit(f"{path}: no model, see {gap_report.REPORT}")
    except BaseException as e:
        TARGETS.write_text(bare)
        for f, text in bare_lake.items():
            f.write_text(text)
        for f in (ROOT / "libs" / f"{lib}.lean", ROOT / gap_report.REPORT):
            f.unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # unless not empty
                f.parent.rmdir()
        logs = ", logs in extractions/" if (ROOT / "extractions").is_dir() else ""
        note = ("not bootstrapped: the project is back to the template, the pin kept for a "
                f"rerun{logs}")
        if isinstance(e, SystemExit) and isinstance(e.code, str):
            raise SystemExit(f"{e.code}\n{note}") from None
        print(note, file=sys.stderr)
        raise
    blocked = not model.is_dir()
    if blocked:  # lakefile's `<Lib>.*` glob needs the directory, in a clone too
        (ROOT / "libs" / lib).mkdir(exist_ok=True)
        (ROOT / "libs" / lib / ".gitkeep").touch()
    # The report's verdict: `lake build` can still reject a synced model.
    bind()  # the lakefile now names `lib`, and the staged model is under it
    out = ROOT / "extractions"
    run_target = json.loads((out / gap_report.RUN_FILE).read_text())["targets"][0]
    verdict = gap_report.scan_target(out, run_target)["verdict"]
    clean = verdict == gap_report.Verdict.CLEAN
    why = ("what `--target` named" + ("" if clean else ", not clean yet: see step 2")
           if args.target else "a smoke test: the simplest item that extracts clean")
    fields = {"name": name, "url": url, "crate": manifest["package"]["name"], "lib": lib,
              "target": target, "path": path, "pin": pin[1][:12], "why": why}
    README.write_text(PLACEHOLDER.sub(lambda m: fields[m[1]], README.read_text()))

    message = f"Bootstrap {name} at {pin[1][:12]}"
    print(f"==> commit: {message}")
    run("git", "add", "-A", cwd=ROOT)
    if subprocess.run(["git", "commit", "-q", "-m", message], cwd=ROOT).returncode:
        sys.exit("bootstrapped, but not committed: git add -A && git commit, then keal setup lean")

    where = (f"{target} blocked, no model yet: its gaps in" if blocked
             else f"model in libs/{lib}/Model/{target}/, report in" if clean
             else f"model in libs/{lib}/Model/{target}/, {verdict}: its gaps in")
    print(f"\n==> connected {name}: {where} {gap_report.REPORT}\n    next: keal setup lean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
