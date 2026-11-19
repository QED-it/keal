# Commands

Always `--only` the target. Work files land in `extractions/`.

```sh
python scripts/extract.py --only <Target>
```

Logs: `extractions/charon-<Target>.log`, `extractions/aeneas-<Target>.log`.
Editable tree: `extractions/<Lib>/Model/<Target>/` - what each of its post-patches
was applied to, and what gets scanned and synced.

## Keep a control

`extract.py` applies post-patches in place, so the unpatched Aeneas output is
gone once you re-run. Take a copy *before* you add a patch; it is what "no new
diagnostic" is measured against, and what you diff to author the patch.

```sh
L=<Lib> T=<Target>
python scripts/extract.py --only $T
mkdir -p extractions/.control && cp -r extractions/$L/Model/$T extractions/.control/$T
```

`extractions/` is gitignored, so the control never lands in a commit.

## Find the pair

The extract names are mangled. Do not use the hand-written specs' names as an index.

1. Start from the Rust item or from the Aeneas/Charon log (`Could not translate ...::name`, plus the `Source:` span).
2. In `extractions/<Lib>/Model/<Target>/Funs.lean` and `Types.lean`, grep the Rust method name or the `Source: '.../<file>.rs', lines N` comment.
3. The last Lean path component is usually the Rust method name.

The heading's `Gap:` on a post-patch is neither that comment's `[crate::...::name]` nor the
log's `Name pattern:` line - both are spelled differently. It is the name in the Aeneas
`... '<name>' because of previous error` line, copied exactly, so the inventory's patch list
greps straight back to the log. Nothing checks it - `gap_report` prints `Gap:` but reads no
logs - so a near-miss is silent. Copy it, do not retype it.

```sh
grep "because of previous error" extractions/aeneas-$T.log
```

Traps:

- Aeneas sometimes emits a named `sorry` def and sometimes only a bare `sorry` in the trait-impl structure. No named def still means that Rust item; the log span is the join.
- `FunsExternal_Template` names opaque callees (the dependency's function), not the crate's wrapper. Those are not the function under repair.

## Check before you re-extract

Seconds, no toolchain, in CI. Run it on any patch before paying for an extraction:

```sh
python scripts/extract.py --dry-run   # layout, a `Gap:` line on every patch, post `Targets:`
```

## `targets.toml` only

Edit `targets.toml` (`start_from`, `opaque`, `exclude`, `include`, `*_extra`). No patch. Re-extract `--only`.
