"""
keal bootstrap: start a Keal project for a Rust repo, once, with one target.

    keal bootstrap URL [--ref REF] [--crate DIR] [--target PATH] [--lib NAME]

Run it in an empty directory, the new project's root, outside any git repo: a project is a
repo of its own. Writes Keal's project template there (project.init) and makes it a git repo,
pins URL at REF in repos.lock (a missing Cargo.lock becomes a pre-patch), builds the toolchain
if missing or stale, picks the target, names the Lean library, runs keal extract, fills the
README's placeholders, then commits the project. The Lean build is the next step, `keal setup
lean`: the Mathlib cache, then `lake build`.

The target, unless --target names one (taken as given): a free, non-generic, `unsafe`-free
`pub fn` from the crate's src/ that targets.toml's `features` compile in, simplest signature
and shortest body first. Up to 10 are
extracted in turn until one is clean with no `unsafe` in any crate function Charon translated;
the first with no axioms (no external dependency) wins, else the one with fewest.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from datetime import date
from pathlib import Path

from keal import extract, gap_report, project

# The project's files, set by bind().
ROOT = LOCK = TARGETS = LAKEFILE = MANIFEST = None
# The bare Lake package name; a bootstrap prefixes the source repo's.
PACKAGE = "verification"
TOOLCHAIN = {"aeneas", "charon"}  # repos.lock's other entries
TRIES = 10  # candidates extracted before giving up
TRIALS = None  # their work dir, set by bind()

ROOT_LEAN = "-- The `{lib}` root; lakefile.toml says why it imports no `Model/` module.\n"
# The project's README, set by bind(): the template's, its `{{key}}` placeholders filled last.
README, PLACEHOLDER = None, re.compile(r"\{\{(\w+)\}\}")


def bind():
    """Tie the module, and extract, to the project around the working directory."""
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
    """Run `cmd` with the tools' environment: its stdout, unless passed through. Exits if it
    fails."""
    cmd = [str(c) for c in cmd]
    kw = {"env": extract.build_env(), "stdout": subprocess.PIPE} | kw
    p = subprocess.run(cmd, text=True, **kw)
    if p.returncode:
        sys.exit(f"failed (exit {p.returncode}): {' '.join(cmd)}")
    return p.stdout


# --- the Rust source, as text ---------------------------------------------

# Comments and string/char literals: blanked, newlines kept, so only code is scanned. A block
# comment is matched by its opening only: they nest, so blanked() finds the end.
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
    """The attributes in `code`, a blanked span, as the same span of the source, `raw`, spells
    them: with the strings a cfg tests."""
    return [raw[a.start():a.end()] for a in ATTR.finditer(code)]


def functions(path: Path) -> list[dict]:
    """Each `fn` with a body in `path`: brace depth, text, attributes as spelled."""
    code, raw = blanked(path), path.read_text()
    fns = []
    for m in re.finditer(r"\bfn\s+(\w+)", code):
        depth, open_ = 0, None
        for open_ in re.compile(r"[][(){};]").finditer(code, m.end()):
            depth += (open_[0] in "([") - (open_[0] in ")]")
            if not depth and open_[0] in "{;":
                break  # the signature's end, outside `[u8; 4]` and the like
        if not open_ or open_[0] != "{":
            continue  # no body: a trait or extern declaration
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


# --- cfg, three-valued: holds (True), does not (False), not settled by the features (None) --


def all3(vals: list) -> bool | None:
    return False if False in vals else None if None in vals else True


def any3(vals: list) -> bool | None:
    return True if True in vals else None if None in vals else False


def predicate(toks: list[str], on: set[str]) -> bool | None:
    """The cfg predicate at the front of `toks`, consumed. `on` settles `feature`, `test` is off,
    any other cfg (a platform, `docsrs`) is not settled."""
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
    """The features of a build with `features`: those, `default`, and all they turn on."""
    table, on, todo = manifest.get("features", {}), set(), ["default", *features]
    while todo:
        if (f := todo.pop()) not in on:
            on.add(f)
            todo += [e.split("/")[0] for e in table.get(f, [])
                     if not e.startswith("dep:") and "?/" not in e]
    return on


def mod_cfg(src: Path, parts: list[str], on: set[str]) -> tuple[bool | None, list[str]]:
    """Whether module `parts` and each module above it are compiled in with the features `on`,
    and their `mod` declarations' attributes. One declared twice, under opposite cfgs, is in if
    either declaration is."""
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
    """The crate's free, non-generic, `unsafe`-free `pub fn` paths the features `on` compile in,
    simplest first; and per feature not in `on`, how many more would be in with it."""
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
            if value is False:  # compiled out; counted if the features it names put it in
                more = on | {n for a in outer_attrs + f["attrs"] for n in FEATURE.findall(a)}
                if all3([mod_cfg(src, parts, more)[0], cfg(f["attrs"], more)]) is not False:
                    off.update(more - on)
                continue
            # A cfg the features do not settle (a platform, `docsrs`) last, then named types in
            # the signature (parameter names and lifetimes dropped), then code length, comments
            # and whitespace left out.
            types = re.sub(r"\bfn\s+\w+|'\w+|\b\w+\s*:(?!:)", " ", f["sig"])
            score = (value is None,
                     len(set(re.findall(r"[A-Za-z_]\w*", types)) - PRIMITIVE),
                     len("".join(f["body"].split())))
            ranked.append((score, "::".join(["crate", *parts, f["name"]])))
    return [p for _, p in sorted(ranked)], off


def unsafe_items(llbc: Path, ws: Path) -> list[str]:
    """Crate functions Charon translated with `unsafe` in their span, as file:line. Charon
    names files relative to the cargo workspace root `ws`; one it cannot read counts as unsafe."""
    tc = json.loads(llbc.read_bytes())["translated"]
    files = {f["id"]: f["name"].get("Local") for f in tc["files"]}
    lines, hits = {}, []  # file -> its lines, blanked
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
    """REF's commit; an annotated tag's peeled one."""
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return ref
    refs = [ln.split("\t") for ln in run("git", "ls-remote", url, ref).splitlines()]
    shas = [s for s, r in refs if r.endswith("^{}")] or [s for s, _ in refs]
    if not shas:
        sys.exit(f"{url}: no ref {ref!r}")
    return shas[0]


def pin_lockfile(name: str, repo: Path, crate: Path) -> Path:
    """`cargo --locked` needs a Cargo.lock: a source that does not track one gets it as a
    pre-patch. Returns the cargo workspace root."""
    manifest = run("cargo", "locate-project", "--workspace", "--message-format", "plain",
                   cwd=crate)
    ws = Path(manifest.strip()).parent
    rel = (ws / "Cargo.lock").resolve().relative_to(repo.resolve()).as_posix()
    if run("git", "-C", repo, "ls-files", "--", rel):  # tracked, or staged by a pre-patch
        return ws
    run("cargo", "generate-lockfile", cwd=crate)  # replaces an untracked leftover
    run("git", "-C", repo, "add", "-f", rel)
    patch = ROOT / extract.PRE_PATCH_DIR / name / "00-cargo-lock.patch"
    patch.parent.mkdir(parents=True, exist_ok=True)
    # A plain diff, whatever the user's git config says.
    diff = run("git", "-C", repo, "diff", "--cached", "--no-ext-diff", "--no-color",
               "--src-prefix=a/", "--dst-prefix=b/", "--", rel)
    patch.write_text(f"Gap: the missing Cargo.lock, which `cargo --locked` needs (bootstrap.py, "
                     f"{date.today()})\n\n{diff}")
    run(*project.sh("fetch.sh", "repos"), stdout=None)  # applies it, as every later run will
    return ws


def git_top(here: Path) -> Path | None:
    """The root of the git work tree `here` is in, if any."""
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=here, capture_output=True,
                       text=True)
    return None if p.returncode else Path(p.stdout.strip()).resolve()


def start_project() -> None:
    """Make the working directory a Keal project, unless it is one: a rerun after a failed
    bootstrap picks up where that one stopped. The project is a git repo of its own: inside
    another one, say the Rust repo, it would still pin the source by URL and verify that
    commit, not the code beside it."""
    here, found = Path.cwd().resolve(), project.find_root()
    if found == here:
        return
    if found:
        sys.exit(f"inside the Keal project at {found}: a new project starts in an empty "
                 f"directory outside it")
    top = git_top(here)
    if top and top != here:
        sys.exit(f"inside the git repo at {top}: a Keal project is a repo of its own, which pins "
                 f"its source by URL and commit. Start it in an empty directory outside that repo")
    print(f"==> new Keal project in {here}")
    project.init(here)
    if not top:  # `keal check extraction` and the Mathlib fetch read git
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
        print("    git init, on main: CI runs on its pushes")


def try_targets(paths: list[str], write, ws: Path):
    """Extract candidates until one is clean, `unsafe`-free and axiom-free: (axioms, name, path)
    of the best, or None."""
    TRIALS.mkdir(parents=True, exist_ok=True)
    env, best = extract.build_env(), None
    for path in paths[:TRIES]:
        name = camel(path.rsplit("::", 1)[-1])
        if not extract.MODULE_NAME.fullmatch(name):
            continue
        write(name, path)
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
    sys.stdout.reconfigure(line_buffering=True)  # in order with the tools' output when piped
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 2)[-1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", help="git URL, or OWNER/REPO on GitHub")
    ap.add_argument("--ref", help="branch, tag or commit to pin (default: HEAD)")
    ap.add_argument("--crate", default=".", help="the crate's directory in the repo (default: .)")
    ap.add_argument("--target", help="the item to extract, e.g. crate::module::function")
    ap.add_argument("--lib", help="the Lean library name (default: the crate's, in CamelCase)")
    args = ap.parse_args()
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
    pin = next((r[1:] for r in rows if r[0] == name), None)  # a failed run's, kept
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
    crate = repo / args.crate
    if not (crate / "Cargo.toml").is_file():
        sys.exit(f"vendor/{name}/{args.crate}: no Cargo.toml: pass --crate, the crate's directory")
    manifest = tomllib.loads((crate / "Cargo.toml").read_text())
    if "package" not in manifest:
        members = manifest.get("workspace", {}).get("members", [])
        sys.exit(f"{crate}: a workspace; pass --crate, one of: {', '.join(members)}")
    lib = args.lib or camel(manifest["package"]["name"])
    if not extract.MODULE_NAME.fullmatch(lib):
        sys.exit(f"library name {lib!r} must match [A-Z][A-Za-z0-9]*: pass --lib")
    ws = pin_lockfile(name, repo, crate)

    print("==> build the toolchain if missing or stale")
    run(*project.sh("setup.sh", "toolchain"), stdout=None)

    keys = f'repo = "{name}"\ncrate = "{args.crate}"\n'
    head = bare.replace("[defaults]\n", "[defaults]\n" + keys, 1)

    def write(target: str, path: str):
        TARGETS.write_text(head + f'\n[[target]]\nname = "{target}"\nstart_from = ["{path}"]\n')

    # Until a model is in, any exit, Ctrl-C included, restores targets.toml: a rerun would
    # take a target there for a finished bootstrap.
    try:
        if args.target:
            target, path = camel(args.target.rsplit("::", 1)[-1]), args.target
            if not extract.MODULE_NAME.fullmatch(target):
                sys.exit(f"--target: {target!r} is not a Lean module name, [A-Z][A-Za-z0-9]*")
        else:
            on = enabled(manifest, extract.parse_targets()["features"])
            paths, off = candidates(crate, on)
            print(f"==> pick a target: {len(paths)} candidate(s), up to {TRIES} tried")
            if off:
                print("    not tried, behind features not enabled: "
                      + ", ".join(f"{n} ({k})" for n, k in sorted(off.items()))
                      + "; targets.toml `features` enables them")
            best = try_targets(paths, write, ws)
            if not best:
                sys.exit(f"no candidate extracted clean and unsafe-free: pass --target "
                         f"(logs in {TRIALS.relative_to(ROOT)}/)")
            _, target, path = best
        write(target, path)

        print(f"==> library {lib}, target {target} = {path}")
        # The package after the source repo, kept to name characters (a repo may have dots).
        package = re.sub(r"[^A-Za-z0-9_-]", "-", name) + f"-{PACKAGE}"
        LAKEFILE.write_text(LAKEFILE.read_text().replace(f'"{gap_report.LIB}', f'"{lib}')
                            .replace(f'name = "{PACKAGE}"', f'name = "{package}"', 1))
        # The manifest records the package name too: renamed with it, so neither goes stale.
        MANIFEST.write_text(MANIFEST.read_text().replace(f'"name": "{PACKAGE}"',
                                                         f'"name": "{package}"', 1))
        (ROOT / "libs").mkdir(exist_ok=True)
        (ROOT / "libs" / f"{lib}.lean").write_text(ROOT_LEAN.format(lib=lib))
        run(sys.executable, "-m", "keal", "extract", stdout=None)
        model = ROOT / "libs" / lib / "Model" / target
        if not model.is_dir():  # not synced: a hard blocker
            sys.exit(f"{path}: no model, see {gap_report.REPORT}: pass another --target")
    except BaseException:
        TARGETS.write_text(bare)
        # And the names, so a rerun finds the bare ones to replace.
        for f, text in bare_lake.items():
            f.write_text(text)
        raise
    # The templates' axioms as the first fills, so `lake build` runs.
    for tpl in model.glob("*External_Template.lean"):
        fill = model / tpl.name.replace("_Template", "")
        if not fill.exists():
            shutil.copyfile(tpl, fill)
    fields = {"name": name, "url": url, "crate": manifest["package"]["name"], "lib": lib,
              "target": target, "path": path, "pin": pin[1][:12]}
    README.write_text(PLACEHOLDER.sub(lambda m: fields[m[1]], README.read_text()))

    # The Lean build is left to `keal setup lean`: a failure there leaves a finished bootstrap,
    # committed, that a rerun of that command picks up.
    message = f"Bootstrap {name} at {pin[1][:12]}"
    print(f"==> commit: {message}")
    run("git", "add", "-A", cwd=ROOT)
    if subprocess.run(["git", "commit", "-q", "-m", message], cwd=ROOT).returncode:
        sys.exit("bootstrapped, but not committed: git add -A && git commit, then keal setup lean")

    print(f"\n==> connected {name}: model in libs/{lib}/Model/{target}/, report in "
          f"{gap_report.REPORT}\n    next: keal setup lean, the Mathlib cache and lake build "
          f"(slow the first time: the Aeneas Lean library)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
