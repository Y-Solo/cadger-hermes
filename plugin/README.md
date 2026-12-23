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
| `ui_mode` | `simple` (default) or `expert` — also switchable from the pane's `⋯` menu |
| `ui_language` | `auto` (default, follows the browser/desktop), `fr` or `en` |
| `ui_sections` | optional comma-separated expert sections: `models, engine, benchmark, updates` (empty = all) |

Settings are read live on every call (`ctx.get_config`, and the token through
`agent.secret_scope.get_secret`). The environment variables `CADGER_URL`,
`CADGER_TOKEN`, `CADGER_MAC` are fallbacks.

## Pane

`dashboard/plugin_api.py` is an async pass-through to `/api/v1/*`
(`/status`, `/state`, `/events` SSE, `/models`, `/model`, `/engine/bench`,
`/operations/{id}`, `/engine/logs`, `/doctor`, `/restart`, `/wake`, `/settings`,
`/backup`, `/restore`). `desktop/plugin.js` polls `/state` through `ctx.rest`
(profile-aware) every 3 s, every 15 s while the page is hidden, and refreshes
immediately when it becomes visible again. (The Hermes plugin HTTP proxy buffers
streaming responses, so the backend's `/events` SSE relay is not used by the
pane.)

- **Simple by default**: one status card in plain language (Ready, Starting…,
  In use by a person, Asleep until next wake, Update rolled back…), the model
  and its context/vision, and the one useful action (Wake when the PC gaming is
  unreachable). Jargon stays in expert mode.
- **Expert on demand**: `⋯` → Expert mode (remembered locally per browser), or
  `ui_mode: expert`. Collapsible sections: Models, Engine (restart + logs),
  Benchmark, Updates (engine/cadger update states + auto-update switches).
  `ui_sections` trims the list for people who want only some of them.
- **Backup & restore** (`⋯` → Backup and restore): download one JSON file
  (`cadger.backup`, version 1) with the Hermes plugin settings (URL, MAC, wake
  timeout, UI preferences, provider URL) and, when the PC gaming answers, its
  non-secret PC config profile. The API token is excluded unless explicitly
  ticked. Restoring previews every change (Hermes + PC) before applying, writes
  the Hermes non-secret settings through Hermes' public plugin-settings writer
  (rolling back on failure), sends the PC section to `PUT /api/v1/config/import`,
  and never writes the token into Hermes: the pane shows a copy button and the
  user pastes it in Settings → Plugins → cadger (API token). Model files (GGUF)
  are never part of a backup.

## Pairing with the model provider

Hermes accepts one `kind` per plugin: the model picker entry is the sibling
plugin installed from `https://github.com/Y-Solo/cadger-hermes/tree/main/provider`.
Use the same token there (Accounts/Auth screen) or share `CADGER_TOKEN`.
