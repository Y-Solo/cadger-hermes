# cadger for Hermes

One plugin, everything cadger: the box's **models in the model picker**, a chat that
**wakes the sleeping box** (Wake-on-LAN + cold-start wait) with **no key and no relay**,
the box's **whole API as agent tools** (read and write), and a **desktop pane** with a
**native settings form**.

## Install

One URL. In the Desktop app: **Settings ▸ Plugins ▸ Install plugin** →

```
https://github.com/Y-Solo/cadger-hermes
```

or on the CLI:

```bash
hermes plugins install Y-Solo/cadger-hermes
hermes plugins enable cadger
```

Then, for the pane: **Capabilities ▸ Plugins** → turn on the desktop half (it is opt-in).

### For every agent (one copy)

Hermes has no system-wide plugin install — a plugin lives in an agent's own home, and a
**model provider is discovered from the active agent's** `$HERMES_HOME/plugins/model-providers/`
(per agent, no root fallback). So "one copy, all agents" means one **source** with a symlink in
every agent home:

- a **symlink** from a profile's `plugins/cadger` to the one copy makes the **tools** (and the
  pane's backend) available there, with no duplicated code and one place to update;
- a **symlink** from the profile's `plugins/model-providers/cadger` to that same copy's provider
  folder is what makes the **model picker** show cadger in that agent — provider discovery reads
  the active agent's home, so this is required **per agent, present and future**;
- only the **desktop pane** is genuinely global: the app materializes it once, app-level.

`./install-all.sh` does all of this for every existing agent:

```bash
git clone https://github.com/Y-Solo/cadger-hermes && cd cadger-hermes && ./install-all.sh
```

**Re-run it after creating a new agent** — a fresh profile home starts empty, so a brand-new
agent has neither the tools nor the picker row until the script runs again. (An agent created
by **cloning** the default — `hermes profile create x --clone`, or the dashboard's *Clone from
default* — inherits the plugin and its config automatically; only a **fresh** home needs the
re-run.) Enabling stays per agent (Hermes' own rule), which the script handles. Restart the
backend once so the pane's backend mounts.

### The one global route (needs root)

Hermes has no global install for a **third-party** plugin, and its two genuinely-global routes
are closed to one: a **bundled** provider ships inside the Hermes repo (a plugin cannot and
should not edit core), and a **pip entry-point** provider is found only at process start (a
restart). The one route left is the machine-wide **managed scope** — `/etc/hermes/config.yaml`
(or `$HERMES_MANAGED_DIR`), which Hermes merges into **every** agent home, present and future:

```bash
./install-all.sh --managed        # needs root/write access to $HERMES_MANAGED_DIR
```

It writes a `providers.cadger` block (endpoint + the cached model list). Because the picker's
credential gate accepts a `providers.<slug>` block as readily as an `auth.json` entry, that one
block makes the row appear for **every agent, including ones created later, with no per-agent
step and no restart** — config is read live. This is the closest Hermes offers to what the
bundled providers (lmstudio, actual, ollama) get for free; note that lmstudio's own no-auth
placeholder is hardcoded to its slug in `hermes_cli/auth.py`, so a plugin cannot reuse it.


### Layout: the documented two folders (and the one deviation)

Hermes discovers a **model provider** from `$HERMES_HOME/plugins/model-providers/<name>/`, or
from a flat `$HERMES_HOME/plugins/<name>/` **only when `plugin.yaml` declares
`kind: model-provider`** — `gate_manifest` deliberately skips that kind in the general loader, so
a folder is either a provider or a general plugin, never both. This repository therefore ships:

```
model-providers/cadger/   kind: model-provider — the picker entry, discovered LIVE (no restart),
                          default-on, no tools       ← install-all.sh puts this in place
plugin.yaml, __init__.py, register.py, cadger_api.py, dashboard/, desktop/
                          kind: standalone — the 12 tools and the desktop pane
```

**No deviation any more.** The standalone package no longer registers a provider: each folder has
exactly one kind, the provider is discovered live from `model-providers/cadger/`, and the two
halves share nothing but two files — `$HERMES_HOME/cache/cadger/box.json` (address + wake MAC) and
`catalogue.json` (the model list the box published). `install-all.sh` puts both in place; in the
UI dialog, install each folder once (`…/tree/main` and `…/tree/main/model-providers/cadger`).

### Why the model picker needs one more line — and why it is per agent

The app asks for the model list with **`explicit_only=1`**: Hermes then keeps only providers it
considers *explicitly configured*. Its check (`hermes_cli/auth.py::is_provider_explicitly_configured`)
accepts five marks, and **all of them are per agent home**:

| mark | where |
|---|---|
| auth.json `active_provider` | that agent's `auth.json` |
| `model.provider` in `config.yaml` | that agent's config (or the machine-wide managed scope) |
| a **lit env var** the profile declares | that agent's `.env` — read live, no restart |
| a credential-pool entry from a Hermes flow | that agent's `auth.json` |
| Hermes-scoped routing config | Vertex/Bedrock only |

cadger has **no credential**, so its declared `env_vars` is the one that applies: a plain URL

```bash
CADGER_BASE_URL=http://192.168.10.204:8081/v1      # in each agent's .env
```

`install-all.sh` writes it (plus the auth.json entry and the cached model list) into **every**
agent, and the marker is read on each request — no restart, and it never wakes the box. **A plugin
cannot do this for itself**: by design Hermes lists a third-party provider only once the user has
configured it, and a plugin must not write another agent's home. For agents created later, re-run
`./install-all.sh` (`--managed` with root covers every future agent machine-wide).

Before that gate — the **authentication** one — a keyless provider also has to look authenticated
to Hermes at all: `_provider_has_credentials` asks `get_auth_status(pid)`, which never consults a
profile's `resolve_api_key_secret()`. Hence the placeholder `auth.json` entry (`install-all.sh`
writes it per agent, and a UI install needs it once):

