<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../.github/assets/keal-mark-dark.svg">
    <img src="../../.github/assets/keal-mark.svg" width="80" alt="Keal logo">
  </picture>
</p>

<h1 align="center">Keal tutorial</h1>

<p align="center"><strong>ML-KEM's Compress and Decompress in orion, extracted to Lean and
proved to be FIPS 203's</strong></p>

---

The smallest complete [Keal](../../README.md) project, read step by step. It translates two
functions of orion's ML-KEM, `FieldElement::compress` and `FieldElement::decompress`
([`fe.rs`][fe.rs]), to Lean with Charon and Aeneas, and proves that on every input FIPS 203
defines them on, they never panic, their `debug_assert!`s hold and they return the standard's
`Compress_d` and `Decompress_d`.

## Run it

Install `keal` first ([Install](../../README.md#install)); the other prerequisites are a
project's: `rustup`, `elan`, `opam` 2.5+, GNU `make` 4+
([Setup](../../src/keal/template/README.md#setup)).

```sh
git clone https://github.com/QED-it/keal.git && cd keal/examples/ml-kem-compress
keal setup      # Charon + Aeneas, extraction, lake build: the proofs included
keal check      # what CI runs: extraction current, native_decide ban, difftests
```

## The files

| File | What it is | Written by |
| --- | --- | --- |
| `repos.lock` | the pins: orion at `5ae8539`, Charon, Aeneas | `keal bootstrap` |
| `patches/pre/orion/00-cargo-lock.patch` | a `Cargo.lock`, which orion does not commit | `keal bootstrap` |
| `targets.toml` | what to extract, the theorems it `proves`; the Keal version | `keal bootstrap`, you |
| `libs/Orion/Model/Compress/Funs.lean` | the extracted functions | Keal (gitignored) |
| `libs/Orion/Model/Compress/FunsExternal_Template.lean` | the gaps: what Aeneas left out | Keal (gitignored) |
| `libs/Orion/Model/Compress/FunsExternal.lean` | the gaps filled | `keal bootstrap` |
| `libs/Orion/Spec/Fips203.lean` | the standard's `Compress_d` and `Decompress_d` | you |
| `libs/Orion/Proof/Compress.lean` | the proofs that the model meets the spec | you |
| `docs/gap-report.md` | the inventory of what did not translate | Keal (committed) |

## Walkthrough

**1. Start the project.** In an empty directory:

```sh
F=crate::hazardous::kem::ml_kem::internal::fe::FieldElement
keal bootstrap orion-rs/orion --target $F::compress $F::decompress
keal setup lean
```

[`keal bootstrap`](../../README.md#usage-setup-for-a-rust-repo) wrote the project, pinned orion,
extracted one target, `Compress` (after its first item), and committed. The hand-written Lean
goes in `libs/Orion/`, the library named after the crate. A bootstrapped project also gets a CI
workflow, a `CLAUDE.md` and the agent skills; this one leaves them out, as Keal's CI runs it.

**2. Extract.** `keal extract` runs Charon from the target's two methods, then Aeneas, on
what they reach in the crate: `core`, `alloc` and `std` are opaque. The model is a monadic
transcription of the Rust: each `debug_assert!` a `massert`, each arithmetic step failing on
overflow.

```lean
def hazardous.kem.ml_kem.internal.fe.FieldElement.decompress
  (y : Std.U32) (d : Std.U8) :
  Result hazardous.kem.ml_kem.internal.fe.FieldElement
  := do
  let ri ← core.ops.range.RangeInclusive.new 1#u8 11#u8
  let b ←
    core.ops.range.RangeInclusive.contains core.cmp.PartialOrdU8
      core.cmp.PartialOrdU8 core.cmp.PartialOrdU8 ri d
  massert b
  let div ← y * hazardous.kem.ml_kem.internal.fe.KYBER_Q
  ...
```

`docs/gap-report.md` reports the target `clean`: 1 gap, filled, 0 axioms. `extractions/`
records the run: `run.json`, and each tool's log with its command line.

**3. Fill the gap.** The gap is `RangeInclusive::contains`, from
`debug_assert!((1..=11).contains(&d))`: opaque, so Aeneas declares it an axiom in
`FunsExternal_Template.lean`. It is common enough that bootstrap fills it from the template's
known fills: `FunsExternal.lean` defines it as `core` does, with a `step` lemma for the proofs.
An axiom left in a fill would be trusted; a definition is not.

**4. State the spec.** `Spec/Fips203.lean` states `Compress_d` and `Decompress_d` as FIPS 203
does (sec. 4.2.1), over the rationals, independent of the model:

```lean
def compress (d x : ℕ) : ℕ := (round ((2 ^ d / q : ℚ) * x) % 2 ^ d).toNat
def decompress (d y : ℕ) : ℕ := (round ((q / 2 ^ d : ℚ) * y)).toNat
```

**5. Prove the link.** `Proof/Compress.lean` proves that the model meets the spec on the
standard's domain: `x < q` and `1 ≤ d ≤ 11` for `compress`, `y < 2^d` for `decompress`.

```lean
theorem compress_spec (x : FieldElement) (d : U8) (hx : x.val < Fips203.q) (hd1 : 1 ≤ d.val)
    (hd : d.val ≤ 11) :
    FieldElement.compress x d ⦃ r => r.val = Fips203.compress d.val x.val ⦄
```

`f ⦃ r => P ⦄`: `f` returns, with no panic, overflow or failed `massert`, a result `r` that
satisfies `P`. The proofs are checked against the generated code, so an upstream change that
breaks them fails `lake build`. `proves` in `targets.toml` ties each theorem to its item in
the gap report.

**6. Check.** `keal check` runs what CI does: `libs/` and the gap report as committed, no
`native_decide`, the difftests (none here).

## The trusted surface

`#print axioms` of either theorem lists only Lean's own: `propext`, `Classical.choice`,
`Quot.sound`. What the proofs take on trust:

| What | Why |
| --- | --- |
| Charon and Aeneas | the model is their translation of the Rust |
| Aeneas's Lean library | the semantics of `u32` arithmetic, shifts and casts |
| the `RangeInclusive::contains` fill | a definition, written to match `core`'s |
| `Spec/Fips203.lean` | read against the standard, not derived from it |

## Extending it

Add targets to `targets.toml`, fill each target's gaps, prove each against a spec. A fill that
stays an axiom, or an opaque type that stands for a library, gets a difftest in
`tests/difftest/` against the Rust. A project's [README](../../src/keal/template/README.md)
covers patches (`patches/pre/`, `patches/post/`) for code Aeneas does not translate; its
`extract-pre` and `extract-post` skills walk through closing a gap.

[fe.rs]: https://github.com/orion-rs/orion/blob/5ae85399c879443780047889e6793afd95b725eb/src/hazardous/kem/ml_kem/internal/fe.rs#L103-L135
