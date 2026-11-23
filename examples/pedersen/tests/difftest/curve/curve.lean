-- Curve differential test, Lean half. `Spec/Curve.lean` says dalek's scalars are `ZMod ell` and
-- its points a module over them. This half computes the scalar side, which Lean can evaluate,
-- and prints one line per point axiom, which Lean cannot: the Rust half (`main.rs`) prints the
-- same lines from dalek, and `keal check difftest` compares the two.
import Example.Spec.Curve
set_option autoImplicit false
open ZkSdk.Curve

/-- Edge values: 0, 1, 2, `ell - 1` (wraps on `+ 1`), and powers of 2 below `ell`. -/
def edges : List Nat := [0, 1, 2, ell - 1, 2 ^ 128, 2 ^ 252]

/-- A scalar as its natural number below `ell`. -/
def pr (s : Scalar) : String := toString s.val

#eval show IO Unit from do
  IO.println s!"ell: {ell}"
  for a in edges do
    for b in edges do
      let x : Scalar := a
      let y : Scalar := b
      IO.println s!"add {a} {b}: {pr (x + y)}"
      IO.println s!"sub {a} {b}: {pr (x - y)}"
      IO.println s!"mul {a} {b}: {pr (x * y)}"
  for a in edges do
    IO.println s!"inv {a}: {pr (a : Scalar)⁻¹}"

-- The point axioms: the Prop and instance axioms of `Spec/Curve.lean`, read from the module, so
-- a new one fails the diff until the Rust half checks it. `ell_prime` is arithmetic, not dalek.
open Lean Meta in
#eval show MetaM Unit from do
  let env ← getEnv
  let some m := env.getModuleIdx? `Example.Spec.Curve | throwError "no Example.Spec.Curve"
  let mut axioms := #[]
  for n in env.header.moduleData[m.toNat]!.constNames do
    let some (.axiomInfo a) := env.find? n | continue
    if n != ``ell_prime && ((← isProp a.type) || (← isInstance n)) then
      let some r ← findDeclarationRanges? n | throwError "no source range for {n}"
      axioms := axioms.push (r.range.pos.line, n)
  -- In source order (`constNames` is in hash order).
  for (_, n) in axioms.qsort (·.1 < ·.1) do
    IO.println s!"{n}: true"
