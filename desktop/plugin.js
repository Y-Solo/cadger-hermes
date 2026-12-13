// The cadger pane — a complete, one-glance control panel for a cadger box.
//
// Everything the box's API exposes, in a pane beside the chat: its state (free / busy /
// asleep), the models it holds and the one it serves (click to switch), the engine and
// the idle timeout, and the actions that make a sleeping box serve again — Wake, Hold,
// Restart. Every call goes through this plugin's own backend (/api/plugins/cadger),
// which talks to the box; nothing is installed on the target and the box needs no credential.
//
// Written the way a DISK plugin has to be: plain ESM loaded uncompiled, so the UI is built
// with jsx() calls rather than JSX syntax, its CSS is injected once (Tailwind never scans a
// plugin's source), and every colour comes from a theme variable — never a hardcoded one.
import { jsx } from 'react/jsx-runtime'
import { useCallback, useEffect, useState } from 'react'
import { Button, StatusDot, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

// register() hands us the ctx.rest bridge: (path, options) -> parsed JSON.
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
.cadger-kv dt{color:var(--ui-text-quaternary);min-width:64px;flex-shrink:0}
.cadger-kv dd{color:var(--ui-text-secondary);margin:0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cadger-tip{font-size:11px;line-height:1.6;color:var(--ui-text-tertiary);padding:4px 2px;margin:0}
.cadger-row{display:flex;align-items:center;gap:8px;min-height:28px;padding:0 4px;border-radius:5px;min-width:0;width:100%;text-align:left;background:none;border:0;cursor:pointer;font:inherit;color:inherit}
.cadger-row:hover{background:var(--chrome-action-hover)}
.cadger-row[data-current=true] .cadger-row-name{color:var(--ui-accent)}
.cadger-row[data-busy=true]{opacity:.6;cursor:default}
.cadger-row-name{font-size:12px;color:var(--ui-text-primary);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cadger-row-sub{font-size:10.5px;color:var(--ui-text-quaternary);margin-left:auto;flex-shrink:0;flex-grow:0;padding-left:8px}
.cadger-row-act{display:flex;flex-shrink:0;opacity:0}
.cadger-row:hover .cadger-row-act,.cadger-row:focus-within .cadger-row-act{opacity:1}
@media(hover:none){.cadger-row-act{opacity:1}}
.cadger-warn{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);border-left:2px solid var(--ui-text-quaternary);padding:3px 0 3px 8px;margin:8px 0 0;word-break:break-word}
.cadger-code{font-family:var(--font-mono,monospace);font-size:10.5px;color:var(--ui-text-secondary);display:block;padding:1px 0}
.cadger-foot{display:flex;align-items:center;gap:6px;margin-top:auto;padding-top:14px;flex-wrap:wrap}
.cadger-foot .cadger-spacer{flex:1}
.cadger-page{height:100%;overflow-y:auto}
.cadger-page .cadger-pane{max-width:680px;margin:0 auto;padding:22px 24px 28px}
.cadger-page .cadger-title{font-size:15px}
.cadger-page .cadger-kv,.cadger-page .cadger-row{font-size:12.5px;min-height:32px}
`

function Section(props) {
  return jsx('div', {
    className: 'cadger-sect',
    children: [
      jsx('div', { className: 'cadger-label', children: props.label }),
      ...props.children,
    ],
  })
}

function KeyValue(props) {
  return jsx('dl', {
    className: 'cadger-kv',
    children: [
      jsx('dt', { children: props.k }),
      jsx('dd', { title: String(props.v), children: props.v }),
    ],
  })
}

// A cadger reference ("family/model" or "file:name") -> the {family, model} pair that
// POST /models/select wants. Never hand a "file:" prefix to the box as a family.
function referenceToSelect(entry) {
  if (entry && typeof entry === 'object') {
    const family = entry.family, model = entry.model
    if (typeof family === 'string' && typeof model === 'string') return { family, model }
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

function refLabel(entry) {
  if (entry && typeof entry === 'object' && typeof entry.title === 'string' && entry.title) return entry.title
  return refId(entry)
}

function ModelRow(props) {
  const current = props.currentId && props.currentId === props.id
  const switching = props.busy === 'select-' + props.id
  return jsx('button', {
    type: 'button',
    className: 'cadger-row',
    'data-current': Boolean(current),
    'data-busy': Boolean(props.busy),
    disabled: Boolean(props.busy),
    onClick: () => props.onSelect(),
    children: [
      jsx(StatusDot, { status: current ? 'success' : 'idle' }),
      jsx('span', { className: 'cadger-row-name', children: props.label }),
      jsx('span', { className: 'cadger-row-sub', children: switching ? 'switching…' : current ? 'serving' : '' }),
    ],
  })
}

export function CadgerPane() {
  const [snap, setSnap] = useState({ status: null, models: null })
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)

  const refresh = useCallback(async () => {
    try {
      const [status, models] = await Promise.all([
        rest('/status', { timeoutMs: 8000 }),
        rest('/models', { timeoutMs: 8000 }),
      ])
      // Best-effort: while the box is up, top up the provider's cached catalogue so a
      // freshly woken box shows up in the model picker too, not only in this pane.
      rest('/catalogue/refresh', { method: 'POST', timeoutMs: 8000 }).catch(() => {})
      setSnap({ status, models })
      setError(null)
    } catch (err) {
      setError(String((err && err.message) || err))
    }
  }, [])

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
      const res = await rest(path, { method: 'POST', body, timeoutMs: 60000 })
      setError(null)
      if (okNote) setNote(typeof okNote === 'string' ? okNote : (res && res.note) || null)
    } catch (err) {
      setError(String((err && err.message) || err))
    } finally {
      setBusy('')
      refresh()
    }
  }, [refresh])

  const { status, models } = snap
  const configured = Boolean(status && status.configured)
  const reachable = Boolean(status && status.x_llm_state)
  const state = (status && status.x_llm_state) || null
  const cfg = (status && status.config) || {}
  const healthOk = Boolean(status && status.health && (status.health.health === 'ok' || status.health.status === 'ok'))

  const label = !status ? 'checking…'
    : !configured ? 'not configured'
    : !reachable && !healthOk ? 'asleep or unreachable'
    : state === 'busy' ? 'busy · a human holds the GPU' : 'free'
  const dot = !status || !configured || error ? 'error'
    : !reachable && !healthOk ? 'idle'
    : state === 'busy' ? 'warning' : 'success'

  const activeRef = models && models.active
  const activeId = activeRef ? refId(activeRef) : ''
  const available = (models && Array.isArray(models.available)) ? models.available : []
  const listed = available.length ? available : (activeRef ? [activeRef] : [])

  const children = [
    jsx('div', { key: 'head', className: 'cadger-head', children: [
      jsx(StatusDot, { status: dot }),
      jsx('span', { className: 'cadger-title', children: 'cadger' }),
      jsx('span', { className: 'cadger-state', children: label }),
    ] }),
  ]

  if (error) children.push(jsx('p', { key: 'err', className: 'cadger-warn', children: error }))
  if (note) children.push(jsx('p', { key: 'note', className: 'cadger-tip', children: note }))

  if (!configured) {
    children.push(jsx('div', { key: 'cfg-missing', children: [
      jsx('p', { className: 'cadger-tip', children:
        'This pane needs the box’s address. Set it in this plugin’s settings, then reopen the pane:' }),
      jsx('div', { style: { padding: '6px 2px 0' }, children:
        ['CADGER_API_URL', 'CADGER_MAC'].map((k) =>
          jsx('code', { key: k, className: 'cadger-code', children: k + '=' })) }),
    ] }))
  } else {
    children.push(jsx(Section, { key: 'machine', label: 'machine', children: [
      jsx(KeyValue, { key: 'e', k: 'engine', v: cfg.engine || 'none deployed' }),
      jsx(KeyValue, { key: 'i', k: 'idle off', v: Number(cfg.idle_timeout) > 0 ? cfg.idle_timeout + ' s' : 'never' }),
      jsx(KeyValue, { key: 's', k: 'state', v: state || '—' }),
    ] }))
  }

  if (listed.length) {
    children.push(jsx(Section, { key: 'models', label: 'models', children: [
      ...listed.map((entry, i) => {
        const id = refId(entry)
        return jsx(ModelRow, {
          key: id + i,
          id,
          label: refLabel(entry),
          currentId: activeId,
          busy,
          onSelect: () => act('select-' + id, '/select', referenceToSelect(entry) || {}, ''),
        })
      }),
      jsx('p', { key: 'mhint', className: 'cadger-tip', children:
        activeId ? 'Click a model to make the box serve it.' : 'Nothing is selected yet — click a model to serve it.' }),
    ] }))
  } else if (configured) {
    children.push(jsx(Section, { key: 'models-empty', label: 'models', children: [
      jsx('p', { className: 'cadger-tip', children:
        'No catalogue yet — it is cached from the box while it is awake, and never fetched by waking it. Press Wake, then Refresh.' }),
    ] }))
  }

  children.push(jsx('div', { key: 'foot', className: 'cadger-foot', children: [
    jsx(Button, { key: 'w', size: 'micro', variant: 'secondary',
      disabled: Boolean(busy) || !configured,
      onClick: () => act('wake', '/wake', undefined, 'magic packet sent; the box boots and loads its model over the next few minutes'),
      children: busy === 'wake' ? 'waking…' : 'Wake' }),
    jsx(Button, { key: 'h', size: 'micro', variant: 'ghost',
      disabled: Boolean(busy) || !configured,
      onClick: () => act('hold', '/hold', { on: true }, 'engine pinned up — it runs even with a human at the keyboard'),
      children: busy === 'hold' ? 'holding…' : 'Hold' }),
    jsx(Button, { key: 'r', size: 'micro', variant: 'ghost',
      disabled: Boolean(busy) || !configured,
      onClick: () => act('restart', '/engine/restart', undefined, 'engine restart requested'),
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
  description: 'State, models, engine and Wake for a cadger box.',
  register(ctx) {
    rest = (path, options) => ctx.rest(path, options)
    // A disk plugin's CSS is never scanned by Tailwind: inject it once, remove it on
    // unload, and keep every colour on a theme variable.
    const style = document.createElement('style')
    style.textContent = CSS
    document.head.append(style)
    if (ctx.onDispose) ctx.onDispose(() => style.remove())

    ctx.register({
      id: 'cadger.page',
      area: ROUTES_AREA,
      data: { path: '/cadger' },
      render: () => jsx(CadgerPage, {}),
    })
    ctx.register({
      id: 'cadger.nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: '/cadger', label: 'cadger', codicon: 'server' },
    })
    ctx.register({
      id: 'cadger.pane',
      area: 'panes',
      order: 60,
      render: () => jsx(CadgerPane, {}),
      data: { placement: 'right', width: '300px' },
    })
  },
}
