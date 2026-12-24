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

- `fetch_models`: live `GET {base}/models` with a short timeout (≤ 6 s); it
  **never wakes** the PC gaming. While the PC gaming serves, only its real
  models are listed (no placeholder beside them). When the PC gaming is off, a
  human is using it (`human`), cadger is retired for this boot (`off`) or the
  token is refused, it returns the placeholder id `cadger` (the relay accepts
  it and serves the active model), so the picker shows a single `cadger` row.
- No retries (`max_retries=0`): cadger's 503 carries `phase` and `retryable`;
  a human session or a retired boot is not retryable.
- No wake in the provider: waking is the `cadger_wake` tool's job, so auxiliary
  tasks (titles, compression) never block for minutes on a cold boot.
- Hooks used are public `ProviderProfile` overrides only (`runtime_base_url`,
  `fetch_models`, `build_client_kwargs_extras`). No import side effects: no
  network, no socket, no read/write of `auth.json` or `.env`.
