/-
`Spec/Curve.lean` - the trusted curve interface.

The Ristretto arithmetic lives in `curve25519-dalek`, which `targets.toml` keeps opaque. This
file states what the example assumes of it: the scalars are the field `ZMod ell`, the points a
module over them, and two Pedersen generators. `Model/PedersenSlice/TypesExternal.lean` binds
dalek's types to these, so the extracted model is typed against this interface.

Every `axiom` here is trusted, not proved. `tests/difftest/curve/` checks each claim about dalek
against dalek itself; `ell_prime` is arithmetic, not a claim about dalek.

Reference: RFC 9496, ristretto255.
-/
import Mathlib.Algebra.Module.Basic
import Mathlib.Data.ZMod.Basic
-- `ZMod.instField`; `ZMod.Basic` alone leaves `Scalar` a `CommRing`.
import Mathlib.Algebra.Field.ZMod
import Mathlib.Data.Nat.Prime.Basic
import Mathlib.Tactic.NormNum

namespace ZkSdk.Curve

/-! ## 1. The scalar field -/

/-- ℓ = 2^252 + 27742317777372353535851937790883648493, the order of the Ristretto group. -/
def ell : Nat := 7237005577332262213973186563042994240857116359379907606001950938285454250989

/-- Sanity check: the decimal value of `ell` matches RFC 9496's formula. -/
theorem ell_eq_formula :
    ell = (2 : Nat)^252 + 27742317777372353535851937790883648493 := by
  norm_num [ell]

/-- `ell` is prime, which makes `Scalar` a field. A primality certificate (Pratt, Pocklington)
    could discharge it as a theorem. -/
axiom ell_prime : Nat.Prime ell

instance : Fact (Nat.Prime ell) := ⟨ell_prime⟩

instance : NeZero ell := ⟨ell_prime.ne_zero⟩

/-- `curve25519_dalek::scalar::Scalar`. -/
abbrev Scalar := ZMod ell

/-! ## 2. The group -/

/-- `curve25519_dalek::ristretto::RistrettoPoint`. -/
axiom Point : Type

/-- Point addition, negation and the identity, matching dalek's `+`, `-` and `identity()`. -/
axiom instAddCommGroupPoint : AddCommGroup Point
attribute [instance] instAddCommGroupPoint

/-- Scalar multiplication `•` and its module laws (notably `add_smul`), matching dalek's
    `Scalar * RistrettoPoint`. -/
axiom instModulePoint : Module Scalar Point
attribute [instance] instModulePoint

/-- Pedersen base point `G`: dalek's `RISTRETTO_BASEPOINT_POINT`. -/
axiom G : Point

/-- Pedersen base point `H`: the zk-sdk's `pedersen::H`, hashed from `G`. Its discrete log with
    respect to `G` is unknown; that hardness is an assumption no theorem here needs. -/
axiom H : Point

/-- `G` has order ℓ: distinct scalars give distinct multiples. Pedersen binding rests on it. -/
axiom smulG_injective : Function.Injective (fun a : Scalar => a • G)

/-- `H` is not the identity: a fact about one constant, checked by the difftest. -/
axiom H_ne_zero : H ≠ 0

/-- A check that the axioms above say something: `G` is not the identity either. -/
theorem G_ne_zero : G ≠ 0 := by
  intro h
  have h1 : (1 : Scalar) • G = (0 : Scalar) • G := by rw [one_smul, zero_smul, h]
  have h2 : (1 : Scalar) = 0 := smulG_injective h1
  exact one_ne_zero h2

end ZkSdk.Curve
