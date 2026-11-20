/- The `Ed25519Compact` library.

   `Model/<Target>/`, one per targets.toml target: Charon + Aeneas output beside its
   hand-written `*External.lean` fills. The lakefile glob builds them; this root cannot import
   them, as two targets may declare the same external names. -/
