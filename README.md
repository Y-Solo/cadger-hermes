# cadger for Hermes Agent

Hermes plugins for **cadger**: an on-demand local LLM on your **PC gaming** that
serves the LAN only while nobody is using the machine, and steps completely out
of the way when a human logs in. See [Y-Solo/cadger](https://github.com/Y-Solo/cadger)
for the PC gaming side (installer, controller, API).

Hermes accepts **one `kind` per plugin**, so this repository ships **two sibling
plugins**. Both install from the Hermes Desktop/Webapp **Plugins → Install from
URL** menu — paste the URL, nothing else:

| Plugin | URL to paste | Kind |
|---|---|---|
| **cadger** (tools + pane) | `https://github.com/Y-Solo/cadger-hermes/tree/main/plugin` | `standalone` |
| **cadger-provider** (model picker) | `https://github.com/Y-Solo/cadger-hermes/tree/main/provider` | `model-provider` |

(Two links instead of one is a Hermes rule: a folder cannot be both a
standalone plugin and a model provider.)

## Configure

From the PC gaming's installer summary you have three values: the URL
(`http://<PC-IP>:8081`), the **token**, and the Wake-on-LAN MAC.

0. **Enable the pane** — in the profile you use, Plugins → **Runs in the app → cadger:
   On** (this app-level switch is off by default; the **cadger** entry then appears in
   the sidebar). Then open **cadger → Models**, click **Download** on a model
   (*Include image reading* is ticked by default when the model offers a picture
   reader), and set **Settings → Context window** to **64k**
   (Hermes requires at least 64 000 tokens; the pane warns until it is raised).
1. **Tool plugin** — Settings → Plugins → cadger:
   - `url`: `http://<PC-IP>:8081`
   - `token`: the installer's token (a secret, stored as `CADGER_TOKEN`)
   - `mac`: the PC gaming's wired MAC
   - `wake_timeout`: seconds to wait for a cold boot (default 300)
   - `ui_mode`: `simple` (default) or `expert`; `ui_language`: `auto`, `fr`, `en`;
     `ui_sections`: optional comma-separated expert sections (`models`, `engine`,
     `benchmark`, `updates`; empty = all)
2. **Provider plugin** — Settings → Plugins → cadger: `url` =
   `http://<PC-IP>:8081`, and paste the same **token** in Hermes' standard
   Accounts/Auth screen for the `cadger` provider.
3. Or export `CADGER_URL` and `CADGER_TOKEN` in the environment shared by
   Hermes (both plugins fall back to them); `CADGER_MAC` too.

How the PC gaming behaves (what the tools report):

| Phase | Meaning |
|---|---|
| `booting`, `idle`, `starting` | nobody is at the PC gaming; the engine is coming up |
| `serving` | `/v1/*` works |
| `human` | a human session is open: the engine container is gone, nothing runs |
| `off` | retired for this boot after human use; serves again only after a power-off + Wake-on-LAN |
| `benchmarking`, `powering_off`, `draining` | transient |

## Tools

`cadger_status`, `cadger_wake`, `cadger_models`, `cadger_model`, `cadger_bench`,
`cadger_logs`, `cadger_doctor`, `cadger_restart` — all async, non-blocking (HTTP
and waits run in worker threads), all return the API's JSON answer (including
`http_status` and `X-LLM-State`). Examples:

- *"Wake the cadger PC gaming and tell me when it serves"* → `cadger_wake(wait=true)`.
- *"What models are on the PC gaming?"* → `cadger_models`.
- *"Switch the PC gaming to file:Qwen4-….gguf with a 128k window"* → `cadger_model`.
- *"Run the thorough benchmark on the PC gaming"* → `cadger_bench(mode="thorough")`,
  then `cadger_bench(operation_id=…)` to follow it.
- *"Is the cadger installation healthy?"* → `cadger_doctor`.

Waking works with `cadger_wake(wait=true)`: it sends one magic packet when the
PC gaming is unreachable, then polls `GET /api/v1/state` asynchronously until
`serving`, the timeout, or a non-retryable phase (`human`, `off`). A failed
wake stays retryable.

## Model picker (provider plugin)

- Hermes sees ONE model for this provider: **Cadger** (`cadger`).
  `fetch_models` is static and never contacts the PC gaming (the picker never
  wakes it). The real model is chosen per profile in the cadger plugin (Models
  tab); the provider enforces that preferred model when a request reaches the PC.
- On demand: through the public `ProviderProfile.create_client` hook the request
  uses a transport that, when the PC gaming is unreachable or answers 503 while
  it boots, sends the Wake-on-LAN magic packet (MAC and `wake_timeout` from the
  cadger plugin settings), waits for `GET /api/v1/events` (SSE) to report
  `serving`, switches the PC to the profile's preferred model if needed, then
  replays the request. A PC used by a human (`human`) or retired for this boot
  (`off`) is never woken: Hermes receives a clear 503 error. This works for user
  messages and Hermes' auxiliary tasks alike (no time windows, no custom queue:
  Hermes' own retry behaviour applies).
