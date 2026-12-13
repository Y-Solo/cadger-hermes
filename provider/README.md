# cadger — provider

The half that makes the box's models appear in Hermes' **model dropdown**, and that
**wakes the box** before a chat when it is asleep.

```bash
hermes plugins install Y-Solo/cadger-hermes#provider
hermes plugins enable cadger
```

## What it does

- **Registers a provider** named `cadger` (kind `model-provider`), so the box's models
  show up in `hermes model` and the Desktop dropdown like any other backend.
- **Wakes on demand, in the client.** `ProviderProfile.create_client()` returns the real
  OpenAI client fronted by a thin wrapper: before every `chat.completions.create` it runs
  the wake — `GET /health` to see if the box is up, a Wake-on-LAN magic packet if not, then
  it waits out the cold start until `GET /v1/models` answers `200`. **No relay, no external
  process, no port.**
- **Never wakes to list.** `fetch_models()` reads a cached catalogue, refreshed only while
  the box already answers — so the dropdown is populated for free even when the box sleeps.
- **No API key.** `env_vars` names only `CADGER_BASE_URL`; the box requires no credential.

## Variables

| Variable | Default | Meaning |
|---|---|---|
| `CADGER_BASE_URL` | `http://192.168.10.204:8081/v1` | the box's OpenAI endpoint |
| `CADGER_MAC` | — | the box's MAC, for Wake-on-LAN (**required** to wake) |
| `CADGER_WAKE_BUDGET` | `300` | seconds to wait for a cold start |

## Notes

- The first message after the box powered off can take **minutes** (firmware POST, boot,
  then loading a multi-gigabyte model). That is cadger working as designed, not a fault.
- While a human is on that PC the engine is parked and `X-LLM-State: busy` is returned;
  the provider surfaces it as an explicit **pause**, never as a failure.
- `plugins.isolation` must be `in_process` (the default): a profile that supplies its own
  client cannot cross the plugin-host boundary.

Nothing is installed on the box: this profile only describes an endpoint and wakes it.
