# Commands

Always `--only` the target. Work files land in `extractions/`.

```sh
python scripts/extract.py --only <Target>
```

Logs: `extractions/charon-<Target>.log`, `extractions/aeneas-<Target>.log`.
Editable tree: `extractions/<Lib>/Model/<Target>/`.
Control copy: take one before you patch - [../extract-gap/commands.md](../extract-gap/commands.md).

## Post (Lean)

Edit `extractions/<Lib>/Model/<Target>/Funs.lean` (or other generated names only).
Do not add/remove/rename files. Do not touch committed `TypesExternal.lean` / `FunsExternal.lean` via this script; write those by hand under `libs/`.

Diff it against the control, one generated file at a time. `-L` labels the sides so the
result applies at `-p1`, which is how `extract.py` applies it (`git apply -p1` in `extractions/<Lib>/Model/<Target>`):

```sh
L=<Lib> T=<Target>; P=patches/post/<sorts-after-existing>.patch
# heading first, then the diff appended below it
diff -u -L a/Funs.lean -L b/Funs.lean \
  extractions/.control/$T/Funs.lean extractions/$L/Model/$T/Funs.lean >> $P
```

Names: `[a-z0-9][a-z0-9._-]*`; patches in a directory apply in sorted order, so a new one
must sort after the existing ones if it builds on them.

## Check before you re-extract

Seconds, no toolchain, in CI. Run it before paying for an extraction:

```sh
python scripts/extract.py --dry-run   # layout, a `Gap:` line on every patch, post `Targets:`
```

Re-extract `--only` to confirm the post-patch applies and the function has a body. One that
does not apply aborts the run - that is our own breakage, not a translation gap.

## Typecheck - required, not optional

Aeneas emitting Lean is not evidence that the Lean elaborates, and a `sorry` count is not
a typecheck. `lake build` covers you only once the target syncs (`tool-errors` or `clean`): it
sees `libs/`, and a `sorry` target is never synced there, so `<Lib>.Model.<Target>` does not exist
yet. Until then, typecheck the staging tree directly. `lean -o` only accepts files
under the repo root, so stage under the gitignored `extractions/.typecheck/`.

The `*External_Template.lean` files are the axiomatized boundary: rename them in the
scratch tree, do not fill them.

```sh
TC=extractions/.typecheck; L=<Lib> T=<Target>; S=extractions/$L/Model/$T; M=$L/Model/$T
rm -rf $TC; mkdir -p $TC/$M $TC/out/$M
cp $S/Funs.lean $S/Types.lean $TC/$M/
cp $S/TypesExternal_Template.lean $TC/$M/TypesExternal.lean
cp $S/FunsExternal_Template.lean  $TC/$M/FunsExternal.lean
# Scratch oleans first, and plain `lean`: `lake env` would put .lake/build's $L.Model.$T.* ahead.
export LEAN_PATH="$PWD/$TC/out:$(lake env printenv LEAN_PATH)"
for m in TypesExternal Types FunsExternal Funs; do
  lean -o $TC/out/$M/$m.olean $TC/$M/$m.lean || echo "FAILED $m"
done
```

Read it as:

- `declaration uses 'sorry'` at your function - the patch did not take.
- an error at your function - the body is wrong. Fix it; do not capture.
- errors anywhere else - re-run the same block with `S=extractions/.control/$T` and diff
  the two. Only a diagnostic that is *new* against that control is yours.

Known pre-existing in some `sorry` targets: Aeneas emits unfilled trait-impl fields as
bare `sorry` structure entries (`{ sorry sorry field := ... }`). That is a *parse* error,
not a `sorry` warning, and it aborts the file there, hiding everything below. To see past
it, typecheck a copy truncated above the trait impl.

Then prove the body is real rather than merely parseable - append to that truncated copy
and run `lean` on it, with the `LEAN_PATH` above:

```sh
#check @<full def name>
#print axioms <full def name>
```

`#check` must show the Aeneas signature. `#print axioms` must not list `sorryAx`; what it
does list is exactly the `Axioms:` line of your heading.
