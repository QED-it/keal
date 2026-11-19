# Commands

Always `--only` the target. Work files land in `extractions/`.

```sh
python scripts/extract.py --only <Target>
```

Edit `vendor/<repo>/...` only after `scripts/fetch.sh repos` (extract.py runs this). Every
extract.py run resets `vendor/` to its pin + the committed pre-patches, discarding local
edits. While trying a strategy, extract with `--local`, which skips `fetch.sh repos` so the
edit survives; such a run's report, `docs/gap-report.md`, is marked not for commit.

```sh
python scripts/extract.py --only <Target> --local
```

```sh
# in the crate, vendor/<repo>/<crate>
cargo test --locked
```

Zero failures required unless the heading documents each failure and why it is unavoidable.

Copy each file you are about to edit aside first; that copy is what you diff against.
`fetch.sh repos` has already applied the committed pre-patches to the checkout, so a diff
taken this way contains only your delta.

```sh
R=vendor/<repo>; F=src/<file>.rs   # F relative to the repo
mkdir -p extractions/.control/$(dirname $F) && cp $R/$F extractions/.control/$F
# edit $R/$F
P=patches/pre/<repo>/<sorts-after-existing>.patch
# heading first, then the diff appended below it
diff -u -L a/$F -L b/$F extractions/.control/$F $R/$F >> $P
```

`-L` labels the sides so the result applies at `-p1`, which is how `fetch.sh repos` applies
it (`git apply -p1` in `vendor/<repo>`). Several files: append one diff per file.

Names: `[a-z0-9][a-z0-9._-]*`, lexicographic; patches apply in sorted order, so a new one
must sort after the existing ones if it builds on them.

Check the patch before paying for an extraction - seconds, no toolchain, also in CI. It
validates the layout (`patches/pre/<repo in repos.lock>/*.patch`) and that every patch, both
sides, carries a `Gap:` line:

```sh
python scripts/extract.py --dry-run
```

Re-extract without `--local` so `fetch.sh repos` resets the checkout and applies the new
pre-patch; the edit now lives only in the patch. It applies all-or-nothing: a patch
broken by upstream drift fails the run rather than half-patching a checkout that outlives it.
