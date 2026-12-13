# cadger — the model provider half

The picker entry for a cadger box. Hermes discovers a model provider here
(`$HERMES_HOME/plugins/model-providers/cadger/`) and picks it up **live** — no gateway restart.

* `plugin.yaml` — `kind: model-provider`
* `__init__.py` — wires `CadgerProfile` into `register_provider()` (10 lines)
* `profile.py` — **everything else, in one commented file**: the two cache files it reads, the
  Wake-on-LAN wake, the wait loop, and the profile (live model list, key-less auth, waking client)

## What it reads

Two files under `$HERMES_HOME/cache/cadger/`, written by the tools/pane half:

| file | shape | who writes it |
|---|---|---|
| `box.json` | `{"api_url": "http://host:8081", "mac": "18:c0:4d:..."}` | the pane's **Settings** |
| `catalogue.json` | `{"ids": ["<model id>", ...]}` | a wake, or the pane's **Model list** button |

That is the whole contract between the two halves: **files, not code**.

## Why the picker needs one placeholder entry in auth.json

Hermes lists a provider in the model picker only when it believes the provider is
**authenticated** — a key environment variable it can see, or an entry in `auth.json`. `profile.py`
answers the authentication question itself, but that answer is not consulted by the picker's gate.
So `install-all.sh` (or the one-liner in the repository README) writes:

```json
{"providers": {"cadger": {"provider": "cadger", "type": "api_key",
                          "api_key": "***", "base_url": "http://192.168.10.204:8081/v1"}}}
```

cadger has **no** credential; the box ignores the `Authorization` header entirely. The entry only
tells Hermes the provider is usable.

## Rules (from cadger's own agent-integration spec)

* The box is normally **off** — wake it with a magic packet, then wait minutes, not seconds.
* `GET /health` is liveness only; it does not rearm the idle timer. Never poll it in a loop.
* `X-LLM-State: busy` means a human holds the GPU: **pause**, not an error.
* Listing models never wakes the box: it reads the cache.
