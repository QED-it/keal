---
name: extract-post
description: >-
  Write a post-extraction Lean patch that replays the Rust call Aeneas failed
  to emit, or fill a committed FunsExternal / TypesExternal boundary. Use when
  extract-gap falls back from pre, when authoring patches/post/, or when a
  generated Lean def is sorry at an opaque dependency call. Prefers semantic
  fidelity to the Rust.
disable-model-invocation: true
---

# Post-extraction

Replay the Rust call in extracted Lean. The spec is not a source of bodies.

Invoked from [extract-gap](../extract-gap/SKILL.md) after pre is too-strong, or
standalone when the gap is already classified as Lean-side.

Commands: [commands.md](commands.md). Worked cases: [examples.md](examples.md).

If you do not yet have a classified function, follow extract-gap first. Prefer
[extract-pre](../extract-pre/SKILL.md) when the rewrite is still an in-crate
equivalent.

## Loop

1. Confirm the operational spec from the Rust (inputs, success, failure).
2. Replay the Rust call in a post-patch, or fill committed `FunsExternal` / `TypesExternal` if this symbol is the designated boundary.
3. Write `patches/post/<name>.patch` - heading (the keyed block) then the diff against the control. `Gap:` is the function as the Aeneas log prints it, exact and copied; the inventory prints it and nothing checks it, so a typo is silent.
4. Run the no-toolchain check ([commands.md](commands.md)), then re-extract `--only` to confirm it applies and the function has a body.
5. In `docs/gap-report.md` (marked not for commit after an `--only` run): section 5 lists your patch under `post`, not as **not applied**; the target's `Post-patches` count includes it, and its `sorry` count is down by what the patch filled.
6. Typecheck ([commands.md](commands.md)). The function must elaborate; `#print axioms` must not list `sorryAx` and must match the heading's `Axioms:`; no diagnostic may be new against the control copy. A `sorry` count and a clean Aeneas log are not a typecheck - run this before you report.

## Evidence: typechecking is not an equivalence proof

Same bar as [extract-pre](../extract-pre/SKILL.md), and for the same reason: the
Lean body *claims* to be the Rust call, and nothing checks that claim for you.
`#print axioms` shows what the body rests on, not that it is right, and the
typecheck only shows it elaborates.

What the machine checks: that the patch applies to each target on its `Targets:` line;
one that does not apply stops the extraction.

What only you check: that the body *is* the Rust call. Read the Rust call, record its
literals, operations, order and error paths in the heading, and state
what builds it: a target that syncs (`tool-errors` or `clean`) has its patched Lean
compiled by CI's `lake build`; a `sorry` target is never synced, so its patched
Lean elaborates only by hand ([commands.md](commands.md)).

A post-patch whose observable cannot be *stated* at all is a `hand-model`, not a
`replay`. Say so and get the user's approval.

## Too strong - refuse

Refuse if any of:

1. The body is a hand-written spec function, unless the user approved `hand-model` in this session.
2. A guard is dropped or an error is swallowed.
3. A new `axiom` appears in generated `Funs.lean`.
4. Templates are patched when `FunsExternal` / `TypesExternal` is the hole.

## Classes

Typical: `replay` (literals/ops match the Rust), `boundary` (once per trusted
interface, not per wrapper), `totality` (panic / `Result` / `Option` channel
changed; record the paths). `hand-model` is max and needs user approval.
`weaken` / `strengthen` refuse by default.

Heading: [extract-gap](../extract-gap/SKILL.md). The keyed block is the post
format; `patches/post/` already says the side. A post patch exists only because
no pre-patch worked, so `Why not the other side` must record the Rust tries and
why they were too-strong; that is what justifies leaving the preferred side.
Same thoroughness bar: the failure, the attempts, why the Lean body is the Rust
call.
`Tests:` names whether `lake build` reaches the patched Lean - a `cargo test` line
alone cannot pass or fail on a patch that edits Lean.

## Forbid

- Editing `libs/**/{Types,Funs,TypesExternal_Template,FunsExternal_Template}.lean`.
- Editing `libs/` generated files (the next sync overwrites them). Edit `extractions/<Lib>/Model/<Target>/`.
- Capturing `TypesExternal.lean` / `FunsExternal.lean` as a post-patch (not generated).
- Patching opaque dependency crates.
- Reporting a body as done on a `sorry` count, a diff, or the Aeneas log alone. Typecheck it.
