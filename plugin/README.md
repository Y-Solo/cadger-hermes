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
(`/status`, `/state`, `/events` SSE, `/models`, `/model`, `/models/fetch`,
`/models/library`, `/models/library/download`, `/models/library/delete`,
`/engine`, `/engine/env`, `/engine/bench`, `/operations/{id}`, `/engine/logs`,
`/doctor`, `/restart`, `/wake`, `/settings`, `/updates/check`, `/backup`,
`/restore`). `desktop/plugin.js` polls `/state` through `ctx.rest`
(profile-aware) every 3 s, every 15 s while the page is hidden, and refreshes
immediately when it becomes visible again. (The Hermes plugin HTTP proxy buffers
streaming responses, so the backend's `/events` SSE relay is not used by the
pane.)

- **Installing the plugin switches the profile to Cadger**: when the sibling
  `cadger-provider` plugin is present, `register(ctx)` makes this profile's main
  model `cadger`/`cadger` and raises the auxiliary-task timeouts to cover a
  PC wake (auxiliary tasks stay on `provider: auto`, so Hermes' own “auto = main
  model” rule routes them to Cadger, including future tasks). The previous
  `model`/`auxiliary` config is snapshotted in
  `<profile>/plugin-data/cadger/previous-config.json`; `ctx.on_unload()` restores
  it when the plugin is disabled/removed while Hermes is running. No extra
  settings, no OpenRouter fallback.
- **Modèles** (shortcut under the status card, simple and expert): lists installed
  models (`Utiliser` / `Supprimer`) and the engine's downloadable offers with size,
  description, optional picture reader and a progress bar. `Utiliser` records the
  model this profile uses on the PC gaming (`Modèle de ce profil` badge); Hermes
  itself only ever shows the single model `Cadger`. The provider switches the PC
  to the profile's model on demand (engine restart ~20 s) and reports a clear
  error when that model is no longer installed. `Supprimer` asks for
  confirmation, explains what is freed, is refused for the active model (switch
  first), and removes the picture reader only when no other installed model uses it.
  A collapsible "Ajouter par URL (avancé)" downloads a custom `.gguf` (or
  `mmproj-….gguf`) with optional SHA-256. After a download, the model is selected
  automatically only when no model was selected; otherwise click `Utiliser`.
  *Include image reading* is ticked by default when the offer has a picture reader;
  an installed model without its reader shows `Ajouter la lecture d’images` (turning
  image reading on automatically when it is the active model). Leaving the page does
  not stop a download: the panel resumes its progress from `GET /operations` when it
  is opened again, and the PC gaming stays on until the download finishes.
- **Réglages** (shortcut under the status card): **Général** (auto power-off:
  5/10/15/30 min, 1 h, never or custom seconds), **Mises à jour** (auto-update
  switches for engine and cadger, current update states and **Mettre à jour
  maintenant** — checks and installs immediately if an update exists, restarting the
  engine ~30 s with automatic rollback if it does not come up; do not use it during a
  reply), and the
  active engine's parameters (PolyStrata: context window, image reading, KV cache,
  MTP, DRAFTER, VRAM reserve; each change restarts the engine and says so). Values
  the engine does not forward are hidden. Image reading is disabled when the active
  model has no picture reader installed: the pane then offers `Installer la lecture
  d’images` (downloads the reader, switches image reading on and restarts the engine)
  when the model has one, and says so plainly when the model offers no image reading.

- **Simple by default**: one status card in plain language (Ready, Starting…,
  In use by a person, Asleep until next wake, Update rolled back…), the model
  and its context/vision, and the one useful action (Wake when the PC gaming is
  unreachable). Jargon stays in expert mode. Expert mode adds a **Wake journal**
  (last 50 provider events: wake, wait, model switch, abandoned task — written
  by the provider to `<profile>/plugin-data/cadger/events.jsonl`).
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
  and, when the backup carries the token, offers **Restaurer aussi la clé API
  dans Hermes** (ticked by default): the token is written to the profile
  environment (`CADGER_TOKEN`) through Hermes' public env writer, which serves
  both the plugin and the `cadger` provider. Untick it to get the copy button
  and paste the token in Settings → Plugins → cadger (API token) yourself.
  Model files (GGUF) are never part of a backup.

## Pairing with the model provider

Hermes accepts one `kind` per plugin: the model picker entry is the sibling
plugin installed from `https://github.com/Y-Solo/cadger-hermes/tree/main/provider`.
Use the same token there (Accounts/Auth screen) or share `CADGER_TOKEN`.
