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

1. **Tool plugin** — Settings → Plugins → cadger:
   - `url`: `http://<PC-IP>:8081`
   - `token`: the installer's token (a secret, stored as `CADGER_TOKEN`)
   - `mac`: the PC gaming's wired MAC
   - `wake_timeout`: seconds to wait for a cold boot (default 300)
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

- `fetch_models`: live `GET /v1/models` while the PC gaming serves (short
  timeout, never wakes it, filters picture readers `mmproj`; split model shards
  are kept because a split offer's own reference is its first shard). When the
  PC gaming is off or busy the static fallback `cadger` is offered.
- No wake in the provider: auxiliary tasks (titles, compression) never block
  on a cold boot; wake with the tool, then chat.
- `max_retries=0`: a `503` from cadger carries `phase`, `retryable` and
  `retry_after`; `human` and `off` are not retryable.
- Public `ProviderProfile` hooks only (`runtime_base_url`, `fetch_models`,
  `build_client_kwargs_extras`); no import side effects, no `auth.json`/`.env`
  read/write.

## Pane

`plugin/dashboard/plugin_api.py` is an async pass-through of `/api/v1/*` and
`plugin/desktop/plugin.js` renders the pane/page: live state from the SSE stream
`/api/plugins/cadger/events` (falling back to `/state` polling with exponential
backoff 2 s → 30 s), Wake, Restart, benchmark modes, model selection and logs.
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
