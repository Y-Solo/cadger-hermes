// The cadger pane — a calm control panel for a box that sleeps.
//
// One glance answers "is it serving, what is it serving, is the machine healthy"; one tap
// does everything cadger's API allows to be CHANGED: the served model (with its context, KV
// cache and picture reader), cadger's own settings (idle timeout, engine), the engine's
// flags, environment and settings, the hold, and a restart. The box's ADDRESS and its wake
// MAC are set here too — cadger needs no credential, so these are the only two things a
// person ever has to type, and both are saved to a file the backend re-reads on every call
// (no restart, no environment to edit).
//
// A DISK plugin: plain ESM loaded uncompiled, so the UI is built with jsx() calls rather
// than JSX syntax, its CSS is injected once (Tailwind never scans a plugin's source), and
// every colour comes from a theme variable — never a hardcoded one.
//
// Every value goes through text(): cadger answers with NESTED OBJECTS (cpu:{model,cpus},
// descriptor:{…}), and React refuses an object as a child.
import { jsx } from 'react/jsx-runtime'
import { Component, useCallback, useEffect, useRef, useState } from 'react'
import { Button, StatusDot, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

let rest = async () => ({ error: 'cadger plugin is not registered' })

const CSS = `
.cd{display:flex;flex-direction:column;gap:10px;padding:14px;height:100%;overflow-y:auto;scrollbar-gutter:stable}
.cd-head{display:flex;align-items:center;gap:7px;min-height:20px}
.cd-name{font-size:12.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.01em}
.cd-pill{margin-left:auto;font-size:10px;letter-spacing:.02em;color:var(--ui-text-secondary);border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:2px 9px;white-space:nowrap}
.cd-card{border:1px solid var(--ui-stroke-secondary);border-radius:12px;padding:12px 13px;display:flex;flex-direction:column;gap:3px}
.cd-model{font-size:13.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.015em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-model[data-off=true]{color:var(--ui-text-tertiary);font-weight:500}
.cd-meta{font-size:10.5px;color:var(--ui-text-quaternary);font-variant-numeric:tabular-nums}
.cd-hero-acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:9px}
.cd-err{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);border-left:2px solid var(--ui-text-quaternary);padding:4px 0 4px 9px;word-break:break-word}
.cd-ok{font-size:11px;line-height:1.55;color:var(--ui-text-tertiary);padding:0 2px}
.cd-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:1px 14px;padding:2px 3px}
.cd-stat{display:flex;flex-direction:column;gap:1px;min-width:0;padding:3px 0}
.cd-stat dt{font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:var(--ui-text-quaternary)}
.cd-stat dd{margin:0;font-size:11.5px;color:var(--ui-text-secondary);font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-title{font-size:9.5px;letter-spacing:.11em;text-transform:uppercase;color:var(--ui-text-quaternary);padding:12px 3px 4px}
.cd-row{display:flex;align-items:center;gap:7px;min-height:30px;padding:0 6px;border-radius:8px;min-width:0;width:100%;text-align:left;background:none;border:0;cursor:pointer;font:inherit;color:inherit}
.cd-row:hover{background:var(--chrome-action-hover)}
.cd-row[data-current=true]{background:var(--chrome-action-hover)}
.cd-row[data-current=true] .cd-row-name{color:var(--ui-accent)}
.cd-row-name{font-size:12px;color:var(--ui-text-primary);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-row-tag{margin-left:auto;font-size:9.5px;letter-spacing:.04em;color:var(--ui-text-quaternary);flex-shrink:0}
.cd-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:2px 3px 0}
.cd-field{display:flex;flex-direction:column;gap:3px;min-width:0}
.cd-field > span{font-size:9.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-text-quaternary)}
.cd input,.cd textarea,.cd select{width:100%;min-width:0;background:transparent;border:1px solid var(--ui-stroke-secondary);border-radius:7px;color:var(--ui-text-primary);font-size:11.5px;padding:4px 7px;font-family:inherit}
.cd textarea{font-family:var(--font-mono,monospace);font-size:10.5px;line-height:1.5;resize:vertical}
.cd select{appearance:none;padding-right:18px}
.cd-acts{display:flex;gap:5px;flex-wrap:wrap;padding:7px 3px 0}
.cd-pre{font-family:var(--font-mono,monospace);font-size:10px;line-height:1.5;color:var(--ui-text-tertiary);margin:5px 3px 0;padding:7px 9px;border-left:2px solid var(--ui-stroke-secondary);overflow:auto;white-space:pre-wrap;word-break:break-word;max-height:170px}
.cd-disc{display:flex;align-items:center;gap:6px;width:100%;background:none;border:0;border-top:1px solid var(--ui-stroke-secondary);padding:11px 3px 7px;margin-top:6px;cursor:pointer;font:inherit;color:var(--ui-text-quaternary);font-size:9.5px;letter-spacing:.11em;text-transform:uppercase}
.cd-disc:hover{color:var(--ui-text-secondary)}
.cd-chev{font-size:9px;width:9px}
.cd-foot{display:flex;align-items:center;gap:6px;margin-top:auto;padding-top:12px;flex-wrap:wrap}
.cd-foot .cd-spacer{flex:1}
.cd-page{height:100%;overflow-y:auto}
.cd-page .cd{max-width:660px;margin:0 auto;padding:24px 26px 30px;gap:14px}
.cd-page .cd-model{font-size:19px}
.cd-page .cd-name{font-size:14px}
.cd-page .cd-stat dd,.cd-page .cd-row-name{font-size:12.5px}
.cd-page .cd-stats{grid-template-columns:repeat(auto-fit,minmax(130px,1fr))}
`

// ── formatting ───────────────────────────────────────────────────────────────────────
function text(v) {
  if (v === undefined || v === null || v === '') return ''
  if (typeof v === 'object') return Array.isArray(v) ? v.map(text).join(' ') : JSON.stringify(v)
  return String(v)
}

function join(parts) {
  return parts.map(text).filter((s) => s !== '').join(' · ')
}

function gib(mib) {
  const n = Number(mib)
  return Number.isFinite(n) && String(mib).trim() !== '' ? (n / 1024).toFixed(1) + ' GiB' : text(mib)
}

function uptime(seconds) {
  const s = Number(seconds)
  if (!Number.isFinite(s)) return text(seconds)
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60)
  return join([d ? d + 'd' : '', h ? h + 'h' : '', m + 'm'])
}

