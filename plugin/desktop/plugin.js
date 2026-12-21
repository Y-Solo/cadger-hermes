// The cadger pane — a calm control panel for a PC gaming that serves an LLM only
// while nobody is using it.
//
// Live state comes from the controller's SSE stream, relayed by the plugin's
// dashboard backend (GET /api/plugins/cadger/events -> GET /api/v1/events):
// every phase change (booting, idle, starting, serving, human, off, benchmarking,
// powering_off) pushes a new snapshot. If the stream cannot be opened or drops,
// the pane falls back to polling GET /state with an exponential backoff (2s ->
// 4s -> ... -> 30s) until the stream works again. No fixed 7-route polling loop.
//
// Automatic engine image updates (state.engine_update): a failed update rolled
// back automatically is shown as a warning banner so it can be reported.
//
// Settings (PC gaming URL, token, MAC, wake timeout) live in the plugin's own
// settings form (plugin.yaml config_schema): this pane only reads state and
// sends the few actions the API offers (wake, select model, benchmark, restart).
//
// A DISK plugin: plain ESM loaded uncompiled, UI built with jsx() calls, CSS
// injected once, colours from theme variables only.
import { jsx } from 'react/jsx-runtime'
import { Component, useCallback, useEffect, useState } from 'react'
import { Button, StatusDot, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

let rest = async () => ({ http_status: 0, error: { code: 'not_ready', message: 'cadger plugin is not registered' } })

const EVENTS_URL = '/api/plugins/cadger/events'

const CSS = `
.cd{display:flex;flex-direction:column;gap:10px;padding:14px;height:100%;overflow-y:auto;scrollbar-gutter:stable}
.cd-head{display:flex;align-items:center;gap:7px;min-height:20px}
.cd-name{font-size:12.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.01em}
.cd-pill{margin-left:auto;font-size:10px;letter-spacing:.02em;color:var(--ui-text-secondary);border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:2px 9px;white-space:nowrap}
.cd-card{border:1px solid var(--ui-stroke-secondary);border-radius:12px;padding:12px 13px;display:flex;flex-direction:column;gap:3px}
.cd-model{font-size:13.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.015em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-model[data-off=true]{color:var(--ui-text-tertiary);font-weight:500}
.cd-meta{font-size:10.5px;color:var(--ui-text-quaternary);font-variant-numeric:tabular-nums;line-height:1.5;word-break:break-word}
.cd-acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.cd-err{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);border-left:2px solid var(--ui-text-quaternary);padding:4px 0 4px 9px;word-break:break-word}
.cd-ok{font-size:11px;line-height:1.55;color:var(--ui-text-tertiary);padding:0 2px}
.cd-title{font-size:9.5px;letter-spacing:.11em;text-transform:uppercase;color:var(--ui-text-quaternary);padding:12px 3px 2px}
.cd-row{display:flex;align-items:center;gap:7px;min-height:30px;padding:0 6px;border-radius:8px;min-width:0;width:100%;text-align:left;background:none;border:0;cursor:pointer;font:inherit;color:inherit}
.cd-row:hover{background:var(--chrome-action-hover)}
.cd-row[data-current=true]{background:var(--chrome-action-hover)}
.cd-row[data-current=true] .cd-row-name{color:var(--ui-accent)}
.cd-row-name{font-size:12px;color:var(--ui-text-primary);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-row-tag{margin-left:auto;font-size:9.5px;letter-spacing:.04em;color:var(--ui-text-quaternary);flex-shrink:0}
.cd-pre{font-family:var(--font-mono,monospace);font-size:10px;line-height:1.5;color:var(--ui-text-tertiary);margin:5px 0 0;padding:7px 9px;border-left:2px solid var(--ui-stroke-secondary);overflow:auto;white-space:pre-wrap;word-break:break-word;max-height:180px}
.cd-foot{display:flex;align-items:center;gap:6px;margin-top:auto;padding-top:12px;flex-wrap:wrap}
.cd-foot .cd-spacer{flex:1}
.cd-page{height:100%;overflow-y:auto}
.cd-page .cd{max-width:660px;margin:0 auto;padding:24px 26px 30px;gap:14px}
.cd-page .cd-model{font-size:19px}
.cd-page .cd-name{font-size:14px}
`

// ── formatting ────────────────────────────────────────────────────────────────
function text(v) {
  if (v === undefined || v === null || v === '') return ''
  if (typeof v === 'object') return Array.isArray(v) ? v.map(text).join(' ') : JSON.stringify(v)
  return String(v)
}

function join(parts) {
  return parts.map(text).filter((s) => s !== '').join(' · ')
}

// "file:Qwen4-…-00001-of-00002.gguf" -> "Qwen4-…" (show the model, not the plumbing)
function pretty(id) {
  return String(id || '').replace(/^file:/, '').replace(/-\d{5}-of-\d{5}\.gguf$/i, '').replace(/\.gguf$/i, '')
}

// A cadger model reference -> POST /api/v1/model body.
function selectBody(ref) {
  const value = String(ref || '').trim()
  if (!value) return null
  if (value.startsWith('file:')) return { family: 'file', model: value.slice(5) }
  const slash = value.indexOf('/')
  if (slash > 0) return { family: value.slice(0, slash), model: value.slice(slash + 1) }
  return { family: 'file', model: value }
}

function errorOf(res) {
  if (!res) return 'the plugin backend did not answer'
  const err = res.error
  if (err && typeof err === 'object') return text(err.message || err.code)
  if (typeof err === 'string') return err
  if (res.http_status === 0) return 'the PC gaming is unreachable (off, or no route to it)'
  if (res.note) return text(res.note)
  return ''
}

// A render error in a pane must never take the whole window down: show it, stay alive.
class Guard extends Component {
  constructor(props) { super(props); this.state = { err: null } }
  static getDerivedStateFromError(err) { return { err } }
  render() {
    if (this.state.err) {
      return jsx('div', { className: 'cd', children:
        jsx('p', { className: 'cd-err', children: 'cadger pane error: ' + text((this.state.err && this.state.err.message) || this.state.err) }) })
    }
    return this.props.children
  }
}

function CadgerBody() {
  const [snap, setSnap] = useState(null)
  const [models, setModels] = useState(null)
  const [live, setLive] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [logs, setLogs] = useState(null)

  const loadState = useCallback(async () => {
    try {
      const res = await rest('/state', { timeoutMs: 8000 })
      if (res && res.http_status === 200) { setSnap(res); setError(null) }
      else if (res && res.http_status === 0) {
        setSnap(null)
        setError(errorOf(res) || 'the PC gaming is unreachable')
      }
    } catch (err) { /* backend not mounted yet: keep the last snapshot */ }
  }, [])

  const loadModels = useCallback(async () => {
    try {
      const res = await rest('/models', { timeoutMs: 10000 })
      if (res && res.http_status === 200) setModels(res)
    } catch (err) { /* optional */ }
  }, [])

  const refresh = useCallback(async () => { await loadState(); await loadModels() }, [loadState, loadModels])

  // Initial snapshot + SSE stream, with polling fallback and exponential backoff.
  useEffect(() => {
    refresh()
    let closed = false
    let es = null
    let backoff = 2000
    let reconnect = null
    let poll = null

    const startPolling = () => {
      if (poll !== null) return
      poll = setInterval(() => { if (!closed) loadState() }, Math.max(backoff, 5000))
    }
    const stopPolling = () => { if (poll !== null) { clearInterval(poll); poll = null } }

    const connect = () => {
      if (closed) return
      if (typeof EventSource === 'undefined') { startPolling(); return }
      try {
        es = new EventSource(EVENTS_URL)
      } catch (err) { startPolling(); reconnect = setTimeout(connect, backoff); return }
      const onState = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          const state = msg && msg.state
          if (state && state.phase) {
            setSnap({ ...state, http_status: 200 })
            setError(null)
            setLive(true)
            backoff = 2000
            stopPolling()
          }
        } catch (err) { /* ignore a malformed frame */ }
      }
      const onErrorEvent = (ev) => {
        // the backend stream ended (PC unreachable): let EventSource retry, poll meanwhile
        setLive(false)
        startPolling()
      }
      es.addEventListener('state', onState)
      es.addEventListener('error', onErrorEvent)
      es.onerror = () => {
        setLive(false)
        try { es.close() } catch (err) { /* already closed */ }
        es = null
        startPolling()
        if (!closed) {
          reconnect = setTimeout(connect, backoff)
          backoff = Math.min(backoff * 2, 30000)
        }
      }
    }
    connect()
    return () => {
      closed = true
      stopPolling()
      if (reconnect) clearTimeout(reconnect)
      if (es) { try { es.close() } catch (err) { /* already closed */ } }
    }
  }, [refresh, loadState])

  const act = useCallback(async (name, path, body, okNote) => {
    setBusy(name); setNote(null); setError(null)
    try {
      const res = await rest(path, { method: 'POST', body, timeoutMs: 60000 })
      const bad = !res || res.error || res.http_status >= 400 || res.http_status === 0
      if (bad) setError(errorOf(res) || 'refused')
      else setNote((typeof okNote === 'string' && okNote) ? okNote : text(res && (res.note || res.message)) || null)
    } catch (err) {
      setError(String((err && err.message) || err))
    } finally {
      setBusy('')
      loadState()
      if (name.startsWith('select') || name === 'wake') loadModels()
    }
  }, [loadState, loadModels])

  const toggleLogs = useCallback(async () => {
    if (logs) { setLogs(null); return }
    setBusy('logs')
    try {
      const res = await rest('/engine/logs?lines=60', { timeoutMs: 10000 })
      setLogs(res && res.http_status === 200 ? res : { log_tail: errorOf(res) || 'no log' })
    } catch (err) { setLogs({ log_tail: String((err && err.message) || err) }) }
    finally { setBusy('') }
  }, [logs])

  const phase = snap ? text(snap.phase) : ''
  const reachable = Boolean(snap)
  const retired = Boolean(snap && snap.retired)
  const human = Boolean(snap && snap.human)
  const label = !snap ? (error ? 'unreachable' : 'checking…')
    : updBad ? (engineBad ? 'engine update ' + text(upd.state) : 'cadger update ' + text(cadupd.state))
    : human ? 'human · GPU is theirs'
    : retired ? 'retired · off until next boot'
    : phase === 'serving' ? 'serving'
    : phase === 'idle' && !snap.model_selected ? 'idle · no model'
    : phase || 'unknown'
  const dot = error ? 'error' : !snap ? 'idle' : updBad || human || retired ? 'warning'
    : phase === 'serving' ? 'success' : 'idle'
  const model = (snap && snap.model) || {}
  const ref = model.ref || ((model.family && model.model) ? `${model.family}/${model.model}` : '')
  const available = (models && Array.isArray(models.available)) ? models.available : []
  const benchValues = (snap && snap.capabilities && snap.capabilities.bench_values) || []
  const bench = snap && snap.benchmark
  const upd = (snap && snap.engine_update) || {}
  const cadupd = (snap && snap.cadger_update) || {}
  const engineBad = upd.state === 'rolled_back' || upd.state === 'failed'
  const cadgerBad = cadupd.state === 'rolled_back' || cadupd.state === 'failed'
  const updBad = engineBad || cadgerBad

  const children = [
    jsx('div', { key: 'head', className: 'cd-head', children: [
      jsx(StatusDot, { status: dot }),
      jsx('span', { className: 'cd-name', children: 'cadger' }),
      jsx('span', { className: 'cd-pill', children: label }),
    ] }),
  ]
  if (error) children.push(jsx('div', { key: 'e', className: 'cd-err', children: error }))
  if (updBad) children.push(jsx('div', { key: 'upd', className: 'cd-err', children:
    (engineBad ? 'engine update ' + text(upd.state) + (upd.failed_ref ? ' (' + text(upd.failed_ref) + ')' : '')
      + ': ' + text(upd.reason || 'no detail') + ' - previous image kept' : '')
    + (engineBad && cadgerBad ? ' | ' : '')
    + (cadgerBad ? 'cadger update ' + text(cadupd.state)
      + (cadupd.failed_version ? ' (' + text(cadupd.failed_version) + ')' : '')
      + ': ' + text(cadupd.reason || 'no detail') + ' - previous installation kept' : '') }))
  if (note) children.push(jsx('div', { key: 'n', className: 'cd-ok', children: note }))

  children.push(jsx('div', { key: 'hero', className: 'cd-card', children: [
    jsx('div', { className: 'cd-model', 'data-off': !ref, title: text(ref),
      children: ref ? pretty(ref) : (snap ? (snap.model_selected ? 'no model' : 'no model selected') : 'PC gaming unreachable') }),
    jsx('div', { className: 'cd-meta', children: snap
      ? join([snap.engine, model.context ? 'ctx ' + text(model.context) : '', text(model.kv),
              model.vision ? 'vision ' + text(model.vision) : '', 'idle ' + text(snap.idle_seconds) + 's / ' + text(snap.idle_timeout) + 's'])
      : 'set the PC gaming URL and token in the plugin settings' }),
    jsx('div', { className: 'cd-acts', children: [
      jsx(Button, { key: 'w', size: 'micro', variant: 'secondary', disabled: Boolean(busy),
        title: 'Wake-on-LAN magic packet to the PC gaming',
        onClick: () => act('wake', '/wake', undefined, ''),
        children: busy === 'wake' ? 'waking…' : 'Wake' }),
      jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
        onClick: () => act('restart', '/restart', {}, ''),
        children: busy === 'restart' ? 'restarting…' : 'Restart engine' }),
      jsx(Button, { key: 'f', size: 'micro', variant: 'ghost', onClick: refresh, children: 'Refresh' }),
      jsx(Button, { key: 'l', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
        onClick: toggleLogs, children: logs ? 'Hide logs' : 'Logs' }),
    ] }),
  ] }))

  if (bench) {
    children.push(jsx('div', { key: 'bench', className: 'cd-card', children: [
      jsx('div', { className: 'cd-meta', children: join(['benchmark', bench.id, bench.state, bench.mode && 'mode ' + bench.mode]) }),
      jsx('div', { className: 'cd-meta', children: text(bench.message) }),
    ] }))
  }

  if (benchValues.length) {
    children.push(jsx('div', { key: 'benchtitle', className: 'cd-title', children: 'benchmark' }))
    children.push(jsx('div', { key: 'benchacts', className: 'cd-acts', children: benchValues.map((mode) =>
      jsx(Button, { key: mode, size: 'micro', variant: 'ghost', disabled: Boolean(busy),
        title: 'Restarts the engine with TUNE=' + mode + ' (removes the recorded config first)',
        onClick: () => act('bench-' + mode, '/engine/bench', { mode }, 'benchmark ' + mode + ' started — watch the benchmark card'),
        children: busy === 'bench-' + mode ? mode + '…' : 'Bench ' + mode })) }))
  }

  children.push(jsx('div', { key: 'mtitle', className: 'cd-title', children: 'models' }))
  if (available.length) {
    children.push(jsx('div', { key: 'mlist', children: available.map((entry) => {
      const body = selectBody(entry)
      const id = text(entry)
      return jsx('button', { key: id, type: 'button', className: 'cd-row', 'data-current': id === ref,
        disabled: Boolean(busy), title: id,
        onClick: () => body && act('select-' + id, '/model', body, 'model selected: ' + id),
        children: [
          jsx(StatusDot, { key: 'd', status: id === ref ? 'success' : 'idle' }),
          jsx('span', { key: 'n', className: 'cd-row-name', children: pretty(id) }),
          jsx('span', { key: 't', className: 'cd-row-tag', children: id === ref ? 'selected' : '' }),
        ] })
    }) }))
  } else {
    children.push(jsx('div', { key: 'mempty', className: 'cd-err', children:
      'No model list: the PC gaming is asleep or unreachable. Wake it, then Refresh.' }))
  }

  if (logs) {
    children.push(jsx('div', { key: 'ltitle', className: 'cd-title', children: 'engine log' }))
    children.push(jsx('pre', { key: 'logs', className: 'cd-pre', children:
      text((logs.last_start && logs.last_start.result) ? 'last start: ' + logs.last_start.result : '')
      + '\n' + text(logs.log_tail || logs.launch_tail || '') }))
  }

  children.push(jsx('div', { key: 'foot', className: 'cd-foot', children: [
    jsx('span', { key: 'v', className: 'cd-ok', children: join(['cadger', text(snap && snap.version), live ? 'live' : 'polling']) }),
    jsx('span', { key: 'sp', className: 'cd-spacer' }),
    jsx('span', { key: 'p', className: 'cd-ok', children: text(phase) }),
  ] }))

  return jsx('div', { className: 'cd', children })
}

export function CadgerPane() {
  return jsx(Guard, { children: jsx(CadgerBody, {}) })
}

export function CadgerPage() {
  return jsx('div', { className: 'cd-page', children: jsx(Guard, { children: jsx(CadgerBody, {}) }) })
}

export default {
  id: 'cadger',
  name: 'cadger',
  description: 'PC gaming state, models, benchmark and Wake for cadger.',
  register(ctx) {
    rest = (path, options) => ctx.rest(path, options)
    // A disk plugin's CSS is never scanned by Tailwind: inject it once, remove it on unload.
    const style = document.createElement('style')
    style.textContent = CSS
    document.head.append(style)
    if (ctx.onDispose) ctx.onDispose(() => style.remove())

    ctx.register({ id: 'cadger.page', area: ROUTES_AREA, data: { path: '/cadger' }, render: () => jsx(CadgerPage, {}) })
    ctx.register({ id: 'cadger.nav', area: SIDEBAR_NAV_AREA, data: { path: '/cadger', label: 'cadger', codicon: 'server' } })
    ctx.register({ id: 'cadger.pane', area: 'panes', order: 60, render: () => jsx(CadgerPane, {}), data: { placement: 'right', width: '340px' } })
  },
}
