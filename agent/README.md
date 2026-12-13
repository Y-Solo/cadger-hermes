# cadger — control (agent half)

The box's **whole API** as Hermes tools, plus a **desktop pane** and a **settings form**.

```bash
hermes plugins install Y-Solo/cadger-hermes#agent
hermes plugins enable cadger-control
```

## Tools the model can call

Everything cadger's 0.6.x API exposes, read **and** write:

| Tool | Route | What |
|---|---|---|
| `cadger_status` | `GET /health`, `/version` | liveness, state, build |
| `cadger_host` | `GET /host` | CPU, RAM, disk, the GPU and its VRAM |
| `cadger_models` | `GET /models` | `active` / `available` / `known` |
| `cadger_select_model` | `POST /models/select` | switch model, and set `context` / `kv` / `vision` |
| `cadger_config` | `GET`/`POST /config` | idle timeout, engine to run |
| `cadger_engine` | `GET /engine` | descriptor, tuning, options, log tail |
| `cadger_engine_flags` | `GET`/`POST /engine/flags` | the engine's own launch options |
| `cadger_engine_env` | `POST /engine/env` | the engine's environment (`engine.env`) |
| `cadger_engine_settings` | `GET`/`POST /engine/settings` | the engine's own settings |
| `cadger_engine_restart` | `POST /engine/restart` | restart the engine (changes state) |
| `cadger_hold` | `POST /engine/hold` | serve now / park (changes state) |
| `cadger_wake` | WoL | wake a sleeping box |

Every tool answers with the API's JSON plus its HTTP status and the `X-LLM-State` header,
so a `4xx` (bad shape) is read apart from a `503` (loading, or a human holding the GPU).

## The desktop pane

A pane beside the chat (and a page under **cadger** in the sidebar): state
(`free` / `busy · a human holds the GPU` / `asleep`), the models the box holds (click one
to serve it), the engine and idle timeout, and the actions — **Wake**, **Hold**,
**Restart**, **Refresh**. It polls slowly on purpose: a cadger box sleeps most of the
time, and `GET /health` deliberately does not rearm its idle timer.

The pane talks to its own backend (`dashboard/plugin_api.py`), which forwards to the box.

## Settings form

Two fields, rendered natively in the Desktop's plugin settings:

| Setting | Env | Meaning |
|---|---|---|
| cadger controller URL | `CADGER_API_URL` | e.g. `http://192.168.10.204:8081` |
| MAC address | `CADGER_MAC` | for Wake-on-LAN |

## Uninstall

```bash
hermes plugins remove cadger-control
```
Nothing on the box is touched.