// The box calls a gguf "file:Qwen4-…-00001-of-00002.gguf": show the model, not the plumbing.
function pretty(id) {
  return String(id).replace(/-\d{5}-of-\d{5}\.gguf$/i, '').replace(/\.gguf$/i, '')
}

// A cadger reference ("file:name", "family/model", {family,model}) -> {family, model}.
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
  if (!sel) return text(entry)
  return sel.family === 'file' ? sel.model : `${sel.family}/${sel.model}`
}

function parseJson(raw, label, setError) {
  try {
    return JSON.parse(raw || '{}')
  } catch (err) {
    setError(`${label}: invalid JSON — ${String((err && err.message) || err)}`)
    return null
  }
}

function settingsText(body) {
  const keys = body && Array.isArray(body.keys) ? body.keys : null
  if (!keys) return ''
  return keys.map((k) => `${text(k.key)} = ${k.value === null || k.value === undefined ? '—' : text(k.value)}`).join('\n')
}

// ── small pieces ─────────────────────────────────────────────────────────────────────
function Stat(props) {
  const v = text(props.v)
  if (!v) return null
  return jsx('dl', { className: 'cd-stat', children: [
    jsx('dt', { children: props.k }),
    jsx('dd', { title: v, children: v }),
  ] })
}

function Field(props) {
  return jsx('label', { className: 'cd-field', children: [
    jsx('span', { children: props.label }),
    props.children,
  ] })
}

function Disclosure(props) {
  return jsx('div', { children: [
    jsx('button', { type: 'button', className: 'cd-disc', onClick: props.onToggle, children: [
      jsx('span', { className: 'cd-chev', children: props.open ? '▾' : '▸' }),
      jsx('span', { children: props.title }),
    ] }),
    props.open ? jsx('div', { children: props.children }) : null,
  ] })
}

