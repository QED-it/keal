-- Bridge verification: the Aeneas-extracted solana-zk-sdk types reduce, through the
-- hand-written TypesExternal bridge, to the trusted interface in Example.Spec.Curve - i.e.
-- the extracted code is typed against the axiomatized curve, not against fresh axioms.
--
-- Every line here observes generated output (`Types.lean`), so each catches extraction
-- drift.
import Example.Model.PedersenSlice.Types

open ZkSdk

/-- The extracted Pedersen commitment type *is* the trusted Ristretto group. -/
example : solana_zk_sdk.encryption.pedersen.PedersenCommitment = Curve.Point := rfl

/-- The extracted Pedersen opening type *is* the trusted scalar field. -/
example : solana_zk_sdk.encryption.pedersen.PedersenOpening = Curve.Scalar := rfl

/-- As in Rust: the commitment is a dalek point. -/
theorem commitment_eq_point :
    solana_zk_sdk.encryption.pedersen.PedersenCommitment
      = curve25519_dalek.ristretto.RistrettoPoint := rfl
