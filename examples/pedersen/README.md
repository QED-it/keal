<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../.github/assets/keal-mark-dark.svg">
    <img src="../../.github/assets/keal-mark.svg" width="80" alt="Keal logo">
  </picture>
</p>

<h1 align="center">Keal tutorial</h1>

<p align="center"><strong>Two types from Solana's zk-sdk, extracted to Lean and tied to a
trusted curve</strong></p>

---

The smallest complete [Keal](../../README.md) project, read step by step. It takes two Rust
types from the zk-sdk of [zk-elgamal-proof](https://github.com/solana-program/zk-elgamal-proof),
`PedersenCommitment` and `PedersenOpening`, translates them to Lean with Charon and Aeneas,
and proves that the translation lands exactly on a small, axiomatized interface for the
Ristretto curve. A differential test then checks that interface against the Rust curve library
itself.

Every Keal project has the same shape:
- what Keal generates,
- what you write by hand, and
- what you trust

## Run it

Install `keal` first ([Install](../../README.md#install)); the other prerequisites are a
project's: `rustup`, `elan`, `opam` 2.5+, GNU `make` 4+
([Setup](../../src/keal/template/README.md#setup)).

```sh
git clone git@github.com:QED-it/keal.git && cd keal/examples/pedersen
keal setup      # Charon + Aeneas (~25m once), extraction, lake build
keal check      # what CI runs: extraction current, native_decide ban, difftests
```

`keal` finds the project from the working directory: here, this one.

## The files

| File | What it is | Written by |
| --- | --- | --- |
| `repos.lock` | the pins: zk-elgamal-proof at `baecd1c`, Charon, Aeneas | `keal bootstrap` |
| `targets.toml` | what to extract: the two types, curve crates opaque; the Keal version | you |
| `libs/Example/Model/PedersenSlice/Types.lean` | the extracted types | Keal (gitignored) |
| `libs/Example/Model/PedersenSlice/TypesExternal_Template.lean` | the holes: dalek types Aeneas cannot see | Keal (gitignored) |
| `libs/Example/Model/PedersenSlice/TypesExternal.lean` | the holes filled | you |
| `libs/Example/Spec/Curve.lean` | the trusted curve interface | you |
| `libs/Example/Bridge/PedersenSlice.lean` | proofs that the model meets the interface | you |
| `tests/difftest/curve/` | the interface checked against dalek | you |
| `docs/gap-report.md` | the inventory of what did not translate | Keal (committed) |

## Walkthrough

**1. Start the project.** `keal bootstrap`, in an empty directory, wrote the project's files,
pinned the source and extracted a first target. This one started as:

```sh
mkdir pedersen && cd pedersen
keal bootstrap solana-program/zk-elgamal-proof \
    --ref baecd1c506809127afa5bbcfd9b5ad35c163a5a0 --crate zk-sdk --lib Example \
    --target crate::encryption::pedersen::PedersenCommitment
```

`--crate` is the crate's directory in the repo, `--lib` the name of the Lean library, and
`--target` the first item to extract; without it, bootstrap picks a simple function that
extracts clean. A bootstrapped project also gets a CI workflow, a `CLAUDE.md` and the agent
skills. This directory leaves them out: it lives in Keal's repo, whose CI runs it.

**2. Choose what to extract.** `targets.toml` is then edited by hand. Here one target,
`PedersenSlice`, starts Charon from the two types, not their module: a module start would also
reach the `H` generator (a `LazyLock` closure Aeneas rejects) and the serde derives. The curve
and runtime crates (`curve25519_dalek`, `merlin`, ...) are opaque, so the cut lands at a clean
type seam. `keal extract --dry-run` validates the file in seconds.

**3. Extract.** `keal extract` runs Charon, then Aeneas, and writes the model. Both types are
aliases of dalek types:

```lean
def encryption.pedersen.PedersenOpening := curve25519_dalek.scalar.Scalar
def encryption.pedersen.PedersenCommitment := curve25519_dalek.ristretto.RistrettoPoint
```

`docs/gap-report.md` reports the target `clean`, with 2 axioms: the two dalek types, which
Aeneas declares in `TypesExternal_Template.lean` because it was told not to look inside them.
The run itself is on record in `extractions/`: `run.json`, and each tool's log with its exact
command line.

**4. Fill the holes.** Left as axioms, `RistrettoPoint` and `Scalar` would be fresh types with
no properties. `TypesExternal.lean` instead defines them as the interface's types, so the
model is typed against something with laws:

```lean
def curve25519_dalek.ristretto.RistrettoPoint : Type := ZkSdk.Curve.Point
def curve25519_dalek.scalar.Scalar : Type := ZkSdk.Curve.Scalar
```

The gap report still lists the two as axioms: it reads the generated template, the holes, not
the fill that closes them.

**5. State what you trust.** `Spec/Curve.lean` is the interface: `Scalar` is the field
`ZMod ell`, `Point` an abelian group and a module over it, `G` and `H` the Pedersen
generators, `G` of order `ell` and `H` not the identity. These are axioms: the trusted surface
of the example, kept in one short file.

**6. Prove the link.** `Bridge/PedersenSlice.lean` proves, by `rfl`, that the extracted
`PedersenCommitment` *is* `Curve.Point` and `PedersenOpening` *is* `Curve.Scalar`. Each lemma
reads generated code, so if a new upstream commit changes these types, extraction still runs
but `lake build` fails here: drift is caught, not absorbed.

**7. Test what you trust.** Lean cannot evaluate dalek, so the axioms are checked from the other
side. `tests/difftest/curve/` has two halves printing the same lines: `curve.lean` computes
scalar arithmetic in `ZMod ell` and lists the point axioms of `Spec/Curve.lean`; `main.rs`
computes the same arithmetic with dalek and checks each point axiom on sample points. `keal
check difftest` fails on any difference, and the Lean half reads the axioms from the module,
so a new axiom fails the test until the Rust half checks it too.

## The trusted surface

What the example assumes, all in `Spec/Curve.lean`:

| Axiom | Checked by the difftest |
| --- | --- |
| `ell_prime` | no: arithmetic, not dalek (a primality certificate could prove it) |
| `Point`, `G`, `H` | no: declarations, the types and constants the laws are about |
| `instAddCommGroupPoint` | yes: the group laws on sample points |
| `instModulePoint` | yes: the module laws on edge scalars and sample points |
| `smulG_injective` | yes: distinct edge scalars, distinct multiples of `G` |
| `H_ne_zero` | yes |

The difftest also checks that `ell` is dalek's group order, and that `ZMod ell`'s `+`, `-`,
`*` and inverse agree with dalek's on edge values. A sample test is evidence, not proof: it
is how far the trust is checked, and the table says so.

## Extending it

The same steps scale to a real project: add targets to `targets.toml`, fill each target's
holes, grow the interface only as the proofs need it, and give every new axiom a line in a
difftest. [zk-sdk-verification](https://github.com/QED-it/zk-sdk-verification) is that
project for the whole zk-sdk. A project's [README](../../src/keal/template/README.md) covers
patches (`patches/pre/`, `patches/post/`) for code Aeneas does not translate, and the
`extract-pre` and `extract-post` skills it ships with walk through closing a gap.
