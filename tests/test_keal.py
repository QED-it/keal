"""
Tests of the installed `keal` command, with Charon and Aeneas stubbed.

    python -m unittest discover tests
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from keal import __version__, bootstrap, cli, extract, gap_report, project

COMMANDS = list(cli.COMMANDS)
EXAMPLE = Path(__file__).resolve().parent.parent / "examples/ml-kem-compress"

# A source repo and one target.
LOCK_LINE = "src https://example.invalid/src 0000000000000000000000000000000000000000\n"
TARGET = '''repo = "src"
crate = "."

[[target]]
name = "Foo"
start_from = ["crate::foo"]
'''

# Stub Charon and Aeneas: a clean llbc, a model with one axiom.
CHARON = '''#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = --dest-file ] && dest="$2"; shift; done
echo '{"has_errors": false}' > "$dest"
'''
AENEAS = '''#!/bin/sh
while [ $# -gt 0 ]; do
  [ "$1" = -dest ] && dest="$2"; [ "$1" = -subdir ] && sub="$2"; shift
done
mkdir -p "$dest/$sub"
printf 'set_option linter.style.longLine false\\ndef T := Nat\\n' > "$dest/$sub/Types.lean"
printf 'axiom ext.T : Type\\n' > "$dest/$sub/TypesExternal_Template.lean"
'''


def keal(*args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "keal", *args], cwd=cwd, text=True,
                          capture_output=True, env=os.environ | env)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def new_project(self) -> Path:
        """A project with a target and stub binaries, as after a bootstrap."""
        root = self.tmp / "proj"
        root.mkdir()
        project.init(root)
        with (root / "repos.lock").open("a") as fh:
            fh.write(LOCK_LINE)
        with (root / "targets.toml").open("a") as fh:
            fh.write(TARGET)
        for tool, script in (("charon", CHARON), ("aeneas", AENEAS)):
            path = root / "vendor" / tool / "bin" / tool
            path.parent.mkdir(parents=True)
            path.write_text(script)
            path.chmod(0o755)
        (root / "vendor/src").mkdir()
        return root

    def ok(self, p: subprocess.CompletedProcess) -> str:
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout


class Cli(Case):
    def test_help_lists_every_command(self):
        out = self.ok(keal("--help", cwd=self.tmp))
        for cmd in COMMANDS:
            self.assertIn(cmd, out)

    def test_every_command_answers_help_outside_a_project(self):
        for cmd in COMMANDS:
            with self.subTest(cmd):
                out = self.ok(keal(cmd, "--help", cwd=self.tmp))
                self.assertIn(f"keal {cmd}", out)

    def test_version(self):
        self.assertEqual(self.ok(keal("--version", cwd=self.tmp)).strip(), f"keal {__version__}")

    def test_unknown_command(self):
        self.assertEqual(keal("nope", cwd=self.tmp).returncode, 2)

    def test_commands_need_a_project(self):
        for args in (["extract", "--dry-run"], ["check"], ["gap-report", "x"], ["setup"],
                     ["fetch", "repos"]):
            with self.subTest(args[0]):
                p = keal(*args, cwd=self.tmp)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn("not inside a Keal project", p.stderr)


class Template(Case):
    def test_init_writes_the_project_files(self):
        written = project.init(self.tmp)
        for rel in (".gitignore", ".github/workflows/keal.yml", ".github/assets/keal-mark.svg",
                    ".agent/skills/extract-pre/SKILL.md", "CLAUDE.md", "README.md",
                    "lakefile.toml", "lake-manifest.json", "lean-toolchain", "repos.lock",
                    "targets.toml", "tests/difftest/Cargo.toml"):
            self.assertTrue((self.tmp / rel).is_file(), rel)
        self.assertEqual(os.readlink(self.tmp / ".claude"), ".agent")
        self.assertFalse([p for p in written if any(c.startswith("dot-") for c in p.parts)])
        self.assertEqual(project.find_root(self.tmp), self.tmp)

    def test_init_replaces_nothing(self):
        (self.tmp / "README.md").write_text("mine\n")
        with self.assertRaises(SystemExit) as e:
            project.init(self.tmp)
        self.assertIn("README.md", str(e.exception))
        self.assertEqual((self.tmp / "README.md").read_text(), "mine\n")
        self.assertFalse((self.tmp / "targets.toml").exists())

    def test_the_bare_template_validates(self):
        project.init(self.tmp)
        self.assertIn("valid", self.ok(keal("extract", "--dry-run", cwd=self.tmp)))


class Version(Case):
    def pin(self, root: Path, line: str) -> None:
        targets = root / "targets.toml"
        targets.write_text(targets.read_text().replace(f'keal_version = "{__version__}"\n', line))

    def test_init_pins_this_keal(self):
        project.init(self.tmp)
        self.assertIn(f'keal_version = "{__version__}"\n', (self.tmp / "targets.toml").read_text())

    def test_another_version_is_refused(self):
        root = self.new_project()
        self.pin(root, 'keal_version = "0.0.1"\n')
        # An unknown command too: it may be the pinned keal's.
        for args in (["extract", "--dry-run"], ["check", "targets"], ["fetch", "repos"], ["nope"]):
            with self.subTest(args[0]):
                p = keal(*args, cwd=root)
                self.assertEqual(p.returncode, 1)
                self.assertIn("pins keal 0.0.1", p.stderr)
        self.ok(keal("extract", "--help", cwd=root))

    def test_no_pin_is_refused(self):
        root = self.new_project()
        self.pin(root, "")
        p = keal("extract", "--dry-run", cwd=root)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no keal_version", p.stderr)

    def test_another_toolchain_is_refused(self):
        root = self.new_project()
        lock = (root / "repos.lock").read_text()
        aeneas = next(ln for ln in lock.splitlines() if ln.startswith("aeneas "))
        (root / "repos.lock").write_text(lock.replace(aeneas, aeneas[:-40] + "1" * 40))
        (root / "lean-toolchain").write_text("leanprover/lean4:v4.0.0\n")
        p = keal("extract", "--dry-run", cwd=root)
        self.assertEqual(p.returncode, 1)
        self.assertIn(aeneas, p.stderr)
        self.assertIn((project.TEMPLATE / "lean-toolchain").read_text().strip(), p.stderr)
        self.assertNotIn("charon ", p.stderr)
        self.ok(keal("extract", "--help", cwd=root))


class Bootstrap(Case):
    def test_starts_a_project_then_refuses_a_nested_one(self):
        # A toolchain repo's name stops bootstrap before any fetch.
        p = keal("bootstrap", "someone/aeneas", cwd=self.tmp)
        self.assertIn("toolchain repo", p.stderr)
        self.assertEqual(project.find_root(self.tmp), self.tmp)
        self.assertTrue((self.tmp / ".git").is_dir())

        sub = self.tmp / "sub"
        sub.mkdir()
        p = keal("bootstrap", "someone/aeneas", cwd=sub)
        self.assertIn("inside the Keal project", p.stderr)
        self.assertFalse((sub / "targets.toml").exists())

    def test_refuses_a_name_lean_cannot_take_before_writing_anything(self):
        p = keal("bootstrap", "someone/repo", "--name", "ntt", cwd=self.tmp)
        self.assertIn("--name: 'ntt' is not a Lean module name", p.stderr)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_refuses_to_start_inside_another_git_repo(self):
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True)
        sub = self.tmp / "verification"
        sub.mkdir()
        p = keal("bootstrap", "someone/aeneas", cwd=sub)
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"inside the git repo at {self.tmp}", p.stderr)
        self.assertEqual(list(sub.iterdir()), [])

    def test_starts_in_a_directory_the_enclosing_repo_ignores(self):
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True)
        (self.tmp / ".gitignore").write_text("/scratch/\n")
        sub = self.tmp / "scratch"
        sub.mkdir()
        self.assertIn("toolchain repo", keal("bootstrap", "someone/aeneas", cwd=sub).stderr)
        self.assertTrue((sub / ".git").is_dir())

    def test_fetch_fills_a_symlink_to_an_empty_dir(self):
        src, root, shared = self.tmp / "src", self.tmp / "proj", self.tmp / "shared"
        git = ["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", str(src)], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "c"], check=True)
        sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        shared.mkdir()
        (root / "vendor").mkdir(parents=True)
        (root / "vendor/src").symlink_to(shared)
        (root / "repos.lock").write_text(f"src file://{src} {sha}")
        self.ok(subprocess.run(project.sh("fetch.sh", "repos"), capture_output=True, text=True,
                               env=os.environ | {"KEAL_ROOT": str(root)}))
        self.assertTrue((shared / ".git").is_dir())

    def test_workspace_members_expand_globs(self):
        for d in ("a", "crates/b", "crates/c", "crates/old", "crates/docs"):
            (self.tmp / d).mkdir(parents=True)
            if d != "crates/docs":  # not a crate
                (self.tmp / d / "Cargo.toml").write_text("")
        manifest = {"workspace": {"members": ["a", "crates/*", "missing"],
                                  "exclude": ["crates/old"]}}
        self.assertEqual(bootstrap.members(self.tmp, manifest), ["a", "crates/b", "crates/c"])


class Pipeline(Case):
    def test_the_project_is_found_from_a_subdirectory(self):
        root = self.new_project()
        self.assertIn("Foo", self.ok(keal("extract", "--dry-run", cwd=root / "tests/difftest")))

    def test_static_checks(self):
        root = self.new_project()
        self.assertIn("all checks passed", self.ok(keal("check", "targets", "native-decide",
                                                        cwd=root)))
        (root / "libs").mkdir()
        (root / "libs/P.lean").write_text("theorem t : 1 = 1 := by native_decide\n")
        p = keal("check", "native-decide", cwd=root)
        self.assertEqual(p.returncode, 1)
        self.assertIn("libs/P.lean:1", p.stdout)

    def test_check_notes_blocked_targets_but_passes(self):
        root = self.new_project()
        out = self.ok(keal("check", "targets", cwd=root))
        self.assertIn("blocked target(s), no model: Foo", out)
        (root / "libs/Verification/Model/Foo").mkdir(parents=True)
        self.assertNotIn("blocked", self.ok(keal("check", "targets", cwd=root)))

    def test_extract_records_the_run_and_syncs_the_model(self):
        root = self.new_project()
        out = self.ok(keal("extract", "--local", cwd=root, RUSTFLAGS="--cfg x"))
        self.assertIn("clean: 2 Lean file(s)", out)
        self.assertIn("not pinned, from the environment: RUSTFLAGS", out)

        run = json.loads((root / "extractions/run.json").read_text())
        self.assertEqual(run["env"], {"RUSTFLAGS": "--cfg x"})
        self.assertTrue(run["host"])
        self.assertEqual(run["keal"], __version__)
        self.assertEqual(run["not_for_commit"], "--local run")
        self.assertEqual(run["targets"][0]["run"],
                         {"charon_rc": 0, "aeneas_rc": 0, "lake_rc": None})
        self.assertIn("lake build: skipped", out)

        model = root / "libs/Verification/Model/Foo"
        self.assertEqual(sorted(p.name for p in model.iterdir()),
                         ["Types.lean", "TypesExternal.lean", "TypesExternal_Template.lean"])
        self.assertIn("TypesExternal.lean (new fill: commit it)", out)
        report = (root / "docs/gap-report.md").read_text()
        self.assertIn("| `Foo` | ok | ok | 0 | 1 | 0/1 | 0 | clean |", report)
        self.assertIn("- `ext.T` (TypesExternal.lean) - needed by all", report)
        self.assertIn("- `ext.T` (TypesExternal_Template.lean) - trusted for all", report)
        # A fill is hand-written: a re-run leaves it alone, and the report reads it.
        fill = "namespace ext\ndef T : Type := Nat\nend ext\n"
        (model / "TypesExternal.lean").write_text(fill)
        out = self.ok(keal("extract", "--local", cwd=root))
        self.assertIn("0 axiom(s), 1/1 gap(s) filled", out)
        self.assertEqual((model / "TypesExternal.lean").read_text(), fill)
        self.assertIn("linter.style.nameCheck", (model / "Types.lean").read_text())
        self.assertIn("$ cd ", (root / "extractions/charon-Foo.log").read_text())

        report = (root / "docs/gap-report.md").read_text()
        self.assertIn("| `Foo` | ok | ok | 0 | 0 | 1/1 | 0 | clean |", report)
        self.assertIn("- `ext.T` (TypesExternal_Template.lean) - filled for all", report)
        (root / "docs/gap-report.md").unlink()
        self.ok(keal("gap-report", "extractions", cwd=root))
        self.assertEqual((root / "docs/gap-report.md").read_text(), report)
        # Neither defined nor an axiom: missing, not filled.
        (model / "TypesExternal.lean").write_text("-- T: to do\n")
        self.ok(keal("gap-report", "extractions", cwd=root))
        report = (root / "docs/gap-report.md").read_text()
        self.assertIn("| `Foo` | ok | ok | 0 | 0 | 0/1 | 0 | clean |", report)
        self.assertIn("- `ext.T` (TypesExternal_Template.lean) - missing for all", report)

    def test_lake_build_rejects_a_synced_model_once_mathlib_is_in(self):
        root = self.new_project()
        (root / extract.MATHLIB_OLEANS).mkdir(parents=True)
        stub = self.tmp / "bin/lake"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\necho "$@"\nexit 1\n')
        stub.chmod(0o755)
        # A HOME without elan: the stub is the `lake` found.
        out = self.ok(keal("extract", "--local", cwd=root, HOME=str(self.tmp),
                           PATH=f"{stub.parent}{os.pathsep}{os.environ['PATH']}"))
        self.assertIn("lake build: FAIL lean-errors: see lake-Foo.log", out)
        self.assertIn("build Verification.Model.Foo.Types Verification.Model.Foo.TypesExternal",
                      (root / "extractions/lake-Foo.log").read_text())
        report = (root / "docs/gap-report.md").read_text()
        self.assertIn("| 0 | lean-errors |", report)
        self.assertIn("- `Foo` (lean-errors): `charon-Foo.log`, `aeneas-Foo.log`, `lake-Foo.log`",
                      report)

    def test_a_new_fill_gets_the_known_fills(self):
        template = ("/-- doc -/\n"
                    '@[trait_default, rust_fun "core::ops::range::RangeBounds::contains"]\n'
                    "axiom core.ops.range.RangeBounds.contains.default\n  {Self : Type _} :\n"
                    "  Self → Result Bool\n\naxiom ext.T : Type\n")
        fill = gap_report.known_fills(template)
        self.assertIn("/-- doc -/\n@[trait_default", fill)
        self.assertIn("def core.ops.range.RangeBounds.contains.default {Self T U", fill)
        self.assertNotIn("axiom core.ops", fill)
        self.assertTrue(fill.endswith("ok true\n\naxiom ext.T : Type\n"))

    def test_a_failed_charon_is_a_failed_target_not_a_failed_run(self):
        root = self.new_project()
        (root / "vendor/charon/bin/charon").write_text("#!/bin/sh\nexit 101\n")
        out = self.ok(keal("extract", "--local", cwd=root))
        self.assertIn("FAIL no-llbc", out)
        self.assertFalse((root / "libs/Verification/Model/Foo").exists())


@unittest.skipUnless(EXAMPLE.is_dir(), "no examples/ beside the tests")
class Example(Case):
    def test_it_is_a_project_at_this_version(self):
        self.assertIn("Compress", self.ok(keal("extract", "--dry-run", cwd=EXAMPLE)))

    def test_its_toolchain_files_are_the_templates(self):
        template = {rel.as_posix(): src for src, rel in project.template_files()}
        for rel in ("lean-toolchain", ".gitignore", "tests/difftest/DiffTest.lean",
                    "tests/difftest/lib.rs", "tests/difftest/Cargo.toml"):
            with self.subTest(rel):
                self.assertEqual((EXAMPLE / rel).read_text(), template[rel].read_text())
        # The manifest's pins; bootstrap renames the package.
        manifest = [json.loads(p.read_text()) for p in (EXAMPLE / "lake-manifest.json",
                                                         template["lake-manifest.json"])]
        self.assertEqual(*(m["packages"] for m in manifest))
        # The template's pins, then the example's source.
        self.assertTrue((EXAMPLE / "repos.lock").read_text()
                        .startswith(template["repos.lock"].read_text()))


if __name__ == "__main__":
    unittest.main()
