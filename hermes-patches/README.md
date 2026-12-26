# Optional Hermes patch: explained provider wait hints

`0001-provider-wait-notice.patch` is a tiny, generic, backward-compatible change
to Hermes Agent 1.1.0 (`agent/agent_runtime_helpers.py`) proposed upstream:

- Hermes already calls the public provider hook `ProviderProfile.create_client(**client_kwargs)`.
- The patch passes one extra optional keyword, `wait_notice=agent._emit_wait_notice`,
  when the provider's `create_client` accepts it (`**kwargs` or the named parameter).
- Providers that do not know it are called exactly as before.

With it, the cadger provider can explain a long, expected wait through Hermes'
existing wait-notice channel: while the PC gaming wakes or switches model it emits

```
⏳ waiting on Cadger — waking the PC gaming (≈ 48 s)
```

where 48 s is the **median measured on this installation** (last 20 wakes in
`<profile>/plugin-data/cadger/timings.json`), then clears it when the wait ends.
The Hermes desktop already displays these `⏳ waiting on …` frames in place of its
fixed 45-second "taking longer than usual" timer; the frontend needs no change.

## Apply / revert (from the `hermes-agent` checkout)

```sh
patch -p1 --dry-run < /path/to/0001-provider-wait-notice.patch
patch -p1 < /path/to/0001-provider-wait-notice.patch
# restart the gateway afterwards
```

To revert: `patch -p1 -R < 0001-provider-wait-notice.patch`.

## Durability

- Nothing breaks without it: the cadger provider only uses `wait_notice` when
  Hermes passes one. After a Hermes update that overwrites the patch, the plugin
  keeps working and simply falls back to Hermes' stock 45 s timer until the
  patch is re-applied (or merged upstream).
- It follows Hermes' own extension rules: public hook, optional keyword, no
  monkey-patching, no asset edits. The clean long-term path is to submit it
  upstream (one helper + one `kwargs.setdefault`, shown in the patch).
