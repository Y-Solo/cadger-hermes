#!/bin/sh
# =============================================================================
# install-all.sh — install BOTH cadger Hermes plugins for every agent profile.
#
# Hermes has no native "install for all profiles" command: a plugin lives in
# each agent's own home (profiles/<name>/plugins/). This script simply runs the
# normal Hermes installer once per profile with the two documented GitHub URLs:
#
#   plugin   (kind: standalone)      .../cadger-hermes/tree/main/plugin
#   provider (kind: model-provider)  .../cadger-hermes/tree/main/provider
#
# It never edits auth.json or .env: settings (URL, MAC, wake timeout) live in
# each plugin's config_schema and the token is stored through Hermes' own
# provider auth (Comptes/Auth) or its secret setting (CADGER_TOKEN).
#
# Usage:
#   ./install-all.sh                 every profile found under $HERMES_HOME/profiles
#   HERMES_HOME=/path ./install-all.sh   another root (default: ~/.hermes)
# =============================================================================
set -eu

ROOT="${HERMES_HOME:-$HOME/.hermes}"
REPO="${CADGER_REPO:-https://github.com/Y-Solo/cadger-hermes}"
PLUGIN_URL="$REPO/tree/main/plugin"
PROVIDER_URL="$REPO/tree/main/provider"
COMMAND="${HERMES_CMD:-hermes}"

command -v "$COMMAND" >/dev/null 2>&1 || { echo "error: '$COMMAND' not found in PATH" >&2; exit 1; }

install_for() {
    label="$1"
    home="$2"
    echo "== $label ($home)"
    if [ -d "$home" ] || [ "$home" = "$ROOT" ]; then
        HERMES_HOME="$home" "$COMMAND" plugins install "$PLUGIN_URL" --enable --yes-deps 2>&1 || \
            echo "  (plugin install returned non-zero: is it already installed? update it with 'hermes plugins update cadger')"
        HERMES_HOME="$home" "$COMMAND" plugins install "$PROVIDER_URL" --enable --yes-deps 2>&1 || \
            echo "  (provider install returned non-zero: is it already installed?)"
    fi
}

install_for "default" "$ROOT"
if [ -d "$ROOT/profiles" ]; then
    for profile in "$ROOT"/profiles/*/; do
        [ -d "$profile" ] || continue
        name="$(basename "${profile%/}")"
        [ "$name" = ".deleted" ] && continue
        install_for "$name" "${profile%/}"
    done
fi

cat <<'EOF'

Done. For each agent, open Settings > Plugins > cadger and set:
  - PC gaming URL   (http://<PC-IP>:8081)
  - API token       (printed by the cadger installer on the PC gaming)
  - Wake MAC        (the PC gaming's wired NIC)
and paste the same token in the Accounts/Auth screen of the cadger provider
(or export CADGER_URL and CADGER_TOKEN in the environment shared by Hermes).

A newly created agent profile starts empty: re-run this script after creating one.
EOF
