// The cadger pane — the whole API, in one control panel.
//
// Everything cadger exposes, read AND write: its state and build, the models it holds (click
// to serve) and the one it serves, the machine, the engine and its options / environment /
// settings, the idle timeout, the hold, and a Wake for a box that sleeps. On a fresh install
// NO model is invented: cadger's list is a cache, filled the first time the box is awake, so
// the pane says exactly that and points at Wake.
//
// A DISK plugin: plain ESM loaded uncompiled, so the UI is built with jsx() calls rather than
// JSX syntax, its CSS is injected once (Tailwind never scans a plugin's source), and every
// colour comes from a theme variable — never a hardcoded one.
import { jsx } from 'react/jsx-runtime'
import { useCallback, useEffect, useState } from 'react'
import { Button, StatusDot, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

let rest = async () => ({ error: 'cadger plugin is not registered' })

const CSS = `
.cadger-pane{display:flex;flex-direction:column;padding:12px;height:100%;overflow-y:auto;scrollbar-gutter:stable}
.cadger-head{display:flex;align-items:center;gap:8px;padding:0 0 10px}
.cadger-title{font-size:13px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.01em}
.cadger-state{font-size:11px;color:var(--ui-text-tertiary);margin-left:auto;text-align:right}
.cadger-sect{display:flex;flex-direction:column;gap:1px}
.cadger-label{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--ui-text-quaternary);padding:14px 2px 5px}
.cadger-sect:first-of-type .cadger-label{padding-top:2px}
.cadger-kv{display:flex;gap:8px;font-size:11px;line-height:18px;padding:0 2px;min-width:0}
.cadger-kv dt{color:var(--ui-text-quaternary);min-width:72px;flex-shrink:0}
.cadger-kv dd{color:var(--ui-text-secondary);margin:0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cadger-tip{font-size:11px;line-height:1.6;color:var(--ui-text-tertiary);padding:4px 2px;margin:0}
.cadger-warn{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);border-left:2px solid var(--ui-text-quaternary);padding:3px 0 3px 8px;margin:8px 0 0;word-break:break-word}
.cadger-row{display:flex;align-items:center;gap:8px;min-height:28px;padding:0 4px;border-radius:5px;min-width:0;width:100%;text-align:left;background:none;border:0;cursor:pointer;font:inherit;color:inherit}
.cadger-row:hover{background:var(--chrome-action-hover)}
.cadger-row[data-current=true] .cadger-row-name{color:var(--ui-accent)}
.cadger-row[data-busy=true]{opacity:.6;cursor:default}
.cadger-row-name{font-size:12px;color:var(--ui-text-primary);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cadger-row-sub{font-size:10.5px;color:var(--ui-text-quaternary);margin-left:auto;flex-shrink:0;padding-left:8px}
.cadger-pre{font-family:var(--font-mono,monospace);font-size:10.5px;line-height:1.5;color:var(--ui-text-secondary);margin:2px 0 0;padding:6px 8px;border-left:2px solid var(--ui-text-quaternary);overflow-x:auto;white-space:pre-wrap;word-break:break-word;max-height:180px;overflow-y:auto}
.cadger-in{display:flex;gap:4px;align-items:center;padding:2px 2px;min-width:0}
.cadger-in > label{font-size:10.5px;color:var(--ui-text-quaternary);min-width:52px;flex-shrink:0}
.cadger-in > input{flex:1}
.cadger-pane input,.cadger-pane textarea{width:100%;min-width:0;background:transparent;border:1px solid var(--ui-stroke-secondary);border-radius:5px;color:var(--ui-text-primary);font-size:11px;padding:3px 6px;font-family:inherit}
.cadger-pane textarea{font-family:var(--font-mono,monospace);font-size:10.5px;line-height:1.5;resize:vertical;margin-top:4px}
.cadger-acts{display:flex;gap:4px;flex-wrap:wrap;padding:4px 2px 0}
.cadger-foot{display:flex;align-items:center;gap:6px;margin-top:auto;padding-top:14px;flex-wrap:wrap}
.cadger-foot .cadger-spacer{flex:1}
.cadger-page{height:100%;overflow-y:auto}
.cadger-page .cadger-pane{max-width:720px;margin:0 auto;padding:22px 24px 28px}
.cadger-page .cadger-title{font-size:15px}
.cadger-page .cadger-kv,.cadger-page .cadger-row{font-size:12.5px;min-height:32px}
`

function Section(props) {
  return jsx('div', {
    className: 'cadger-sect',
    children: [jsx('div', { className: 'cadger-label', children: props.label }), ...props.children],
  })
}

function KV(props) {
  const empty = props.v === undefined || props.v === null || props.v === ''
  if (empty) return null
  return jsx('dl', { className: 'cadger-kv', children: [
    jsx('dt', { children: props.k }),
    jsx('dd', { title: String(props.v), children: props.v }),
  ] })
}

function Pre(props) {
  if (!props.v) return null
  return jsx('pre', { className: 'cadger-pre', children: String(props.v) })
}

// A cadger reference ("family/model" or "file:name") -> the {family, model} pair that
// POST /models/select wants. Never hand a "file:" prefix to the box as a family.
function referenceToSelect(entry) {
  if (entry && typeof entry === 'object') {
    if (typeof entry.family === 'string' && typeof entry.model === 'string') return { family: entry.family, model: entry.model }
    if (typeof entry.file === 'string') return { family: 'file', model: entry.file.replace(/^file:/, '') }
    if (typeof entry.name === 'string') return { family: 'file', model: entry.name.replace(/^file:/, '') }
    return null
  }
  if (typeof entry !== 'string') return null
  const ref = entry.trim()
  if (!ref) return null
  if (ref.startsWith('file:')) return { family: 'file', model: ref.slice(5) }
  const slash = ref.indexOf('/')
  if (slash > 0) return { family: ref.slice(0, slash), model: ref.slice(slash + 1) }
  return { family: 'file', model: ref }
}

function refId(entry) {
  if (typeof entry === 'string') return entry.replace(/^file:/, '')
  const sel = referenceToSelect(entry)
  if (!sel) return String(entry)
  return sel.family === 'file' ? sel.model : `${sel.family}/${sel.model}`
}

function ModelRow(props) {
  const switching = props.busy === 'select-' + props.id
  return jsx('button', {
    type: 'button',
    className: 'cadger-row',
    'data-current': Boolean(props.current),
    'data-busy': Boolean(props.busy),
    disabled: Boolean(props.busy),
    onClick: props.onSelect,
    title: props.id,
    children: [
      jsx(StatusDot, { status: props.current ? 'success' : 'idle' }),
      jsx('span', { className: 'cadger-row-name', children: props.id }),
      jsx('span', { className: 'cadger-row-sub', children: switching ? 'switching…' : props.current ? 'serving' : '' }),
    ],
  })
}

function parseJson(text, label, setError) {
  try {
    return JSON.parse(text || '{}')
  } catch (err) {
    setError(`${label} : JSON invalide — ${String((err && err.message) || err)}`)
    return null
  }
}

export function CadgerPane() {
  const [snap, setSnap] = useState({ status: null, models: null, host: null, engine: null, flags: null })
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [ctx, setCtx] = useState('')
  const [kv, setKv] = useState('')
  const [idle, setIdle] = useState('')
  const [envJson, setEnvJson] = useState('')
  const [flagsJson, setFlagsJson] = useState('')
  const [settingsJson, setSettingsJson] = useState('')

  const load = useCallback(async () => {
    const [status, models, host, engine, flags] = await Promise.all([
      rest('/status', { timeoutMs: 8000 }),
      rest('/models', { timeoutMs: 8000 }),
      rest('/host', { timeoutMs: 8000 }),
      rest('/engine', { timeoutMs: 8000 }),
      rest('/engine/flags', { timeoutMs: 8000 }),
    ])
    setSnap({ status, models, host, engine, flags })
  }, [])

  const refresh = useCallback(async () => {
    try { await load(); setError(null) }
    catch (err) { setError(String((err && err.message) || err)) }
  }, [load])

  useEffect(() => {
    refresh()
    // A cadger box sleeps most of the time: a slow liveness check, not a gauge. /health
    // deliberately does NOT rearm the machine's idle timer.
    const timer = setInterval(refresh, 15000)
    return () => clearInterval(timer)
  }, [refresh])

  const act = useCallback(async (name, path, body, okNote) => {
    setBusy(name); setNote(null)
    try {
      const res = await rest(path, { method: 'POST', body, timeoutMs: 90000 })
      setError(null)
      if (okNote) setNote(typeof okNote === 'string' ? okNote : (res && res.note) || null)
    } catch (err) {
      setError(String((err && err.message) || err))
    } finally {
      setBusy('')
      refresh()
    }
  }, [refresh])

  const { status, models, host, engine, flags } = snap
  const cfg = (status && status.config) || {}
  const state = (status && status.x_llm_state) || (models && models.state) || null
  const reachable = Boolean(state) || Boolean(status && status.health_status)
  const active = models && models.active
  const activeId = active ? refId(active) : ''
  const available = (models && Array.isArray(models.available)) ? models.available : []
  const known = (models && Array.isArray(models.known)) ? models.known : []
  const version = status && status.version && (status.version.version || status.version.raw)

  const label = !status ? 'checking…'
    : !reachable ? 'asleep or unreachable'
    : state === 'busy' ? 'busy · a human holds the GPU'
    : state === 'no model' ? 'free · no model selected' : 'free'
  const dot = !status || error ? 'error' : !reachable ? 'idle' : state === 'busy' ? 'warning' : 'success'

  const children = [
    jsx('div', { key: 'head', className: 'cadger-head', children: [
      jsx(StatusDot, { status: dot }),
      jsx('span', { className: 'cadger-title', children: 'cadger' }),
      jsx('span', { className: 'cadger-state', children: label }),
    ] }),
  ]
  if (error) children.push(jsx('p', { key: 'e', className: 'cadger-warn', children: error }))
  if (note) children.push(jsx('p', { key: 'n', className: 'cadger-tip', children: note }))

  // ── box ───────────────────────────────────────────────────────────────────────
  children.push(jsx(Section, { key: 'st', label: 'box', children: [
    jsx(KV, { key: 'v', k: 'build', v: version }),
    jsx(KV, { key: 's', k: 'state', v: state }),
    jsx(KV, { key: 'e', k: 'engine', v: cfg.engine || (reachable ? 'none deployed' : '—') }),
    jsx(KV, { key: 'i', k: 'idle off', v: cfg.idle_timeout === undefined ? undefined : (Number(cfg.idle_timeout) > 0 ? cfg.idle_timeout + ' s' : 'never') }),
  ] }))

  // ── models ────────────────────────────────────────────────────────────────────
  if (available.length || activeId) {
    children.push(jsx(Section, { key: 'mo', label: `models — serving: ${activeId || 'none selected'}`, children: [
      ...available.map((entry) => {
        const id = refId(entry)
        return jsx(ModelRow, { key: id, id, current: id === activeId, busy,
          onSelect: () => act('select-' + id, '/select', referenceToSelect(entry) || {}) })
      }),
      jsx('div', { key: 'sel', className: 'cadger-in', children: [
        jsx('label', { children: 'context' }),
        jsx('input', { value: ctx, placeholder: String((active && active.context) || '4096..1048576'), onChange: (e) => setCtx(e.target.value) }),
        jsx('label', { children: 'kv' }),
        jsx('input', { value: kv, placeholder: String((active && active.kv) || 'q8_0'), onChange: (e) => setKv(e.target.value) }),
      ] }),
      jsx('div', { key: 'acts', className: 'cadger-acts', children: [
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => act('sel', '/select', {
            ...(referenceToSelect(active) || {}),
            ...(ctx ? { context: /^\d+$/.test(ctx.trim()) ? Number(ctx.trim()) : ctx.trim() } : {}),
            ...(kv ? { kv: kv.trim() } : {}),
          }), children: 'Apply context / kv' }),
        jsx(Button, { size: 'micro', variant: 'ghost', disabled: Boolean(busy),
          onClick: () => act('cache', '/catalogue/refresh', undefined, true),
          children: busy === 'cache' ? 'refreshing…' : 'Refresh model list' }),
      ] }),
      known.length ? jsx('p', { key: 'k', className: 'cadger-tip',
        children: `known (history, never offered): ${known.map(refId).join(', ')}` }) : null,
    ] }))
  } else {
    children.push(jsx(Section, { key: 'mo-empty', label: 'models', children: [
      jsx('p', { className: 'cadger-warn', children:
        'No model yet — cadger\'s list is a cache, filled only while the box is awake, and nothing is invented. Press Wake, wait for it to boot, then Refresh model list.' }),
    ] }))
  }

  // ── machine ───────────────────────────────────────────────────────────────────
  if (host && (host.cpu || host.gpu || host.ram_total)) {
    const gpu = host.gpu || {}
    children.push(jsx(Section, { key: 'ho', label: 'machine', children: [
      jsx(KV, { key: 'c', k: 'cpu', v: host.cpu }),
      jsx(KV, { key: 'r', k: 'ram', v: host.ram_total ? `${host.ram_available || '?'} / ${host.ram_total}` : undefined }),
      jsx(KV, { key: 'l', k: 'load', v: Array.isArray(host.load) ? host.load.join(' / ') : host.load }),
      jsx(KV, { key: 'u', k: 'uptime', v: host.uptime }),
      jsx(KV, { key: 'd', k: 'disk', v: host.disk }),
      jsx(KV, { key: 'g', k: 'gpu', v: gpu.name || gpu.model }),
      jsx(KV, { key: 'vr', k: 'vram', v: gpu.vram }),
      jsx(KV, { key: 'dr', k: 'driver', v: gpu.driver }),
    ] }))
  }

  // ── engine ────────────────────────────────────────────────────────────────────
  if (engine && engine.http_status && engine.http_status < 400) {
    const eng = engine.engine || engine
    children.push(jsx(Section, { key: 'en', label: 'engine', children: [
      jsx(KV, { key: 'n', k: 'descriptor', v: eng.name || eng.descriptor }),
      jsx(KV, { key: 't', k: 'tuning', v: eng.tuning ? JSON.stringify(eng.tuning) : undefined }),
      jsx(KV, { key: 'a', k: 'last start', v: eng.last_start ? (eng.last_start.result + (eng.last_start.rc !== undefined ? ' (rc=' + eng.last_start.rc + ')' : '')) : undefined }),
      eng.engine_args ? jsx(Pre, { key: 'args', v: Array.isArray(eng.engine_args) ? eng.engine_args.join(' ') : eng.engine_args }) : null,
      eng.log_tail ? jsx(Pre, { key: 'log', v: eng.log_tail }) : null,
    ] }))
  }

  // ── engine flags ──────────────────────────────────────────────────────────────
  if (flags && (flags.flags || flags.accepted)) {
    children.push(jsx(Section, { key: 'fl', label: 'engine flags', children: [
      jsx(Pre, { key: 'f', v: Array.isArray(flags.flags) ? flags.flags.join(' ') : JSON.stringify(flags.flags || {}) }),
      jsx(KV, { key: 'ac', k: 'accepted', v: Array.isArray(flags.accepted) ? `${flags.accepted.length} option(s)` : 'unknown (engine not asked yet)' }),
      jsx('textarea', { key: 'in', rows: 2, placeholder: '["--vram-reserve-mib","700"]', value: flagsJson, onChange: (e) => setFlagsJson(e.target.value) }),
      jsx('div', { key: 'ac', className: 'cadger-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => { const v = parseJson(flagsJson || '[]', 'flags', setError); if (v) act('flags', '/engine/flags', { set: v }) },
          children: 'Set flags' }) }),
    ] }))
  }

  // ── engine environment ────────────────────────────────────────────────────────
  if (engine && engine.http_status && engine.http_status < 400) {
    const eng = engine.engine || engine
    children.push(jsx(Section, { key: 'ev', label: 'engine environment', children: [
      jsx(Pre, { key: 'e', v: (eng.env || eng.env_from_descriptor)
        ? JSON.stringify({ env: eng.env || {}, from_descriptor: eng.env_from_descriptor || {} }, null, 1) : null }),
      jsx('textarea', { key: 'in', rows: 2, placeholder: '{"KEY":"value"}', value: envJson, onChange: (e) => setEnvJson(e.target.value) }),
      jsx('div', { key: 'ac', className: 'cadger-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => { const v = parseJson(envJson, 'env', setError); if (v) act('env', '/engine/env', { set: v }, true) },
          children: 'Set env' }) }),
    ] }))

    children.push(jsx(Section, { key: 'se', label: 'engine settings', children: [
      jsx('textarea', { key: 'in', rows: 2, placeholder: '{"temperature":0.7}  (read first — the engine checks names)', value: settingsJson, onChange: (e) => setSettingsJson(e.target.value) }),
      jsx('div', { key: 'ac', className: 'cadger-acts', children: [
        jsx(Button, { size: 'micro', variant: 'ghost', disabled: Boolean(busy),
          onClick: () => rest('/engine/settings', { timeoutMs: 8000 })
            .then((r) => setNote(JSON.stringify(r).slice(0, 800)))
            .catch((err) => setError(String((err && err.message) || err))),
          children: 'Read settings' }),
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => { const v = parseJson(settingsJson, 'settings', setError); if (v) act('settings', '/engine/settings', { set: v }, true) },
          children: 'Set settings' }),
      ] }),
    ] }))
  }

  // ── cadger's own settings ────────────────────────────────────────────────────
  children.push(jsx(Section, { key: 'cf', label: 'cadger settings', children: [
    jsx('div', { key: 'i', className: 'cadger-in', children: [
      jsx('label', { children: 'idle off' }),
      jsx('input', { value: idle, placeholder: String(cfg.idle_timeout ?? 300), onChange: (e) => setIdle(e.target.value) }),
      jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy || !idle),
        onClick: () => act('cfg', '/config', { idle_timeout: Number(idle) }, true), children: 'Set' }),
    ] }),
  ] }))

  // ── actions ───────────────────────────────────────────────────────────────────
  children.push(jsx('div', { key: 'foot', className: 'cadger-foot', children: [
    jsx(Button, { key: 'w', size: 'micro', variant: 'secondary', disabled: Boolean(busy),
      onClick: () => act('wake', '/wake', undefined, 'magic packet sent; the box boots and loads its model over the next few minutes — then Refresh model list'),
      children: busy === 'wake' ? 'waking…' : 'Wake' }),
    jsx(Button, { key: 'h', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
      onClick: () => act('hold', '/hold', { on: true }, true), children: 'Hold' }),
    jsx(Button, { key: 'p', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
      onClick: () => act('park', '/hold', { on: false }, true), children: 'Park' }),
    jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
      onClick: () => act('restart', '/engine/restart', undefined, true),
      children: busy === 'restart' ? 'restarting…' : 'Restart' }),
    jsx('span', { key: 'sp', className: 'cadger-spacer' }),
    jsx(Button, { key: 'rf', size: 'micro', variant: 'ghost', onClick: refresh, children: 'Refresh' }),
  ] }))

  return jsx('div', { className: 'cadger-pane', children })
}

export function CadgerPage() {
  return jsx('div', { className: 'cadger-page', children: jsx(CadgerPane, {}) })
}

export default {
  id: 'cadger',
  name: 'cadger',
  description: 'The whole cadger API — state, models, machine, engine, and the actions.',
  register(ctx) {
    rest = (path, options) => ctx.rest(path, options)
    // A disk plugin's CSS is never scanned by Tailwind: inject it once, remove it on
    // unload, and keep every colour on a theme variable.
    const style = document.createElement('style')
    style.textContent = CSS
    document.head.append(style)
    if (ctx.onDispose) ctx.onDispose(() => style.remove())

    ctx.register({ id: 'cadger.page', area: ROUTES_AREA, data: { path: '/cadger' }, render: () => jsx(CadgerPage, {}) })
    ctx.register({ id: 'cadger.nav', area: SIDEBAR_NAV_AREA, data: { path: '/cadger', label: 'cadger', codicon: 'server' } })
    ctx.register({ id: 'cadger.pane', area: 'panes', order: 60, render: () => jsx(CadgerPane, {}), data: { placement: 'right', width: '320px' } })
  },
}
