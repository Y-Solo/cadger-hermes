# cadger — model provider plugin for Hermes Agent

`kind: model-provider`. Installed from the Hermes Desktop/Webapp **Plugins**
menu with this URL:

```
https://github.com/Y-Solo/cadger-hermes/tree/main/provider
```

It registers the `cadger` provider (alias `cadger-lan`): an OpenAI-compatible
endpoint on the PC gaming's cadger controller (`/v1/*`).

## Configuration

- **URL**: plugin setting `url` (Settings → Plugins → cadger), else
  `CADGER_BASE_URL` (Hermes' base-URL override), else `CADGER_URL` /
  `CADGER_API_URL`, else the placeholder `http://cadger-pc:8081/v1`. A form
  without `/v1` is accepted (`http://192.168.10.204:8081` → `…/v1`).
- **Token**: paste the cadger installer's token in the standard Hermes
  provider auth screen (Accounts/Auth → cadger) — it is the OpenAI API key.
  The `CADGER_TOKEN` environment variable (also the tool plugin's secret
  setting) works as the same key.

## Behaviour

- **One model in Hermes: `Cadger`.** `fetch_models` is static and never contacts
  the PC gaming. The real model is chosen per profile in the cadger plugin
  (Models tab, setting `model`); the provider forces it when a request reaches
  the PC (an engine restart takes ~20 s when switching, an absent model is a
  clear error).
- **Wake on demand**: the public `create_client` hook returns the standard
  OpenAI client with a transport that, on connection failure or a cadger 503
  while it boots, sends Wake-on-LAN (MAC + `wake_timeout` from the cadger plugin
  settings), waits on `GET /api/v1/events` (SSE) for `serving`, switches to the
  profile's preferred model if needed, then replays the request. `human` / `off`
  are never woken: Hermes gets a clear 503 error. No time windows; Hermes'
  native retry behaviour (2 transient retries) applies.
- **Explained waits (optional Hermes patch)**: when Hermes passes its
  `wait_notice` callback to `create_client` (see `hermes-patches/0001-provider-wait-notice.patch`),
  the transport shows `⏳ waiting on Cadger — waking the PC gaming (≈ N s)` while
  the PC wakes or switches model, using the median of the last 20 measured
  durations on this installation (`<profile>/plugin-data/cadger/timings.json`),
  then clears it. Without the patch it simply does nothing.
- `get_model_context_length` reports the served model's context window;
  `model_capabilities` declares vision/tools/reasoning for `Cadger`.
- No retries (`max_retries=0`): cadger's 503 carries `phase` and `retryable`;
  a human session or a retired boot is not retryable.
- Hooks used are public `ProviderProfile` overrides only (`runtime_base_url`,
  `fetch_models`, `create_client`, `get_model_context_length`,
  `build_client_kwargs_extras`). No import side effects: no network, no socket,
  no read/write of `auth.json` or `.env`.
