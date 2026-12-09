-- FIPS 203 (ML-KEM), sec. 4.2.1: Compress_d and Decompress_d, as the standard states them, over ℚ.
-- Nothing here depends on the model. `compress_eq` and `decompress_eq` restate both in ℕ.
import Mathlib.Data.Rat.Floor

namespace Orion.Fips203

/-- `q`, the ML-KEM modulus (sec. 2.4). -/
def q : ℕ := 3329

/-- `⌈r⌋`, `r` rounded to the closest integer, ties up: `⌈n + 1/2⌋ = n + 1` (sec. 2.3). -/
def round (r : ℚ) : ℤ := ⌊r + 1 / 2⌋

/-- `Compress_d : Z_q -> Z_{2^d}`, `x ↦ ⌈(2^d / q) · x⌋ mod 2^d` (eq. 4.7). -/
def compress (d x : ℕ) : ℕ := (round ((2 ^ d / q : ℚ) * x) % 2 ^ d).toNat

/-- `Decompress_d : Z_{2^d} -> Z_q`, `y ↦ ⌈(q / 2^d) · y⌋` (eq. 4.8). -/
def decompress (d y : ℕ) : ℕ := (round ((q / 2 ^ d : ℚ) * y)).toNat

theorem compress_eq (d x : ℕ) : compress d x = (2 * (x * 2 ^ d) + q) / (2 * q) % 2 ^ d := by
  have h : (2 ^ d / q : ℚ) * x + 1 / 2 = ((2 * (x * 2 ^ d) + q : ℕ) : ℚ) / (2 * q : ℕ) := by
    push_cast [q]; ring
  rw [compress, round, h, Rat.floor_natCast_div_natCast]; norm_cast

theorem decompress_eq (d y : ℕ) : decompress d y = (2 * (y * q) + 2 ^ d) / (2 * 2 ^ d) := by
  have h : (q / 2 ^ d : ℚ) * y + 1 / 2 = ((2 * (y * q) + 2 ^ d : ℕ) : ℚ) / (2 * 2 ^ d : ℕ) := by
    push_cast [q]; field_simp
  rw [decompress, round, h, Rat.floor_natCast_div_natCast]; norm_cast

end Orion.Fips203
