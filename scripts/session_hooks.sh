#!/usr/bin/env bash
# Run once in a new clone; `scripts/test_changed.py` also runs it before the tests.
# Not from .claude/settings.json: the installer refuses an update that touches that file.
# Gives a clone the commit and push checks when nobody has set up its hooks.
#
# Not `core.hooksPath .githooks`: that also switches on post-checkout, which puts a
# plain clone back on main as if it were the live checkout. A hooks folder or a hook
# somebody chose is left alone. Without gitleaks the commit check would block every
# commit, so it is not installed and that is said.
set -u
cd "$(dirname "$0")/.." || exit 0
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
[ -f "$top/.githooks/pre-push" ] || exit 0
[ -z "$(git config --get core.hooksPath)" ] || exit 0
hooks=$(git rev-parse --path-format=absolute --git-path hooks)
mkdir -p "$hooks"

# A pointer, not a copy: the check finds the files beside it (the client list) and
# later edits to it reach this clone. A linked worktree uses the main checkout's.
point() {
  [ -e "$hooks/$1" ] && return
  cat >"$hooks/$1" <<HOOK
#!/bin/sh
main=\$(dirname "\$(git rev-parse --path-format=absolute --git-common-dir)")
exec "\$main/.githooks/$1" "\$@"
HOOK
  chmod +x "$hooks/$1"
}

has_gitleaks() {
  command -v gitleaks >/dev/null 2>&1 && return
  for one in "${GITLEAKS_PATH:-}" "$HOME/.local/bin/gitleaks" \
    /opt/homebrew/bin/gitleaks /usr/local/bin/gitleaks; do
    [ -n "$one" ] && [ -x "$one" ] && return
  done
  return 1
}

point pre-push
if [ ! -e "$hooks/pre-commit" ] && ! has_gitleaks; then
  echo "The commit check for secrets and client files is NOT installed: gitleaks is missing."
  echo "Install gitleaks, then run: bash scripts/session_hooks.sh"
else
  point pre-commit
fi
exit 0
