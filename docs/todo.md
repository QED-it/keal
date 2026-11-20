# TODO

## Potential improvements

### CI: save caches only from `main`

GitHub keeps 10 GB of caches per repo and evicts the least recently used. A new `test/` branch
restores `main`'s Mathlib cache off a partial key (its `repos.lock` and imports differ), tops it
up and saves its own copy, several GB each. A few test branches can evict `main`'s warm caches,
and the next branch starts cold.

Fix: save only on `main` (`github.ref_name == 'main'` on the save steps; projects push to their
own `main` too). The `lean` job restores `lean-deps`'s exact keys, so it then needs another
handoff on other branches, e.g. its own restore off the partial key plus the Mathlib top-up.
