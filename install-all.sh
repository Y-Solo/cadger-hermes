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
echo "== 1a/2  the provider, at the path Hermes discovers live"
# Documented layout: a model provider lives in $HERMES_HOME/plugins/model-providers/<name>/, and a
# running process picks it up on its next provider lookup — no restart. The tools and the desktop
# pane stay in the sibling plugins/<name>/ package (one folder, one kind: the docs' rule).
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$REPO_DIR/model-providers/cadger" ]; then
    mkdir -p "$ROOT_HOME/plugins/model-providers"
    rm -rf "$ROOT_HOME/plugins/model-providers/cadger"
    cp -r "$REPO_DIR/model-providers/cadger" "$ROOT_HOME/plugins/model-providers/cadger"
    echo "  · provider installed in $ROOT_HOME/plugins/model-providers/cadger"
fi

echo
echo "== 1b/2  register the provider with the model picker"
# Hermes lists a provider in the picker only when it looks authenticated: a key env var it can
# see, or an entry in auth.json. cadger has NO key (the box trusts the LAN, and the profile
# answers the auth question itself), so this writes a placeholder entry — the one thing a
# plugin cannot do for itself. Read live, so no restart.
"${PYTHON:-python3}" - "$ROOT_HOME" <<'PYEOF'
import json, os, sys, tempfile
home = sys.argv[1]
path = os.path.join(home, "auth.json")
data = {}
if os.path.exists(path):
    try:
        with open(path) as fh:
            data = json.load(fh)
    except ValueError:
        data = {}
provs = data.get("providers")
if not isinstance(provs, dict):
    provs = {}
    data["providers"] = provs
if "cadger" in provs:
    print("  · provider entry already present")
else:
    provs["cadger"] = {
        "provider": "cadger", "type": "api_key", "api_key": "***",
        "base_url": "http://192.168.10.204:8081/v1",
        "note": "cadger has no credential; this entry only tells Hermes the provider is usable",
    }
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".auth-")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)
    print("  · provider entry written to auth.json")
PYEOF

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
    # The PROVIDER and its model list are per agent home too: without these, that agent's model
    # picker shows NO cadger at all, whatever the tools do.
    mkdir -p "$profile/plugins/model-providers"
    ln -sfn "$ROOT_HOME/plugins/model-providers/cadger" "$profile/plugins/model-providers/cadger"
done
[ "$found" = 1 ] || echo "  (no profiles yet)"

echo
echo "== 2b/2  the picker's two files, in every agent home"
"${PYTHON:-python3}" - "$ROOT_HOME" <<'PYEOF'
import json, os, shutil, sys, tempfile

ENTRY = {"provider": "cadger", "type": "api_key", "api_key": "***",
         "base_url": "http://192.168.10.204:8081/v1",
         "note": "cadger has no credential; this entry only tells Hermes the provider is usable"}

root = sys.argv[1]
homes = [root] + [os.path.join(root, "profiles", n)
                  for n in sorted(os.listdir(os.path.join(root, "profiles")))] \
    if os.path.isdir(os.path.join(root, "profiles")) else [root]

for home in homes:
    if not os.path.isdir(home) or os.path.basename(home) == ".deleted":
        continue
    name = os.path.basename(home) if home != root else "default"

    # 1. the picker's credential gate: an entry in THAT agent's auth.json
    path = os.path.join(home, "auth.json")
    data = {}
    if os.path.exists(path):
        try:
            with open(path) as fh:
                data = json.load(fh)
        except ValueError:
            data = {}
    provs = data.get("providers")
    if not isinstance(provs, dict):
        provs = {}
        data["providers"] = provs
    if "cadger" not in provs:
        provs["cadger"] = ENTRY
        fd, tmp = tempfile.mkstemp(dir=home, prefix=".auth-")
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    # 2. the model list the provider reads (a wake or the pane's button keeps it fresh)
    src = os.path.join(root, "cache", "cadger", "catalogue.json")
    dst = os.path.join(home, "cache", "cadger", "catalogue.json")
    if os.path.exists(src) and not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    print("  · %s: auth entry + model list in place" % name)
PYEOF

echo
echo "Done. Restart the Hermes backend once (quit and reopen the Desktop app) so the pane's"
echo "backend mounts. The model picker shows cadger in every agent right away."