function ModelRow(props) {
  return jsx('button', {
    type: 'button',
    className: 'cd-row',
    'data-current': Boolean(props.current),
    disabled: Boolean(props.busy),
    onClick: props.onSelect,
    title: props.id,
    children: [
      jsx(StatusDot, { status: props.current ? 'success' : 'idle' }),
      jsx('span', { className: 'cd-row-name', children: pretty(refId(props.id)) }),
      jsx('span', { className: 'cd-row-tag', children: props.busy ? 'switching…' : props.current ? 'serving' : '' }),
    ],
  })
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
  const [snap, setSnap] = useState({ status: null, models: null, host: null, engine: null, flags: null, settings: null, hold: null })
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [openEngine, setOpenEngine] = useState(false)
  const [openSettings, setOpenSettings] = useState(false)
  // serving
  const [ctx, setCtx] = useState('')
  const [kv, setKv] = useState('')
  const [vision, setVision] = useState('')
  // cadger's own settings / the box
  const [addr, setAddr] = useState('')
  const [macIn, setMacIn] = useState('')
  const [idle, setIdle] = useState('')
  const [engineName, setEngineName] = useState('')
  // engine files
  const [envSet, setEnvSet] = useState('')
  const [envUnset, setEnvUnset] = useState('')
  const [flagSet, setFlagSet] = useState('')
  const [flagClear, setFlagClear] = useState('')
  const [settingsSet, setSettingsSet] = useState('')
  const seeded = useRef(false)

  const load = useCallback(async () => {
    // allSettled, not all: ONE refused call (a stale app session, a route the gateway has not
    // mounted yet, a box that is merely asleep) must not blank the whole pane — whatever
    // answered still renders, and the caller gets null for what did not.
    const paths = ['/status', '/models', '/host', '/engine', '/engine/flags',
                   '/engine/settings', '/hold']
    const settled = await Promise.allSettled(paths.map((path) => rest(path, { timeoutMs: 8000 })))
    const [status, models, host, engine, flags, settings, hold] =
      settled.map((r) => (r.status === 'fulfilled' ? r.value : null))
    setSnap({ status, models, host, engine, flags, settings, hold })
    return status
  }, [])

  const refresh = useCallback(async () => {
    const status = await load()
    setError(status
      ? null
      : 'the plugin backend did not answer — its route is not mounted yet, or the app session '
        + 'expired. Reload desktop plugins (Cmd-K), and reconnect the app if this persists.')
  }, [load])

  useEffect(() => {
    refresh()
    // A cadger box sleeps most of the time: a slow liveness check, not a gauge. /health
    // deliberately does NOT re-arm the machine's idle timer.
    const timer = setInterval(refresh, 15000)
    return () => clearInterval(timer)
  }, [refresh])

  const act = useCallback(async (name, path, body, okNote) => {
    setBusy(name); setNote(null)
    try {
      const res = await rest(path, { method: 'POST', body, timeoutMs: 90000 })
      if (res && res.ok === false) setError(text(res.note) || 'refused')
      else { setError(null); if (okNote) setNote(typeof okNote === 'string' ? okNote : text(res && res.note) || null) }
    } catch (err) {
      setError(String((err && err.message) || err))
    } finally {
      setBusy('')
      refresh()
    }
  }, [refresh])

  const { status, models, host, engine, flags, settings, hold } = snap
  const cfg = (status && status.config) || {}
  const state = (status && status.x_llm_state) || (models && models.state) || null
  const reachable = Boolean(status && status.health_status)
  const active = models && models.active
  const activeId = active ? refId(active) : ''
  const available = (models && Array.isArray(models.available)) ? models.available : []
  const known = (models && Array.isArray(models.known)) ? models.known : []
  const eng = engine && engine.engine !== undefined ? engine : null
  const desc = (eng && eng.descriptor) || {}
  const hasMac = Boolean(status && status.mac_set)
  const held = Boolean(hold && hold.hold)

  // Load the CURRENT values into the editable fields: "edit what is already defined".
  const reseed = useCallback(() => {
    setAddr(text(status && status.api_url)); setMacIn(text(status && status.mac))
    setIdle(text(cfg.idle_timeout)); setEngineName(text(cfg.engine))
    setCtx(text(active && active.context)); setKv(text(active && active.kv))
    const seen = text(active && active.vision)
    setVision(['yes', 'no', 'gpu', 'cpu'].includes(seen) ? seen : '')
    setFlagSet(Array.isArray(flags && flags.flags) ? JSON.stringify(flags.flags) : '')
    setEnvSet(eng && eng.env && Object.keys(eng.env).length ? JSON.stringify(eng.env) : '')
    if (settings && Array.isArray(settings.keys)) {
      const obj = {}
      for (const k of settings.keys) if (k && k.key) obj[text(k.key)] = k.value
      setSettingsSet(Object.keys(obj).length ? JSON.stringify(obj, null, 1) : '')
    }
  }, [status, active, flags, eng, settings, cfg.idle_timeout, cfg.engine])

  useEffect(() => {
    if (!status) return
    if (!seeded.current) { reseed(); seeded.current = true; return }
    // A field left empty while the values are now known: fill it. The first load may have
    // happened when the backend could not answer yet, and an empty box would stay empty.
    if (!addr && text(status.api_url)) setAddr(text(status.api_url))
    if (!macIn && text(status.mac)) setMacIn(text(status.mac))
    if (!idle && cfg.idle_timeout !== undefined) setIdle(text(cfg.idle_timeout))
    if (!engineName && cfg.engine) setEngineName(text(cfg.engine))
    if (!ctx && active && active.context) setCtx(text(active.context))
    if (!kv && active && active.kv) setKv(text(active.kv))
  }, [status, reseed, addr, macIn, idle, engineName, ctx, kv, active, cfg.idle_timeout, cfg.engine])

  const stateLabel = !status ? 'checking…'
    : !reachable ? 'asleep'
    : state === 'busy' ? 'busy · GPU is a human’s'
    : state === 'no model' ? 'free · no model' : 'free'
  const dot = !status || error ? 'error' : !reachable ? 'idle' : state === 'busy' ? 'warning' : 'success'

  const children = [
    jsx('div', { key: 'head', className: 'cd-head', children: [
      jsx(StatusDot, { status: dot }),
      jsx('span', { className: 'cd-name', children: 'cadger' }),
      jsx('span', { className: 'cd-pill', children: stateLabel }),
    ] }),
  ]
  if (error) children.push(jsx('div', { key: 'e', className: 'cd-err', children: error }))
  if (note) children.push(jsx('div', { key: 'n', className: 'cd-ok', children: note }))

  // ── hero: what is serving ────────────────────────────────────────────────────
  children.push(jsx('div', { key: 'hero', className: 'cd-card', children: [
    jsx('div', { className: 'cd-model', 'data-off': !activeId, title: text(activeId),
      children: activeId ? pretty(activeId) : (reachable ? 'no model selected' : 'asleep') }),
    jsx('div', { className: 'cd-meta', children: active
      ? join(['ctx ' + text(active.context), text(active.kv), 'vision ' + text(active.vision)])
      : (reachable ? 'pick a model below' : 'wake the box to talk to it') }),
    jsx('div', { className: 'cd-hero-acts', children: [
      jsx(Button, { key: 'w', size: 'micro', variant: 'secondary',
        disabled: Boolean(busy) || !hasMac,
        title: hasMac ? '' : 'set a wake MAC in Settings — a powered-off machine only answers a magic packet',
        onClick: () => act('wake', '/wake', undefined, 'magic packet sent — the box boots in a minute or two'),
        children: busy === 'wake' ? 'waking…' : 'Wake' }),
      jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', onClick: refresh, children: busy ? '…' : 'Refresh' }),
      jsx(Button, { key: 'c', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
        onClick: () => act('cache', '/catalogue/refresh', undefined, true),
        children: 'Model list' }),
    ] }),
  ] }))

  // ── the machine, at a glance ─────────────────────────────────────────────────
  if (host && (host.cpu || host.memory || host.gpu)) {
    const cpu = host.cpu || {}, mem = host.memory || {}, disk = host.disk || {}, gpu = host.gpu || {}
    children.push(jsx('div', { key: 'stats', className: 'cd-stats', children: [
      jsx(Stat, { key: 'g', k: 'gpu', v: join([gpu.name, gpu.vram_mib ? gib(gpu.vram_mib) : '']) }),
      jsx(Stat, { key: 'm', k: 'memory', v: mem.total_mib ? `${gib(mem.available_mib)} free of ${gib(mem.total_mib)}` : '' }),
      jsx(Stat, { key: 'd', k: 'disk', v: disk.total_gib ? `${text(disk.free_gib)} GiB free of ${text(disk.total_gib)}` : '' }),
      jsx(Stat, { key: 'l', k: 'load', v: Array.isArray(host.load) ? host.load.join(' · ') : host.load }),
      jsx(Stat, { key: 'u', k: 'up', v: uptime(host.uptime_s) }),
      jsx(Stat, { key: 'c', k: 'cpu', v: join([cpu.model, cpu.cpus ? cpu.cpus + ' threads' : '']) }),
    ] }))
  }

  // ── models ───────────────────────────────────────────────────────────────────
  children.push(jsx('div', { key: 'mtitle', className: 'cd-title', children: 'models' }))
  if (available.length || activeId) {
    const listed = available.length ? available : [active]
    children.push(jsx('div', { key: 'mlist', children: listed.map((entry) => {
      const id = refId(entry)
      return jsx(ModelRow, { key: id, id, current: id === activeId, busy,
        onSelect: () => act('select-' + id, '/select', referenceToSelect(entry) || {}) })
    }) }))
    children.push(jsx('div', { key: 'tune', className: 'cd-grid', children: [
      jsx(Field, { key: 'c', label: 'context', children:
        jsx('input', { value: ctx, placeholder: text((active && active.context) || '262144'), onChange: (e) => setCtx(e.target.value) }) }),
      jsx(Field, { key: 'k', label: 'kv', children:
        jsx('input', { value: kv, placeholder: text((active && active.kv) || 'q8_0'), onChange: (e) => setKv(e.target.value) }) }),
      jsx(Field, { key: 'v', label: 'vision', children:
        jsx('select', { value: vision, onChange: (e) => setVision(e.target.value), children: [
          jsx('option', { value: '', children: text((active && active.vision) || 'as is') }),
          ...['yes', 'no', 'gpu', 'cpu'].map((o) => jsx('option', { key: o, value: o, children: o })),
        ] }) }),
    ] }))
    children.push(jsx('div', { key: 'tacts', className: 'cd-acts', children:
      jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
        onClick: () => act('sel', '/select', {
          ...(referenceToSelect(active) || {}),
          ...(ctx ? { context: ctx.trim() } : {}),
          ...(kv ? { kv: kv.trim() } : {}),
          ...(vision ? { vision } : {}),
        }), children: 'Apply to serving model' }) }))
    if (known.length) children.push(jsx('div', { key: 'k', className: 'cd-ok',
      children: 'not offered: ' + known.map((k) => pretty(refId(k))).join(', ') }))
  } else {
    children.push(jsx('div', { key: 'mempty', className: 'cd-err', children:
      'Nothing to list yet: cadger\'s catalogue is a cache, filled only while the box is awake — nothing is invented. Wake the box, then press Model list.' }))
  }

  // ── engine & advanced ────────────────────────────────────────────────────────
  children.push(jsx(Disclosure, { key: 'eng', title: 'engine & advanced', open: openEngine,
    onToggle: () => setOpenEngine(!openEngine), children: [
      jsx('div', { key: 'reload', className: 'cd-acts', children:
        jsx(Button, { size: 'micro', variant: 'ghost', disabled: Boolean(busy), onClick: reseed,
          children: 'Load current values into the fields' }) }),
      eng ? jsx('div', { key: 'd', children: [
        jsx('div', { className: 'cd-meta', children: join([desc.TITLE || desc.NAME || eng.engine, desc.GIST]) }),
        jsx('div', { className: 'cd-meta', children: eng.tuning
          ? join(['ctx ' + text(eng.tuning.context), text(eng.tuning.kv), 'vision ' + text(eng.tuning.vision)]) : '' }),
        eng.last_start ? jsx('div', { className: 'cd-meta', children: join(['started', text(eng.last_start.result),
          eng.last_start.pid ? 'pid ' + text(eng.last_start.pid) : '']) }) : null,
        eng.engine_args ? jsx('pre', { className: 'cd-pre', children: text(eng.engine_args) }) : null,
        eng.env ? jsx('pre', { className: 'cd-pre', children: JSON.stringify(eng.env, null, 1) }) : null,
        eng.log_tail ? jsx('pre', { className: 'cd-pre', children: text(eng.log_tail) }) : null,
      ] }) : null,

      jsx('div', { key: 'ft', className: 'cd-title', children: 'flags (argv the engine keeps)' }),
      jsx('div', { key: 'fv', className: 'cd-meta', children: Array.isArray(flags && flags.flags) ? flags.flags.join(' ') : '' }),
      jsx('div', { key: 'fg', children: [
        jsx(Field, { key: 's', label: 'set (json array — edit in place)', children:
          jsx('textarea', { rows: 3, value: flagSet, placeholder: '["--threads","8"]', onChange: (e) => setFlagSet(e.target.value) }) }),
        jsx(Field, { key: 'c', label: 'clear (names)', children:
          jsx('input', { value: flagClear, placeholder: '--tail-skip', onChange: (e) => setFlagClear(e.target.value) }) }),
      ] }),
      jsx('div', { key: 'fa', className: 'cd-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => {
            const body = {}
            if (flagSet) { const v = parseJson(flagSet, 'flags set', setError); if (!Array.isArray(v)) return v === null ? null : setError('flags set: expected a JSON array'); body.set = v }
            if (flagClear) body.clear = flagClear.split(',').map((s) => s.trim()).filter(Boolean)
            if (!body.set && !body.clear) return setError('flags: give a set array or clear names')
            return act('flags', '/engine/flags', body)
          }, children: 'Apply flags' }) }),

      jsx('div', { key: 'et', className: 'cd-title', children: 'environment (engine.env)' }),
      jsx('div', { key: 'eg', children: [
        jsx(Field, { key: 's', label: 'set (json object — edit in place)', children:
          jsx('textarea', { rows: 3, value: envSet, placeholder: '{"MTP":"on"}', onChange: (e) => setEnvSet(e.target.value) }) }),
        jsx(Field, { key: 'u', label: 'unset (names)', children:
          jsx('input', { value: envUnset, placeholder: 'MTP', onChange: (e) => setEnvUnset(e.target.value) }) }),
      ] }),
      jsx('div', { key: 'ea', className: 'cd-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => {
            const body = {}
            if (envSet) { const v = parseJson(envSet, 'env set', setError); if (!v || typeof v !== 'object' || Array.isArray(v)) return v === null ? null : setError('env set: expected a JSON object'); body.set = v }
            if (envUnset) body.unset = envUnset.split(',').map((s) => s.trim()).filter(Boolean)
            if (!body.set && !body.unset) return setError('env: give a set object or unset names')
            return act('env', '/engine/env', body, true)
          }, children: 'Apply environment' }) }),

      jsx('div', { key: 'st', className: 'cd-title', children: 'engine settings' }),
      jsx('pre', { key: 'sv', className: 'cd-pre', children: settingsText(settings) }),
      jsx('div', { key: 'sq', children:
        jsx(Field, { key: 's', label: 'set (json object — edit in place)', children:
          jsx('textarea', { rows: 5, value: settingsSet, placeholder: '{"sampling.temperature":0.7}', onChange: (e) => setSettingsSet(e.target.value) }) }) }),
      jsx('div', { key: 'sa', className: 'cd-acts', children: [
        jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
          onClick: reseed, children: 'Re-read' }),
        jsx(Button, { key: 'a', size: 'micro', variant: 'secondary', disabled: Boolean(busy || !settingsSet),
          onClick: () => { const v = parseJson(settingsSet, 'settings', setError); if (v) act('settings', '/engine/settings', { set: v }, true) },
          children: 'Apply settings' }),
      ] }),
    ] }))

  // ── settings: the box, and cadger's own knobs ────────────────────────────────
  children.push(jsx(Disclosure, { key: 'set', title: 'settings', open: openSettings,
    onToggle: () => setOpenSettings(!openSettings), children: [
      jsx('div', { key: 'bt', className: 'cd-title', children: 'the box' }),
      jsx('div', { key: 'bg', className: 'cd-grid', children: [
        jsx(Field, { key: 'a', label: 'address', children:
          jsx('input', { value: addr, placeholder: '192.168.10.204:8081', onChange: (e) => setAddr(e.target.value) }) }),
        jsx(Field, { key: 'm', label: 'wake mac · optional', children:
          jsx('input', { value: macIn, placeholder: '18:c0:4d:29:79:d8', onChange: (e) => setMacIn(e.target.value) }) }),
      ] }),
      jsx('div', { key: 'ba', className: 'cd-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => act('box', '/box', { api_url: addr, mac: macIn }, true),
          children: 'Save box' }) }),
      jsx('div', { key: 'bh', className: 'cd-ok', children: hasMac
        ? 'Wake works: the box answers a magic packet when it is powered off.'
        : 'No MAC: everything works while the box is on; Wake stays disabled.' }),

      jsx('div', { key: 'ct', className: 'cd-title', children: 'cadger' }),
      jsx('div', { key: 'cg', className: 'cd-grid', children: [
        jsx(Field, { key: 'i', label: 'idle off · s (0 = never)', children:
          jsx('input', { value: idle, placeholder: text(cfg.idle_timeout), onChange: (e) => setIdle(e.target.value) }) }),
        jsx(Field, { key: 'e', label: 'engine (installed name)', children:
          jsx('input', { value: engineName, placeholder: text(cfg.engine), onChange: (e) => setEngineName(e.target.value) }) }),
      ] }),
      jsx('div', { key: 'ca', className: 'cd-acts', children:
        jsx(Button, { size: 'micro', variant: 'secondary', disabled: Boolean(busy),
          onClick: () => {
            const body = {}
            if (idle !== '') body.idle_timeout = Number(idle)
            if (engineName) body.engine = engineName.trim()
            if (!Object.keys(body).length) return setError('cadger: nothing to set')
            return act('cfg', '/config', body, true)
          }, children: 'Apply cadger settings' }) }),

      jsx('div', { key: 'ht', className: 'cd-title', children: 'engine control' }),
      jsx('div', { key: 'ha', className: 'cd-acts', children: [
        jsx(Button, { key: 'h', size: 'micro', variant: held ? 'secondary' : 'ghost', disabled: Boolean(busy),
          onClick: () => act('hold', '/hold', { on: !held }, held ? 'engine released — it parks when a human is at the keyboard' : 'engine held up — it serves even while a human is at the keyboard'),
          children: held ? 'Release hold' : 'Hold engine up' }),
        jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
          onClick: () => act('restart', '/engine/restart', undefined, 'restart requested'),
          children: busy === 'restart' ? 'restarting…' : 'Restart engine' }),
      ] }),
      jsx('div', { key: 'hs', className: 'cd-ok', children: held
        ? 'held: the engine keeps running even with a human at the keyboard (' + text(hold && hold.state) + ')'
        : 'not held: the engine parks as soon as a human is at the keyboard (' + text(hold && hold.state) + ')' }),
    ] }))

  children.push(jsx('div', { key: 'foot', className: 'cd-foot', children: [
    jsx('span', { key: 'v', className: 'cd-ok', children: join(['cadger', text(status && status.version && status.version.version), text(cfg.auth)]) }),
    jsx('span', { key: 'sp', className: 'cd-spacer' }),
    jsx('span', { key: 'a', className: 'cd-ok', title: text(status && status.api_url), children: text(status && status.api_url) }),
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
  description: 'A calm control panel for a cadger box: state, models, machine, and every setting its API lets you change.',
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
    ctx.register({ id: 'cadger.pane', area: 'panes', order: 60, render: () => jsx(CadgerPane, {}), data: { placement: 'right', width: '340px' } })
  },
}