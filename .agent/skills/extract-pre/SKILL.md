---
name: extract-pre
description: >-
  Write a pre-extraction Rust patch so Charon/Aeneas emit a body. Use when
  extract-gap chooses the pre side, when authoring patches/pre/, or when an
  in-crate rewrite (cloned, bindings, Result wrapping) should unblock
  extraction. Prefers semantic fidelity to the Rust.
disable-model-invocation: true
---

# Pre-extraction

Edit vendor Rust so the next extract emits a body. The rewrite must be the same
ops on all inputs, or a documented totality change.

Invoked from [extract-gap](../extract-gap/SKILL.md) (preferred side), or
standalone when the gap is already classified as a Rust rewrite.

Commands: [commands.md](commands.md). Worked case: [examples.md](examples.md).

If you do not yet have a classified function, follow extract-gap first.

## Loop

1. Confirm the operational spec from the Rust (inputs, success, failure).
2. At most three distinct strategies, not three tweaks of one rewrite. `--only` that target, with `--local` so the vendor edit survives the extract ([commands.md](commands.md)).
3. Every pre-patch ships its own tests: `cargo test --locked` green in the crate (see [commands.md](commands.md)) **and** a test that exercises the rewritten item directly. See [Evidence](#evidence-the-suite-is-not-an-equivalence-proof). Any pre-existing failure must be listed in the heading with a reason; only when there is no other path. It must not drop an upstream test or change what one checks; if no strategy manages that, the gap goes to post.
4. Write `patches/pre/<repo>/<name>.patch` - heading (`Gap:` then prose) then the diff against the copy you took. `Gap:` is one line that completes "`<patch>` fixes ..." in the inventory. Run the `--dry-run` check ([commands.md](commands.md)), then re-extract without `--local` so `fetch.sh repos` applies it.
5. Confirm this function has a Lean body and nothing else went `no-lean`. In `docs/gap-report.md` (marked not for commit after an `--only` or `--local` run): the verdict is no worse, the `sorry` count is down or the function's template axiom is gone from section 3, and section 5 lists the patch as `pre`. The report has no per-function list: grep the generated Lean for the body. Typecheck via [extract-post/commands.md](../extract-post/commands.md) before reporting.

Stop and return to extract-gap for post when the next change trips "too strong".

## Too strong - stop, go Lean

Stop immediately (zero strategies) if the function belongs to an opaque dependency, or if
the error is "cannot type this opaque call" and the Rust is already a thin wrapper - except
when the call fails on a literal argument (e.g. a `b"..."` passed as `&'static [u8]`): name
the literal as a `const` of the same bytes, which Aeneas translates.

Stop after the current try if any of:

1. Changes observable output: bytes written, their order, lengths.
2. Changes which inputs succeed vs error, except turning a panic its callers already treated as fatal into a documented `Result`.
3. Changes a public signature of an in-scope item.
4. Reimplements an opaque dependency in-crate to avoid an opaque call.
5. Is longer than the original function and not a mechanical subset rewrite - unless it is the shared-helper case below.
6. Needs call-site edits in other modules - same exception.
7. The next idea is "write a different function Aeneas will like."

A good pre-patch is an in-crate equivalent (`.cloned()` -> `.map(|x| *x)`),
unblocks many functions, or is upstreamable.

### The shared-helper exception to 5 and 6

Rules 5 and 6 are about *semantic reach*, not line count. A rewrite that is
non-trivial and lands at three or more call sites should become **one
`pub(crate)` helper with its own tests, plus N call-site substitutions** - even
though that is longer than any one original function and does touch other
modules. It concentrates the judgment: a reviewer reads one function and one
test suite instead of N near-copies, and the mutation check below has a single
thing to bite on.

Trivial and mechanical stays inline: four sites of `.cloned()` -> `.map(|x| *x)`
need no helper.

### Helpers shared across patches

Such a helper lives in `patches/pre/<repo>/00-shared-helpers.patch` (sorts first), with
its test and mutation check; patches call it, never re-add it. A boundary helper is opaque
in `[defaults].opaque`: pre-patches apply repo-wide.

`fetch.sh repos` applies the series in order, so a later patch's context includes earlier
patches' lines: helpers go at the end of the file and of its test module.

## Evidence: the suite is not an equivalence proof

`cargo test --locked` catches regressions. It does not show that the original
and the rewrite agree: the crate's suite was written before this rewrite
existed, so nothing in it was chosen to tell them apart. Green is necessary,
not sufficient.

Ship, in the same patch:

1. A test that calls the rewritten item **directly**, covering every branch of
   it, with at least one success case and one failure case.
2. The **mutation check**: break the rewrite on purpose - flip a comparison,
   drop a branch, change a constant - and confirm the new tests fail. A test
   that still passes against a deliberately broken rewrite is evidence of
   nothing. Record the mutation and what it caught in the heading.

If the item has no branches and no failure mode (`.cloned()` -> `.map(|x| *x)`),
say so in the heading rather than manufacturing a negative case.

## Classes

Typical: `equiv-rewrite`, `totality`. `weaken` / `strengthen` refuse by default.
`hand-model` is not a pre-patch.

Heading: [extract-gap](../extract-gap/SKILL.md). `Gap:` then prose, no keyed block -
pre is the preferred side, so there is nothing to justify. Same thoroughness bar:
the failure, the rewrite, why it is the same ops.

## Forbid

- Patching opaque dependency crates.
- Treating `cargo test` green as permission to change observable output.
- Editing `libs/` or generated Lean; this skill only touches vendor Rust and `patches/pre/`.