- `get_model_context_length` reports the context window of the model the PC
  serves (from `GET /api/v1/state`, last known value kept while it sleeps);
  `model_capabilities` declares vision/tools/reasoning for `Cadger`.
- `max_retries=0`: a `503` from cadger carries `phase`, `retryable` and
  `retry_after`; `human` and `off` are not retryable.
- Public `ProviderProfile` hooks only (`runtime_base_url`, `fetch_models`,
  `create_client`, `get_model_context_length`, `build_client_kwargs_extras`);
  no import side effects, no `auth.json`/`.env` read/write.

## Pane

`plugin/dashboard/plugin_api.py` is an async pass-through of `/api/v1/*`
(including `/models/library`, `/models/library/download`, `/models/library/delete`,
`/models/fetch`, `/engine`, `/engine/env`, `/updates/check`) and
`plugin/desktop/plugin.js` renders the pane/page: **simple by default** (one
status card in plain words and the one useful action, plus `Modèles` and `Réglages`
shortcuts), **expert on demand** (`⋯` menu, or `ui_mode: expert`): models, engine
(restart + logs), benchmark and updates (update states + auto-update switches +
check now; `ui_sections` trims the list).
- **Modèles**: installed models (`Utiliser`, `Supprimer` with confirmation — never
  the active model; the picture reader is deleted only if no other installed model
  uses it), offers with size/description/optional picture reader/progress bar, and a
  collapsible custom URL download. A download is auto-selected only when no model
  was selected.
- **Réglages**: auto power-off, automatic update switches, update states, **Mettre à
  jour maintenant** (checks and installs immediately; the engine restarts ~30 s, with
  automatic rollback on failure — do not use during a reply), and PolyStrata
  parameters: context window, image reading, KV cache, MTP, DRAFTER, VRAM reserve.
French and English are built in (`ui_language`, default `auto`). State is
polled from `/state` through `ctx.rest` (profile-aware) every 3 s (15 s while
the page is hidden, immediate refresh when it becomes visible).

**Backup & restore**: `⋯` → Backup and restore. The download is one versioned
JSON file (`cadger.backup`, v1) carrying the Hermes plugin settings (tool plugin
+ provider URL) and, when the PC gaming answers, its non-secret PC config
profile. The API token is off by default (ticking it writes clear text in the
file). Restore shows a preview/diff before applying: Hermes non-secret settings
are written through Hermes' public plugin-settings writer (rollback on failure),
the PC section goes to `PUT /api/v1/config/import`. When the backup carries the
token, the preview proposes **Restore the API key too in Hermes** (ticked by
default): the token is then written to the profile environment (`CADGER_TOKEN`)
through Hermes' public env writer, which feeds both the tool plugin and the
`cadger` provider; untick it to keep the copy button and paste it yourself
(Settings → Plugins → cadger → API token). Model files (GGUF) and logs are not
included. After a fresh install of Hermes plugins: install both plugins, open
`⋯` → Backup and restore → choose the file → Apply. After a fresh install of the
PC gaming: install cadger, then either restore from the pane or
`sudo cadger-admin config import backup.json` on the PC (root CLI, also handles
the token and custom engine descriptors).

If the PC gaming's automatic engine update rolled back (or rejected a bad
image), `state.engine_update` carries the reason; if cadger's own optional
self-update rolled back, it is `state.cadger_update`. The pane shows a warning
banner in either case so the failure can be reported to the cadger maintainer;
`cadger_status` returns the same objects. Automatic updates are disabled by
default on the PC gaming (opt-in via `PUT /api/v1/settings`).

## Every agent at once

Hermes has no native "all profiles" install. `./install-all.sh` runs the normal
`hermes plugins install` for the default home and every profile under
`$HERMES_HOME/profiles/` with the two URLs above; it writes no `auth.json` or
`.env`. Re-run it after creating a new agent profile. (An upstream
`--all-profiles` option would remove the need for this script.)

## Tests

```bash
make test
```

Stdlib only: the plugin and provider are imported with a fake `providers`
module, and the tools are exercised against a local fake cadger server (no
Hermes, no PC gaming needed).

## Layout

```
plugin/              kind: standalone — tools, dashboard backend, desktop pane
  plugin.yaml __init__.py tools.py cadger_client.py dashboard/ desktop/
provider/            kind: model-provider — profile + registration
  plugin.yaml __init__.py profile.py
install-all.sh       loop over Hermes profiles (uses the public CLI only)
tests/               unittest suite
```

MIT — see [LICENSE](LICENSE).
