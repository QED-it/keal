#!/usr/bin/env bash
# Usage: keal fetch repos | mathlib
#   repos ..... vendor/: the repos.lock commits, shallow, with patches/pre/<name>/ applied. Clones
#               only a missing checkout (one off its pin would lose its builds to a re-clone) and
#               resets the rest, dropping edits to tracked files.
#   mathlib ... the Mathlib oleans our sources and the Aeneas backend import
set -euo pipefail

# The header comment above is the help text.
help() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }
case "${1:-}" in -h | --help) help; exit 0 ;; esac

# The project, from keal (keal/project.py).
ROOT="${KEAL_ROOT:?keal: not inside a Keal project (run this as keal fetch, in one)}"
VENDOR="$ROOT/vendor"
AENEAS_LEAN="$VENDOR/aeneas/backends/lean"

usage() { echo "usage: keal fetch repos | mathlib" >&2; exit 2; }

# The reset drops the last run's patches but keeps untracked builds. `git apply` is
# all-or-nothing; --index stages new files too, so `git reset --hard` undoes every patch.
apply_patches() {
  git -C "$1" reset -q --hard
  for patch in "$ROOT/patches/pre/$2"/*.patch; do
    [ -f "$patch" ] || continue
    git -C "$1" apply --index -p1 "$patch"
    echo "ok   $2: applied $(basename "$patch")"
  done
}

fetch_repos() {
  [ "$#" = 0 ] || usage
  mkdir -p "$VENDOR"
  while read -r name url sha; do
    case "$name" in "" | \#*) continue ;; esac
    dir="$VENDOR/$name"
    if [ ! -e "$dir" ]; then
      echo "fetch $name @ $sha"
      git init -q "$dir"
      git -C "$dir" remote add origin "$url"
      git -C "$dir" fetch -q --depth 1 origin "$sha"
      git -C "$dir" checkout -q FETCH_HEAD
    fi
    have="$(git -C "$dir" rev-parse -q --verify HEAD 2>/dev/null || true)"
    if [ "$have" != "$sha" ]; then
      echo "error: vendor/$name is at ${have:-no commit}, not its pin: rm -rf it, then re-run" >&2
      exit 1
    fi
    echo "ok   $name @ $sha"
    apply_patches "$dir" "$name"
  done < "$ROOT/repos.lock"
}

# Our own sources are tracked; the Aeneas backend's are not.
lean_sources() {
  git -C "$ROOT" ls-files '*.lean' | while IFS= read -r file; do
    printf '%s\n' "$ROOT/$file"
  done
  # After a build, the backend's .lake holds all of Mathlib's sources.
  find "$AENEAS_LEAN" -name .lake -prune -o -name '*.lean' -type f -print
}

list_mathlib_imports() {
  lean_sources |
    while IFS= read -r file; do
      # Including the module-system forms `public import` and `import all`.
      awk '
        /^[[:space:]]*([a-z]+[[:space:]]+)*import[[:space:]]/ {
          sub(/[[:space:]]*--.*/, "")
          sub(/^[[:space:]]*([a-z]+[[:space:]]+)*import[[:space:]]+(all[[:space:]]+)?/, "")
          if ($1 == "Mathlib" || $1 ~ /^Mathlib(\.[A-Za-z0-9_]+)+$/) {
            print $1
          }
        }
      ' "$file"
    done |
    LC_ALL=C sort -u
}

fetch_mathlib() {
  export PATH="$HOME/.elan/bin:$PATH"
  if [ ! -d "$AENEAS_LEAN" ]; then
    echo "error: $AENEAS_LEAN is missing: run keal fetch repos first" >&2
    exit 1
  fi

  modules=()
  while IFS= read -r m; do modules+=("$m"); done < <(list_mathlib_imports)
  # With no modules, `cache get` would fetch all of Mathlib.
  [ "${#modules[@]}" -gt 0 ] || { echo "error: no Mathlib imports found" >&2; exit 1; }
  echo "Fetching Mathlib cache for:"
  printf '  %s\n' "${modules[@]}"
  (cd "$ROOT" && lake exe cache get "${modules[@]}")
}

case "${1:-}" in
  repos) shift; fetch_repos "$@" ;;
  mathlib) shift; [ "$#" = 0 ] || usage; fetch_mathlib ;;
  *) usage ;;
esac
