#!/usr/bin/env bash
# Usage: keal setup [toolchain|lean] - with none, both. After a repos.lock change,
# rm -rf the bumped vendor/ repos, then re-run.
#   toolchain ... vendor/ and the Charon + Aeneas binaries, rebuilt only when stale. Deletes the
#                 build trees unless KEEP_BUILD=1
#   lean ........ the Mathlib oleans, every target extracted into libs/, then `lake build`
# Prerequisites: rustup, elan, opam, GNU make 4.
set -euo pipefail

# The header comment is the help text.
help() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }
case "${1:-}" in -h | --help) help; exit 0 ;; esac

ROOT="${KEAL_ROOT:?keal: not inside a Keal project (run this as keal setup, in one)}"
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
OPAM_REPO=git+https://github.com/ocaml/opam-repository
OPAM_REPO_SHA=a96ccebff2155819efe18265917ffa160567d44a   # master, 2026-11-05
# One opam switch per pin, shared by projects.
OPAM_SWITCH="aeneas-${OPAM_REPO_SHA:0:7}"

# Homebrew's opam and gmake.
if [ "$(uname -s)" = Darwin ] && command -v brew >/dev/null 2>&1; then
  export PATH="$(brew --prefix)/bin:$(brew --prefix)/opt/make/libexec/gnubin:$PATH"
fi
# rustup's cargo, for Charon's pinned nightly.
export PATH="$HOME/.cargo/bin:$HOME/.elan/bin:$PATH"

# built_from REPO...: a hash of the REPOs' pins and pre-patches, and of setup_toolchain.
built_from() {
  {
    for repo in "$@"; do
      awk -v r="$repo" '$1 == r' repos.lock
      for patch in "patches/pre/$repo"/*.patch; do
        [ ! -f "$patch" ] || echo "$patch $(git hash-object "$patch")"
      done
    done
    declare -f setup_toolchain
  } | git hash-object --stdin
}

# current KEY BIN...: the BINs exist and the stamp beside them holds KEY.
current() {
  local key="$1" stamp
  stamp="$(dirname "$2")/.stamp"
  shift
  for bin in "$@"; do [ -x "$bin" ] || return 1; done
  [ "$(cat "$stamp" 2>/dev/null)" = "$key" ]
}

setup_toolchain() {
  MAKE="$(command -v gmake || command -v make)"

  echo "==> toolchain 1/5: fetch pinned sources"
  bash "$HERE/fetch.sh" repos
  want="$(tail -1 vendor/aeneas/charon-pin)"
  have="$(git -C vendor/charon rev-parse HEAD)"
  [ "$want" = "$have" ] || {
    echo "ERROR: charon is at $have, but aeneas's charon-pin wants $want: fix repos.lock" >&2
    exit 1
  }
  charon_key="$(built_from charon)"
  # Aeneas builds charon-ml from vendor/charon.
  aeneas_key="$(built_from charon aeneas) $OPAM_REPO_SHA"

  if current "$aeneas_key" vendor/aeneas/bin/aeneas; then
    echo "==> toolchain 2/5: skipped, Aeneas is current"
  else
    echo "==> toolchain 2/5: Aeneas deps in opam switch $OPAM_SWITCH"
    # An SDK newer than macOS declares pipe2 and dup3, which then crash at runtime.
    [ "$(uname -s)" != Darwin ] || export ac_cv_func_pipe2=no ac_cv_func_dup3=no
    opam repository list --all --short | grep -qx "$OPAM_SWITCH" \
      || opam repository add "$OPAM_SWITCH" "$OPAM_REPO#$OPAM_REPO_SHA" --dont-select
    opam switch list --short | grep -qx "$OPAM_SWITCH" \
      || opam switch create "$OPAM_SWITCH" ocaml-base-compiler.5.3.0 --repositories="$OPAM_SWITCH"
    eval "$(opam env --switch="$OPAM_SWITCH" --set-switch)"
    # unsafe-yes: also installs system deps, e.g. gmp.
    opam install --confirm-level=unsafe-yes \
      calendar.3.0.0 core_unix.v0.17.1 domainslib.0.5.2 dune.3.24.0 easy_logging.0.8.2 \
      menhir.20260209 ocamlformat.0.27.0 ocamlgraph.2.2.0 odoc.3.2.1 ppx_deriving.6.1.3 \
      ppx_deriving_hash.0.1.5 ppx_deriving_yojson.3.10.0 progress.0.5.0 unionFind.20250818 \
      visitors.20260520 yojson.3.0.0 zarith.1.14
  fi

  if current "$charon_key" vendor/charon/bin/charon vendor/charon/bin/charon-driver; then
    echo "==> toolchain 3/5: skipped, Charon is current"
  else
    echo "==> toolchain 3/5: build Charon"
    # Charon's Makefile runs `cargo fmt`.
    (cd vendor/charon && cargo --version >/dev/null && rustup component add rustfmt)
    "$MAKE" -C vendor/charon build-charon-rust
    echo "$charon_key" > vendor/charon/bin/.stamp
  fi

  echo "==> toolchain 4/5: symlink vendor/aeneas/charon to the pinned Charon"
  ln -sfn ../charon vendor/aeneas/charon

  if current "$aeneas_key" vendor/aeneas/bin/aeneas; then
    echo "==> toolchain 5/5: skipped, Aeneas is current"
  else
    echo "==> toolchain 5/5: build Aeneas"
    "$MAKE" -C vendor/aeneas build-bin-dir
    echo "$aeneas_key" > vendor/aeneas/bin/.stamp
  fi

  [ -n "${KEEP_BUILD:-}" ] || rm -rf vendor/charon/charon/target vendor/aeneas/src/_build \
    vendor/aeneas/tests/test_runner/_build
  echo "vendor/charon/bin/charon and vendor/aeneas/bin/aeneas are current"
}

setup_lean() {
  echo "==> lean 1/3: fetch the Mathlib oleans"
  bash "$HERE/fetch.sh" mathlib
  echo "==> lean 2/3: extract every target into libs/"
  "$KEAL_PYTHON" -m keal extract --no-report
  echo "==> lean 3/3: lake build"
  lake build
}

# Report unused Lean toolchains.
report_unused_lean() {
  command -v elan >/dev/null || return 0
  out="$(elan toolchain gc 2>/dev/null)" || return 0
  case "$out" in
    "No unused toolchains"*) ;;
    *) printf '%s\nelan toolchain gc --delete removes the unused ones\n' "$out" ;;
  esac
}

case "${1:-}" in
  toolchain) setup_toolchain ;;
  lean) setup_lean ;;
  "") setup_toolchain; setup_lean ;;
  *) echo "usage: keal setup [toolchain|lean]" >&2; exit 2 ;;
esac
report_unused_lean
