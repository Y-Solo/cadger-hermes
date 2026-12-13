# cadger for Hermes

One plugin, everything cadger: the box's **models in the model picker**, a chat that
**wakes the sleeping box** (Wake-on-LAN + cold-start wait) with **no key and no relay**,
the box's **whole API as agent tools** (read and write), and a **desktop pane** with a
**native settings form**.

## Install — one URL, one folder

In the Desktop/Webapp app: **Settings ▸ Plugins ▸ Install plugin**, choose the agent under
**Install for agent**, and paste:

```
https://github.com/Y-Solo/cadger-hermes
```

That single install gives the chosen agent **all four** things: the model-picker row, the 12
tools, and the pane (the pane is app-wide, so it appears for every agent). Nothing else to type.

On the CLI the same thing is:

```bash
hermes plugins install Y-Solo/cadger-hermes --enable
```

Then, for the pane: **Capabilities ▸ Plugins** → turn on the desktop half (Hermes' desktop halves
are opt-in). Opening the picker the first time may show the cadger row *empty for a moment* while
Hermes warms the model list in the background — that is Hermes' normal behaviour for any provider.

## How one folder delivers a provider AND tools

Hermes allows a plugin folder to be exactly **one kind**. A `kind: model-provider` folder is picked
up by provider discovery and is deliberately **skipped** by the general plugin loader
(`hermes_cli/plugins_discovery.py::gate_manifest` — it must not import a provider twice), so that
kind can register **no tools**. So cadger ships:

```
plugin.yaml, __init__.py, register.py, cadger_api.py, dashboard/, desktop/   kind: standalone
model-providers/cadger/                                                      kind: model-provider
```

The provider folder is **bundled inside** the standalone package. When the standalone plugin loads
in an agent home, it **places that bundled provider where Hermes discovers providers, in that same
home** — see [`provider_setup.py`](provider_setup.py). That is the whole trick: a plugin may write
only its **own** home, and the app installs the package into the agent you picked, so the provider
lands in the right home with no shell command and no restart. (Hermes reads provider folders live.)

`provider_setup.py` is idempotent and best-effort; it does four things, once each:

1. copies `model-providers/cadger/` into `$HERMES_HOME/plugins/model-providers/cadger/`;
2. adds a placeholder `cadger` entry to that home's `auth.json` (the picker's *authentication* gate
   — cadger has no real credential);
3. writes `CADGER_BASE_URL=…` into that home's `.env` (the picker's *explicitly-configured* gate);
4. caches the box's model list **if the box is already awake** (never a wake) so the picker has
   models to show.

### The two per-agent marks, and why they are per agent

The app asks for the model list with **`explicit_only=1`**: Hermes then keeps only providers it
considers *explicitly configured*, and every one of its marks lives in an **agent's own home**. For a
credential-free provider the applicable mark is a lit env var the profile declares —
`CADGER_BASE_URL`, whose value is only the provider's default endpoint, never a secret (read live,
per request). The provider also has to look *authenticated*: hence the one placeholder `auth.json`
entry. Both are written by the plugin at load, for its own home.

## For every agent (one copy)

Hermes has no system-wide plugin install — a plugin lives in an agent's own home, and a model
provider is discovered from the **active agent's** `$HERMES_HOME/plugins/model-providers/` (per
agent, no root fallback). The one URL above covers the agent you install into. To share **one copy**
with every agent, run:

```bash
git clone https://github.com/Y-Solo/cadger-hermes && cd cadger-hermes && ./install-all.sh
```

It installs the plugin once (in the shared/default agent) and, for every other agent, symlinks that
one copy in and enables it. Each agent's home is readied the same way the plugin readies its own —
so nothing needs duplicating. **Re-run it after creating a new agent** (a fresh home starts empty).
A **clone** of the default agent inherits everything automatically; only a fresh home needs the run.

### The one global route (needs root)

The machine-wide **managed scope** — `/etc/hermes/config.yaml` (or `$HERMES_MANAGED_DIR`) — is
merged into **every** agent home, present and future:

```bash
./install-all.sh --managed
```

It writes a `providers.cadger` block (endpoint + model list), which makes the picker row appear for
every agent, including ones created later, with no per-agent step and no restart (config is read
live). This needs root/write access to `$HERMES_MANAGED_DIR`.

## Configure

Open the plugin's **Settings** (Desktop: *Settings ▸ Plugins ▸ cadger*; CLI:
`hermes plugins config cadger`) and fill in what cadger's installer printed — or set the same
values in the profile's `.env`:

| Variable | What it is |
|---|---|
| `CADGER_API_URL` | the controller's base URL, e.g. `http://192.168.10.204:8081` |
| `CADGER_BASE_URL` | the box's OpenAI endpoint, e.g. `http://192.168.10.204:8081/v1` *(default: the box)* |
| `CADGER_MAC` | the box's MAC, for Wake-on-LAN |
| `CADGER_WAKE_BUDGET` | seconds to wait for a cold start *(default `300`)* |

The box address and MAC are also editable **live** from the pane (they are saved where the tools,
the pane and the provider all read them — one source of truth, no restart).

**There is no token** — cadger trusts the LAN and never calls out, so nothing secret is stored.

## What you get

- **Model picker**: a `cadger` provider. Its model list is a **cache**, refreshed only while the
  box is already awake — asking to see the models never wakes it.
- **On-demand wake**: before a chat, the provider's client brings the box up and waits out the cold
  start (minutes). A failed wake stays retryable; `busy` (a human on that PC) is reported as a
  **pause**, never an error.
- **Tools** the model can call: `cadger_status`, `cadger_host`, `cadger_models`,
  `cadger_select_model`, `cadger_config`, `cadger_engine`, `cadger_engine_flags`,
  `cadger_engine_env`, `cadger_engine_settings`, `cadger_engine_restart`, `cadger_hold`,
  `cadger_wake`.
- **Pane**: state (`free` / `busy · a human holds the GPU` / `asleep`), the models the box holds
  (click one to serve it), the engine and idle timeout, and **Wake / Hold / Restart / Refresh**.

### When the box is off

The model list is a cache — the plugin never wakes the box just to list what it holds — so:

- **the box has been awake at least once** → the picker lists its models even while it sleeps, and
  picking one wakes it for that chat;
- **never yet** (a fresh install, box off) → the picker is empty, because nothing can know the
  models without asking the box. Wake it once — the pane's **Wake** button, or ask the agent
  *"wake the cadger box and list its models"* (`cadger_wake` with `wait=true`). The cache fills the
  moment it serves, and the picker populates **without a restart**.

## Restarting the pane's backend

The **pane itself** (the JS half) appears as soon as the app sees the package. Its **backend**
(`dashboard/plugin_api.py`, mounted at `/api/plugins/cadger/`) is served by the gateway process,
which mounts plugin routes **at server start**. A plugin installed after the server started has no
route until the backend restarts — quit and reopen the Desktop app, or use the command-palette
command **Restart gateway** (`⌘K`).

## Uninstall

```bash
hermes plugins remove cadger
```

Nothing is left on the box: the plugin only ever made plain HTTP requests to it.

MIT.
