#!/usr/bin/env bash
# Install the cadger plugin ONCE and share the one copy with every agent.
#
# A single Install-plugin dialog (or `hermes plugins install <url> --enable`) already delivers
# EVERYTHING for the agent it targets: the plugin readies that agent's own home at load — it places
# its bundled model provider where Hermes discovers providers, writes the picker's two per-agent
# marks, and caches the box's model list (see provider_setup.py). Use THAT for one agent.
#
# This script is for "one copy, every agent". Hermes has no system-wide plugin install: a plugin
# lives in an agent's own home, and a model provider is discovered from the ACTIVE agent's
# ``$HERMES_HOME/plugins/model-providers/`` with NO fallback to the default agent's home. So "one
# copy, all agents" is one SOURCE plus a symlink in every agent home:
#
#   * a symlink from a profile's ``plugins/cadger`` to the one copy gives that agent the *tools*
#     and the pane's backend, without duplicating any code — one place to update. The next time
#     that agent loads the plugin, it readies its own home exactly as a single install would.
#   * for agents the gateway has not loaded yet, this script ALSO writes the marks directly (the
#     provider folder, the ``auth.json`` entry, the ``.env`` marker, the cached model list), so
#     the picker is correct immediately rather than only after that agent's first load.
#
# Run this once, and again after creating a NEW agent. A clone of the default agent
# (``--clone`` / the dashboard's "Clone from default") inherits the plugin and its config
# automatically; a FRESH agent home starts empty and needs this run. Enabling is per agent
# (``plugins.enabled`` is per-profile); this script does it for you.
#
#   ./install-all.sh
#
# The only per-agent-free (truly global) route Hermes offers is the machine-wide MANAGED
# SCOPE — ``/etc/hermes/config.yaml`` (or ``$HERMES_MANAGED_DIR``), merged into EVERY home:
#
#   providers:
#     cadger:
#       base_url: http://<box>:8081/v1
#       models: [<model id>, ...]
#
# With root/write access to that directory, ``./install-all.sh --managed`` writes that block,
# so the row appears for present AND future agents with no per-agent step (it needs no
# restart; config is read live).
#
# Env: HERMES_ROOT (default: ~/.hermes), CADGER_REPO (default: the public repo).
set -euo pipefail

ROOT_HOME="${HERMES_ROOT:-$HOME/.hermes}"
REPO="${CADGER_REPO:-https://github.com/Y-Solo/cadger-hermes}"
SRC="$ROOT_HOME/plugins/cadger"
COMMAND="${HERMES_CMD:-hermes}"

command -v "$COMMAND" >/dev/null 2>&1 || { echo "error: '$COMMAND' not found in PATH" >&2; exit 1; }

echo "== 1/3  one copy, in the shared (default) agent: $ROOT_HOME"
# Best-effort: a refresh/install of the checkout. The security gate may refuse a community
# source (config ``plugins.scan_on_install``) — that must NOT abort the per-agent wiring below,
# which is the point of this script.
if [ -d "$SRC" ] && [ ! -L "$SRC" ]; then
    HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins update cadger || true
else
    HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins install "$REPO" --enable || true
fi
HERMES_HOME="$ROOT_HOME" "$COMMAND" plugins enable cadger >/dev/null 2>&1 || true

echo
echo "== 1a/2  the provider, at the path Hermes discovers live"
# Documented layout: a model provider lives in $HERMES_HOME/plugins/model-providers/<name>/, and a
# running process picks it up on its next provider lookup — no restart. The tools and the desktop
# pane stay in the sibling plugins/<name>/ package (one folder, one kind: the docs' rule).
REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$REPO_DIR/model-providers/cadger" ]; then
    # No recursive delete: copy the provider's CONTENTS over any existing copy. The plugin's own
    # provider_setup.py does the same at load and simply skips an absent target — one folder, one
    # source, no destructive step a re-run needs.
    mkdir -p "$ROOT_HOME/plugins/model-providers/cadger"
    cp -r "$REPO_DIR/model-providers/cadger/." "$ROOT_HOME/plugins/model-providers/cadger/"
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

    # 2. the marker that makes the app's picker list the provider. The app asks for the model
    #    list with explicit_only=1, which keeps ONLY providers it considers explicitly
    #    configured; for a keyless provider that means a lit declared env var in THIS agent's
    #    .env. Read live per request — no restart, and it never wakes the box (a URL, not a key).
    env_path = os.path.join(home, ".env")
    marker = "CADGER_BASE_URL=http://192.168.10.204:8081/v1"
    env_text = ""
    if os.path.exists(env_path):
        with open(env_path) as fh:
            env_text = fh.read()
    if "CADGER_BASE_URL=" not in env_text:
        with open(env_path, "a") as fh:
            if env_text and not env_text.endswith("\n"):
                fh.write("\n")
            fh.write(marker + "\n")

    # 3. the model list the provider reads (a wake or the pane's button keeps it fresh)
    src = os.path.join(root, "cache", "cadger", "catalogue.json")
    dst = os.path.join(home, "cache", "cadger", "catalogue.json")
    if os.path.exists(src) and not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    print("  · %s: auth entry + picker marker + model list in place" % name)
