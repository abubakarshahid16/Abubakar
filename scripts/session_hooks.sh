#!/usr/bin/env bash
# Run when a Claude Code session opens in the repository (.claude/settings.json).
# Gives a clone the commit and push checks when nobody has set up its hooks.
#
# Not `core.hooksPath .githooks`: that also switches on post-checkout, which puts a
# plain clone back on main as if it were the live checkout. A hooks folder or a hook
# somebody chose is left alone. Without gitleaks the commit check would block every
# commit, so it is not installed and the session is told.
set -u
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/..}" || exit 0
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
[ -f "$top/.githooks/pre-push" ] || exit 0
[ -z "$(git config --get core.hooksPath)" ] || exit 0
hooks=$(git rev-parse --path-format=absolute --git-path hooks)
mkdir -p "$hooks"
[ -e "$hooks/pre-push" ] || cp "$top/.githooks/pre-push" "$hooks/pre-push"
if [ ! -e "$hooks/pre-commit" ]; then
  if command -v gitleaks >/dev/null 2>&1 || [ -x "$HOME/.local/bin/gitleaks" ]; then
    cp "$top/.githooks/pre-commit" "$hooks/pre-commit"
  else
    echo "The commit check for secrets and client files is NOT installed: gitleaks is missing."
    echo "Install gitleaks, then: cp .githooks/pre-commit \"$hooks/pre-commit\""
  fi
fi
exit 0
