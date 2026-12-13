# cadger for Hermes

Hermes plugins for [cadger](https://github.com/Y-Solo/cadger) — the gaming PC that
moonlights as an on-demand local LLM. Two small packages, installed separately:

| Package | Kind | What it gives you |
|---|---|---|
| **[`provider/`](provider/)** | `model-provider` | the box's models in the **model dropdown**, and a chat that **wakes the box** (Wake-on-LAN + cold-start wait) with no key and no relay |
| **[`agent/`](agent/)** | `standalone` | the box's **whole API** as Hermes **tools** (read and write) plus a **desktop pane** and a **settings form** |

> Why two packages? Hermes routes a plugin folder by its single `kind`: a
> `model-provider` is loaded by the provider loader and **deliberately ignored** by the
> tool loader (so two `ProviderProfile` instances never compete). One folder therefore
> cannot be both the dropdown and the tools — the split is the framework's, not a choice.

## Install

The plugin is a plain Git repo: point Hermes at the sub-folder you want.

```bash
# the dropdown + on-demand wake  (the essential half)
hermes plugins install Y-Solo/cadger-hermes#provider

# the full tool + UI half
hermes plugins install Y-Solo/cadger-hermes#agent
```

In the Desktop app: **Settings ▸ Plugins ▸ Install plugin** and paste

```
https://github.com/Y-Solo/cadger-hermes/tree/main/provider
https://github.com/Y-Solo/cadger-hermes/tree/main/agent
```

Then enable each (`hermes plugins enable cadger cadger-control`, or the toggle). The
Desktop half is opt-in: turn it on under **Capabilities ▸ Plugins**.

## Configure

Two values, both printed by cadger's installer (and again by `cadger prompt`):

| Variable | What it is | Used by |
|---|---|---|
| `CADGER_API_URL` | the controller's base URL, e.g. `http://192.168.10.204:8081` | tools + pane |
| `CADGER_BASE_URL` | the OpenAI endpoint, e.g. `http://192.168.10.204:8081/v1` (default: the box) | the provider |
| `CADGER_MAC` | the box's MAC, for Wake-on-LAN | provider wake + the pane's Wake button |
| `CADGER_WAKE_BUDGET` | seconds to wait for a cold start (default `300`) | provider wake |

Set them in the plugin's **settings form** (Desktop) or the profile's `.env`. **There is
no token** — cadger trusts the LAN and never calls out, so nothing secret is stored.

## The rules this follows

cadger's own integration spec (`src/cli/agent_prompt.sh` in that repo) is the contract,
and these plugins implement it literally:

- **never wake the box to list** — the model list is a cache, refreshed only while the box
  is already up;
- **wake on demand** — a WoL magic packet, then wait out a cold start (minutes), and a
  failed wake stays **retryable**;
- **`busy` is a pause, not an error** — `X-LLM-State: busy` means a human holds the GPU;
- **offer `active` + `available` only** — never `known`, never a picture reader, never a
  split part;
- **no credential, no handshake, one layer** — the provider talks to the box directly.

## Uninstall

```bash
hermes plugins remove cadger cadger-control
```
Nothing is left on the box: the plugins only ever made plain HTTP requests to it.

MIT.