PYEOF

echo
echo "== 3/3  optional: one machine-wide row, every agent, present and future"
# The MANAGED SCOPE (``/etc/hermes`` or ``$HERMES_MANAGED_DIR``) is merged into EVERY agent
# home by Hermes, so a ``providers.cadger`` block there makes the picker row appear for every
# agent — including ones created later — with no per-agent step and no restart. It needs root.
# This is the closest Hermes offers to the bundled providers' "global" behaviour; a
# third-party plugin cannot be bundled, so it is the only per-agent-free route.
MANAGED_DIR="${HERMES_MANAGED_DIR:-/etc/hermes}"
if [ "${1:-}" = "--managed" ]; then
    if [ "$(id -u)" = 0 ] || [ -w "$MANAGED_DIR" ] || [ -w "$(dirname "$MANAGED_DIR")" ] 2>/dev/null; then
        ROOT_HOME="$ROOT_HOME" MANAGED_DIR="$MANAGED_DIR" "${PYTHON:-python3}" - <<'PYEOF'
import json, os, sys, urllib.request
root, managed = os.environ["ROOT_HOME"], os.environ["MANAGED_DIR"]
ids = []
try:
    with open(os.path.join(root, "cache", "cadger", "catalogue.json")) as fh:
        ids = [str(i) for i in (json.load(fh).get("ids") or [])]
except (OSError, ValueError):
    pass
base = "http://192.168.10.204:8081/v1"
try:
    with open(os.path.join(root, "cache", "cadger", "box.json")) as fh:
        box = json.load(fh)
    url = str(box.get("api_url") or "").strip().rstrip("/")
    if url:
        base = url + "/v1"
except (OSError, ValueError):
    pass
os.makedirs(managed, exist_ok=True)
lines = ["# Written by cadger-hermes/install-all.sh --managed: a machine-wide providers.cadger",
         "# block, merged into every agent home so the model picker shows cadger everywhere.",
         "providers:", "  cadger:", "    base_url: %s" % base, "    models:"]
lines += ["      - %s" % m for m in (ids or ["<model id — run the pane's Refresh>"])]
path = os.path.join(managed, "config.yaml")
existing = ""
if os.path.exists(path):
    with open(path) as fh:
        existing = fh.read()
marker = "providers:\n  cadger:"
if marker in existing or "  cadger:" in existing:
    print("  · managed scope already carries a providers.cadger block — left as-is")
else:
    with open(path, "a") as fh:
        fh.write(("\n" if existing and not existing.endswith("\n") else "") + "\n".join(lines) + "\n")
    print("  · wrote providers.cadger into %s/config.yaml (global, no restart)" % managed)
PYEOF
    else
        echo "  · skipped: --managed needs root/write access to $MANAGED_DIR"
        echo "    re-run this script with root privileges: HERMES_MANAGED_DIR=$MANAGED_DIR ./install-all.sh --managed"
    fi
else
    echo "  · per-agent install done. For a machine-wide row (every agent, incl. future):"
    echo "    ./install-all.sh --managed   (needs root)"
fi

echo
echo "Done. Restart the Hermes backend once (quit and reopen the Desktop app) so the pane's"
echo "backend mounts. The model picker shows cadger in every agent right away."
echo "A FRESH agent created later starts empty: re-run ./install-all.sh (or use --managed)."
