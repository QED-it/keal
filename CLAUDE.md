# Keal

The `keal` command: Charon + Aeneas orchestrated for Rust -> Lean 4 verification. `src/keal/` is
the package, `src/keal/template/` the files `keal bootstrap` writes into a new project (a
`dot-` prefix there stands for a leading `.`), `examples/ml-kem-compress/` a complete project,
the tutorial's. The README covers all three.

## Working style

Be compact. No redundant or trivial info.

Plain ASCII punctuation in all prose and docs: `-` not an em dash, `->` not an arrow.

Never add a `Co-Authored-By` trailer or any Claude/AI attribution to commits or PRs.

## Testing

`pip install -e .` once, then:

```sh
python -m unittest discover tests
```

The tests need no toolchain. A change to the pipeline itself is tested end to end in
`examples/ml-kem-compress/`, or with a bootstrap in a scratch project in `scratch/`: README
"Developing Keal".

## Code

`src/keal/README.md` maps the commands to the modules. `src/keal/*.py` have no dependencies
beyond the stdlib. Lint config is `ruff.toml`; CI runs the same check. After heavy edits, lint
with ruff (via `uvx`, so nothing is installed):

```sh
uvx --from 'ruff==0.16.7' ruff check src tests
```