```bash
python3 -c 'import json,os,tempfile;p=os.path.expanduser("~/.hermes/auth.json");d=json.load(open(p)) if os.path.exists(p) else {};d.setdefault("providers",{})["cadger"]={"provider":"cadger","type":"api_key","api_key":"***","base_url":"http://192.168.10.204:8081/v1"};fd,t=tempfile.mkstemp(dir=os.path.dirname(p));open(t,"w").write(json.dumps(d,indent=2));os.replace(t,p)'
```

## Configure

Open the plugin's **Settings** (Desktop: *Settings ▸ Plugins ▸ cadger*; CLI:
`hermes plugins config cadger`) and fill in what cadger's installer printed — or set the
same values in the profile's `.env`:

| Variable | What it is |
|---|---|
| `CADGER_API_URL` | the controller's base URL, e.g. `http://192.168.10.204:8081` |
| `CADGER_BASE_URL` | the box's OpenAI endpoint, e.g. `http://192.168.10.204:8081/v1` *(default: the box)* |
| `CADGER_MAC` | the box's MAC, for Wake-on-LAN |
| `CADGER_WAKE_BUDGET` | seconds to wait for a cold start *(default `300`)* |

**There is no token** — cadger trusts the LAN and never calls out, so nothing secret is
stored.

## What you get

- **Model picker**: a `cadger` provider. Its model list is a **cache**, refreshed only
  while the box is already awake — asking to see the models never wakes it.
- **On-demand wake**: before a chat, the provider's client brings the box up and waits out
  the cold start (minutes). A failed wake stays retryable; `busy` (a human on that PC) is
  reported as a **pause**, never an error.
- **Tools** the model can call: `cadger_status`, `cadger_host`, `cadger_models`,
  `cadger_select_model`, `cadger_config`, `cadger_engine`, `cadger_engine_flags`,
  `cadger_engine_env`, `cadger_engine_settings`, `cadger_engine_restart`, `cadger_hold`,
  `cadger_wake`.
- **Pane**: state (`free` / `busy · a human holds the GPU` / `asleep`), the models the box
  holds (click one to serve it), the engine and idle timeout, and **Wake / Hold / Restart /
  Refresh**.

### When the box is off

The model list is a cache — the plugin never wakes the box just to list what it holds —
so:

- **the box has been awake at least once** → the picker lists its models even while it
  sleeps, and picking one wakes it for that chat;
- **never yet** (a fresh install, box off) → the picker is empty, because nothing can know
  the models without asking the box. Wake it once — the pane's **Wake** button, or ask the
  agent *"wake the cadger box and list its models"* (`cadger_wake` with `wait=true`). The
  cache fills the moment it serves, and the picker populates **without a restart**.

## The rules this follows

cadger's own integration spec (`src/cli/agent_prompt.sh` in [the cadger repo](https://github.com/Y-Solo/cadger))
is the contract, implemented literally: never wake to list (cached catalogue); wake on
demand with a retryable failure; `busy` is a pause; offer `active` + `available` only;
no credential, no handshake, one layer — the plugin talks to the box directly.

## Uninstall

```bash
hermes plugins remove cadger
```
Nothing is left on the box: the plugin only ever made plain HTTP requests to it.

MIT.
