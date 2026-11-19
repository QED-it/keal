# Examples

## Totality: a `&mut self` check-then-update

A method checks its input, then updates the state, else returns an error and leaves the state
unchanged. Aeneas encodes `&mut self` + `Result<(), E>` as `(Result Unit E) × State`. A
post-patch that uses `fail assertionFailure` or `Option` for the error is `totality` and must
say so. Dropping the check is `weaken`; refuse.
