-- `core`'s bodies for the defaults the template `targets.toml` makes opaque. `keal extract`
-- writes them into a new `FunsExternal.lean` in place of their axioms. One fill per
-- paragraph: no blank line inside one.

@[trait_default, rust_fun "core::ops::range::RangeBounds::contains"]
def core.ops.range.RangeBounds.contains.default {Self T U : Type _}
    (rb : core.ops.range.RangeBounds Self T) (ordTU : core.cmp.PartialOrd T U)
    (ordUT : core.cmp.PartialOrd U T) (self : Self) (item : U) : Result Bool := do
  let s ← rb.start_bound self
  let lo ← (match s with
    | .Included a => ordTU.le a item
    | .Excluded a => ordTU.lt a item
    | .Unbounded => ok true : Result Bool)
  if !lo then ok false else
  let e ← rb.end_bound self
  match e with
    | .Included b => ordUT.le item b
    | .Excluded b => ordUT.lt item b
    | .Unbounded => ok true

@[trait_default, rust_fun "core::ops::range::RangeBounds::is_empty"]
def core.ops.range.RangeBounds.is_empty.default {Self T : Type _}
    (rb : core.ops.range.RangeBounds Self T) (ord : core.cmp.PartialOrd T T) (self : Self) :
    Result Bool := do
  let s ← rb.start_bound self
  let e ← rb.end_bound self
  let nonEmpty ← (match s, e with
    | .Unbounded, _ => ok true
    | _, .Unbounded => ok true
    | .Included a, .Included b => ord.le a b
    | .Included a, .Excluded b | .Excluded a, .Included b | .Excluded a, .Excluded b =>
      ord.lt a b : Result Bool)
  ok (!nonEmpty)
