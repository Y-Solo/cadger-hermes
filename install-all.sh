#!/usr/bin/env bash
# Install the cadger plugin ONCE and share it with every agent.
#
# Hermes has no system-wide plugin install: a plugin lives in an agent's own home. But two
# things make "one copy, all agents" possible:
#
#   * a copy in the DEFAULT agent's home (``$HERMES_HOME/plugins``) is already scanned by
#     every profile's *provider* discovery and by the dashboard — so the model picker shows
#     cadger in every agent, present and future, with no per-agent work;
#   * a symlink from a profile's ``plugins/cadger`` to that one copy makes the *tools* (and
#     the pane's backend) available there too, without duplicating any code — one place to
#     update.
#
# Run this once, and again after creating an agent. Enabling is per agent (``plugins.enabled``
# is per-profile in Hermes); this script does it for you.
#
#   ./install-all.sh
#
# Env: HERMES_ROOT (default: ~/.hermes), CADGER_REPO (default: the public repo).
set -euo pipefail

ROOT_HOME="${HERMES_ROOT:-$HOME/.hermes}"
REPO="${CADGER_REPO:-https://github.com/Y-Solo/cadger-hermes}"
SRC="$ROOT_HOME/plugins/cadger"
COMMAND="${HERMES_CMD:-hermes}"

command -v "$COMMAND" >/dev/null 2>&1 || { echo "error: '$COMMAND' not found in PATH" >&2; exit 1; }

echo "== 1/2  one copy, in the shared (default) agent: $ROOT_HOME"
if [ -d "$SRC" ] && [ ! -L "$SRC" ]; then
    HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins update cadger \
        || HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins install "$REPO" --enable
else
    HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins install "$REPO" --enable
fi
HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins enable cadger >/dev/null 2>&1 || true

echo
echo "== 2/2  share it with every agent under $ROOT_HOME/profiles"
shopt -s nullglob
found=0
for profile in "$ROOT_HOME"/profiles/*/; do
    name="$(basename "${profile%/}")"
    [ "$name" = ".deleted" ] && continue
    found=1
    mkdir -p "$profile/plugins"
    # Replace a real copy with the shared symlink; keep the old one aside, never destroy it.
    if [ -e "$profile/plugins/cadger" ] && [ ! -L "$profile/plugins/cadger" ]; then
        mv "$profile/plugins/cadger" "$profile/plugins/.cadger.backup-$(date +%s)"
        echo "  · $name: moved its own copy aside, now linked"
    else
        echo "  · $name: linked"
    fi
    ln -sfn "$SRC" "$profile/plugins/cadger"
    HERMES_HOME="${profile%/}" "$COMMAND" plugins enable cadger >/dev/null 2>&1 || true
done
[ "$found" = 1 ] || echo "  (no profiles yet)"

echo
echo "Done. Restart the Hermes backend once (quit and reopen the Desktop app, or"
echo "  systemctl --user restart hermes-gateway.service) so the pane's backend mounts."
echo "The model picker shows cadger in every agent right away."
