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

Hermes has no system-wide plugin install — a plugin lives in an agent's own home. Two facts
make "one copy, all agents" work anyway:

- a copy in the **default** agent's home (`~/.hermes/plugins`) is scanned by **every**
  profile's provider discovery — so the **model picker** shows cadger in every agent,
  present and future, with no per-agent work;
- a **symlink** from a profile's `plugins/cadger` to that one copy makes the **tools** (and
  the pane's backend) available there too, with no duplicated code and one place to update.

`./install-all.sh` does both for every existing agent:

```bash
git clone https://github.com/Y-Solo/cadger-hermes && cd cadger-hermes && ./install-all.sh
```

In the Desktop's install dialog the same "one copy" result comes from installing **for the
`default` agent** rather than for a named one. Enabling stays per agent (Hermes' own rule),
which the script handles. Restart the backend once so the pane's backend mounts.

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

**Deviation, stated plainly:** the standalone package also calls `register_provider()` at import,
so a single UI install gives the picker entry *and* the tools. That is a public call but not the
documented path (the docs prefer `kind: model-provider`); it needs `plugins.isolation: in_process`
(the default) and the provider then exists only while the plugin is enabled. `install-all.sh`
installs the documented provider folder as well, which is the path that survives a restart and is
picked up live.

### Why the model picker needs one more line

Hermes lists a provider in the picker only when it **looks authenticated** — a key environment
variable it can see, or an entry in `auth.json`. A plugin's `resolve_api_key_secret()` is not
consulted by that gate, and cadger has no credential at all. So one placeholder entry in
`~/.hermes/auth.json` is what makes the row appear; `install-all.sh` writes it, and a UI
install needs it once:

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

> **Note on layout.** Hermes routes a plugin folder by its single `kind`, and a
> `kind: model-provider` is deliberately ignored by the tool loader — so the *documented*
> way to ship both a provider and tools is two folders. This repo keeps **one** folder:
> a normal `standalone` plugin whose package registers the provider via the public
> `register_provider()` at import. It therefore needs `plugins.isolation: in_process`
> (the default).

## Uninstall

```bash
hermes plugins remove cadger
```
Nothing is left on the box: the plugin only ever made plain HTTP requests to it.

MIT.
