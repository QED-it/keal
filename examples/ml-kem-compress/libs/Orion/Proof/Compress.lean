-- `FieldElement::compress` and `decompress` (orion, src/hazardous/kem/ml_kem/internal/fe.rs) are
-- FIPS 203's Compress_d and Decompress_d, for every input they are defined on: no panic, every
-- `debug_assert!` holds, and the result is the standard's.
import Orion.Model.Compress.Funs
import Orion.Model.Compress.FunsExternal
import Orion.Spec.Fips203
import Mathlib.Tactic.IntervalCases

open Aeneas Aeneas.Std Result
open orion hazardous.kem.ml_kem.internal.fe

namespace Orion.Proof

/-- `u64::from` on a `u32`. Aeneas's library has no `step` lemma for it. -/
@[local step]
theorem fromU64U32_spec (x : U32) :
    lift (core.convert.num.FromU64U32.from x) ⦃ y => y.val = x.val ⦄ := by
  simp [lift, core.convert.num.FromU64U32.from_val_eq]

attribute [local simp] KYBER_Q FieldElement.compress.MUL FieldElement.compress.SHIFT Fips203.q
  Nat.shiftLeft_eq U32.size U32.max U64.max U32.numBits U64.numBits

/-- `compress` is FIPS 203's `Compress_d` (eq. 4.7) on `Z_q`, for `1 ≤ d ≤ 11`: it never panics, its
`debug_assert!`s hold, and it returns `⌈(2^d / q) · x⌋ mod 2^d`. The Barrett step is linear in
`div = x · 2^d`, and `omega` proves it for every `div ≤ 3328 · 2^11`. -/
theorem compress_spec (x : FieldElement) (d : U8) (hx : x.val < Fips203.q) (hd1 : 1 ≤ d.val)
    (hd : d.val ≤ 11) :
    FieldElement.compress x d ⦃ r => r.val = Fips203.compress d.val x.val ⦄ := by
  rw [Fips203.compress_eq, FieldElement.compress]
  have hpow := Nat.pow_le_pow_right Nat.two_pos hd
  have hbig := Nat.mul_le_mul (Nat.le_of_lt_succ hx) hpow
  step* <;> simp_all <;> generalize x.val * 2 ^ d.val = D at * <;>
    simp (disch := omega) only [Nat.mod_eq_of_lt, Nat.and_two_pow_sub_one_eq_mod,
      Nat.one_le_two_pow] at * <;> try omega
  congr 1; split at i6_post <;> omega

/-- `decompress` is FIPS 203's `Decompress_d` (eq. 4.8) on `Z_{2^d}`, for `1 ≤ d ≤ 11`: it never
panics, its `debug_assert!`s hold, and it returns `⌈(q / 2^d) · y⌋`, in `Z_q`. By cases on `d`,
each linear in `u = y · q`. -/
theorem decompress_spec (y : U32) (d : U8) (hy : y.val < 2 ^ d.val) (hd1 : 1 ≤ d.val)
    (hd : d.val ≤ 11) :
    FieldElement.decompress y d ⦃ r => r.val = Fips203.decompress d.val y.val ∧ r.val < Fips203.q ⦄ := by
  rw [Fips203.decompress_eq, FieldElement.decompress]
  step* <;> simp_all <;> have hu : y.val * 3329 + 3329 ≤ 3329 * 2 ^ d.val := by omega
  all_goals generalize y.val * 3329 = u at *; generalize d.val = k at *
  -- `clear`: `omega` is incomplete, and fails with the other hypotheses in context.
  all_goals interval_cases k <;> simp_all <;> clear * - hu <;> omega

end Orion.Proof
