# cadger — tool plugin for Hermes Agent

`kind: standalone`. Installed from the Hermes Desktop/Webapp **Plugins** menu
with this URL:

```
https://github.com/Y-Solo/cadger-hermes/tree/main/plugin
```

It gives the agent eight async tools that pilot the PC gaming through the
cadger API (`/api/v1/*`, Bearer token), plus a dashboard/desktop pane.

| Tool | What it does |
|---|---|
| `cadger_status` | phase, llm_state, engine, model, idle, human/retired, benchmark |
| `cadger_wake` | Wake-on-LAN magic packet; `wait=true` polls asynchronously until serving (or stops early on `human`/`off`) |
| `cadger_models` | active model + tuning, available models, known history |
| `cadger_model` | select `family/model` or `file:<name>.gguf`, or tune `context` / `kv` / `vision` |
| `cadger_bench` | start a benchmark (`mode=quick|thorough`), poll `operation_id`, or list modes |
| `cadger_logs` | engine log tail, launch tail and supervisor verdict |
| `cadger_doctor` | controller-side diagnostics |
| `cadger_restart` | restart the engine with the current settings |

## Settings (plugin.yaml `config_schema` → Desktop Settings → Plugins → cadger)

| Key | Meaning |
|---|---|
| `url` | PC gaming URL, e.g. `http://192.168.10.204:8081` (no `/v1`) |
| `token` | API token printed by the cadger installer (secret, stored in Hermes' `.env` as `CADGER_TOKEN`) |
| `mac` | PC gaming wired NIC MAC for Wake-on-LAN |
| `wake_timeout` | seconds `cadger_wake(wait=true)` waits for a cold boot + model load (default 300) |

Settings are read live on every call (`ctx.get_config`, and the token through
`agent.secret_scope.get_secret`). The environment variables `CADGER_URL`,
`CADGER_TOKEN`, `CADGER_MAC` are fallbacks.

## Pane

`dashboard/plugin_api.py` is an async pass-through to `/api/v1/*`
(`/status`, `/state`, `/events` SSE, `/models`, `/model`, `/engine/bench`,
`/operations/{id}`, `/engine/logs`, `/doctor`, `/restart`, `/wake`).
`desktop/plugin.js` shows the live state from SSE and falls back to polling
`/state` with exponential backoff (2 s → 30 s) when the stream drops.

## Pairing with the model provider

Hermes accepts one `kind` per plugin: the model picker entry is the sibling
plugin installed from `https://github.com/Y-Solo/cadger-hermes/tree/main/provider`.
Use the same token there (Accounts/Auth screen) or share `CADGER_TOKEN`.
