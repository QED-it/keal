---
name: extract-gap
description: >-
  Investigate one Rust function that Charon/Aeneas did not extract cleanly,
  classify the failure, then close it with a patch. Prefers a pre-extraction
  (Rust) patch; falls back to post-extraction (Lean) only when pre is too
  strong. Use when pointed at this skill, when a generated Lean def is sorry,
  or when an Aeneas/Charon log names a dropped or untranslated function.
disable-model-invocation: true
---

# Extract gap

The extract models the Rust. The spec is not a source of bodies.

One function per run, or one cluster that shares a single Aeneas/Charon error
(e.g. several wrappers failing on the same call). Not a whole target. Not a toolchain bump.

Success: that function has a Lean body that typechecks, the rest of the target is
no worse, and the patch heading is a self-contained record of why the patch
exists (the failure, tries, tests).

Shared commands: [commands.md](commands.md).

Side skills (read and follow the one you take):

- Pre-extraction (preferred): [../extract-pre/SKILL.md](../extract-pre/SKILL.md)
- Post-extraction (fallback): [../extract-post/SKILL.md](../extract-post/SKILL.md)

## Loop

1. Read the Rust, the Aeneas/Charon log, and the generated `sorry`. Join them via the Aeneas `Source:` comment and the log's name pattern, not via the hand-written specs (see [commands.md](commands.md)). Do not open those yet.
2. Write an operational spec from the Rust: inputs, success (state + return), failure (error, state unchanged?).
3. Classify: language feature, opaque-boundary typing, toolchain crash, or algorithm outside the subset.
4. Try a `targets.toml` cut first (`start_from` / `opaque` / `exclude` / `include`).
5. Follow [extract-pre](../extract-pre/SKILL.md). Prefer a pre-extraction patch.
6. If extract-pre stops as too-strong, follow [extract-post](../extract-post/SKILL.md).
7. Write the patch (heading, then the diff), run the no-toolchain check ([commands.md](commands.md)), re-extract `--only`, confirm this function has a body and nothing else went `no-lean`.
8. Read `docs/gap-report.md` - after an `--only` run it is marked not for commit; commit only a full run's. Check the target: verdict no worse, `sorry` count down or the function's axiom gone from section 3, and your patch listed in section 5 (post: not as **not applied**). Step 9 confirms it is this function.
9. Typecheck ([extract-post/commands.md](../extract-post/commands.md)). Required after either side. The function must elaborate; `#print axioms` must not list `sorryAx` and must match the heading's `Axioms:`; no diagnostic may be new against the control copy ([commands.md](commands.md)). A `sorry` count and a clean Aeneas log are not a typecheck - run this before you report.

## Classes

| Class | Meaning | Record as |
|---|---|---|
| `equiv-rewrite` | Same ops on all inputs | not a deviation |
| `replay` | Lean body is the Rust call Aeneas failed to emit | not a deviation if literals/ops match |
| `totality` | Panic / `Result` / `Option` channel changed | record the paths |
| `boundary` | Identified with a trusted interface | once per boundary, not per wrapper |
| `hand-model` | Body is the spec, or a new implementation | max; user must approve |
| `weaken` / `strengthen` | Dropped or extra guard, different absorb | refuse by default |

## Heading

The heading is the record of why this patch exists. A reviewer should not need
the chat. Thorough: the failure, what you tried, why this side, why the body is
the Rust. Compact: facts, not narration. No extra headings.

A post patch opens with this block, above the diff:

```
Gap: <the function exactly as the Aeneas log names it>
Targets: <the targets it applies to, comma-separated>
Error: <Aeneas/Charon failure; include the mismatch if there is one>
Why not the other side: <the Rust tries and why they were too-strong - this is
  the field that justifies leaving pre>
Tests: <the CI checks that bind the Lean, and whether `lake build` compiles it>
Upstreamable: yes | no
Axioms: unchanged | <what>
```

A pre patch is `Gap:` then prose covering the same ground - the failure, the
rewrite, why it is the same ops, the tests. It carries no other key: pre is the
preferred side, so there is nothing to justify, `patches/pre/` already says the
side, and the Lean-side fields describe an extraction it has not been through.

`Gap:` and `Targets:` are read by the pipeline: `extract.py` requires a `Gap:` line on every
patch and applies a post patch to each target on its `Targets:` line; `gap_report` prints both.

On post, `cargo test` can neither pass nor fail on a patch that edits Lean - say
what checks it and what does not. See
[extract-pre](../extract-pre/SKILL.md#evidence-the-suite-is-not-an-equivalence-proof)
and [extract-post](../extract-post/SKILL.md#evidence-typechecking-is-not-an-equivalence-proof).

`Error` and `Why not the other side` may wrap a few lines when the evidence
needs it. On post, that includes the type mismatch and the `const` / `static`
tries. Do not compress those into a slogan.

If this heading outgrows a short block, stop and ask before moving it to a file of its own.

## Forbid

- Opening the hand-written specs first and copying names into the extract.
- Extracting every target while iterating.
- One giant patch that hides several judgments.
- Excluding the function to get a green verdict.
- Iterating on a tens-of-MB llbc: one attempt, then report.
- Reporting a body as done on a `sorry` count, a diff, or the Aeneas log alone. Typecheck it.
