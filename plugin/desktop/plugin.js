// The cadger pane — a calm control panel for a PC gaming that serves an LLM only
// while nobody is using it.
//
// Simple by default: one status card, one useful action, plain-language status.
// Expert on demand (the ⋯ menu, or the ui_mode / ui_sections plugin settings):
// models, engine (restart + logs), benchmark and update sections.
//
// Live state comes from the controller's SSE stream, relayed by the plugin's
// dashboard backend (GET /api/plugins/cadger/events -> GET /api/v1/events);
// if the stream cannot be opened or drops, the pane falls back to polling
// GET /state with an exponential backoff (2s -> 4s -> ... -> 30s).
//
// Backup & restore (⋯ menu): one portable JSON file carries the Hermes plugin
// settings and, when the PC gaming answers, its non-secret config profile. The
// API token is excluded unless explicitly ticked, and a restore never writes
// it into Hermes: the pane offers a copy button and the user pastes it in the
// plugin's token field.
//
// A DISK plugin: plain ESM loaded uncompiled, UI built with jsx() calls, CSS
// injected once, colours from theme variables only.
import { jsx } from 'react/jsx-runtime'
import { Component, useCallback, useEffect, useState } from 'react'
import { Button, StatusDot, host, useValue, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

let rest = async () => ({ http_status: 0, error: { code: 'not_ready', message: 'cadger plugin is not registered' } })

const EVENTS_URL = '/api/plugins/cadger/events'
const MODE_KEY = 'cadger.ui.mode'

const CSS = `
.cd{display:flex;flex-direction:column;gap:10px;padding:14px;height:100%;overflow-y:auto;scrollbar-gutter:stable;box-sizing:border-box}
.cd *{box-sizing:border-box}
.cd button:focus-visible,.cd summary:focus-visible,.cd input:focus-visible{outline:1px solid var(--ui-accent);outline-offset:2px}
.cd-head{display:flex;align-items:center;gap:7px;min-height:22px;min-width:0}
.cd-name{font-size:12.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.01em}
.cd-pill{margin-left:auto;font-size:10px;letter-spacing:.02em;color:var(--ui-text-secondary);border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:2px 9px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:55%}
.cd-iconbtn{flex-shrink:0;width:24px;height:24px;display:inline-flex;align-items:center;justify-content:center;border:0;border-radius:6px;background:none;color:var(--ui-text-tertiary);font:inherit;font-size:14px;line-height:1;cursor:pointer;padding:0}
.cd-iconbtn:hover{background:var(--chrome-action-hover);color:var(--ui-text-primary)}
.cd-iconbtn[disabled]{opacity:.45;cursor:default}
.cd-menu{display:flex;flex-direction:column;gap:2px;border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:4px}
.cd-menuitem{display:block;width:100%;text-align:left;background:none;border:0;border-radius:6px;padding:6px 8px;font:inherit;font-size:11.5px;color:var(--ui-text-secondary);cursor:pointer;line-height:1.4}
.cd-menuitem:hover{background:var(--chrome-action-hover);color:var(--ui-text-primary)}
.cd-card{border:1px solid var(--ui-stroke-secondary);border-radius:12px;padding:12px 13px;display:flex;flex-direction:column;gap:4px;min-width:0}
.cd-model{font-size:13.5px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.015em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-model[data-off=true]{color:var(--ui-text-tertiary);font-weight:500}
.cd-meta{font-size:10.5px;color:var(--ui-text-quaternary);font-variant-numeric:tabular-nums;line-height:1.55;word-break:break-word}
.cd-hint{font-size:11px;line-height:1.55;color:var(--ui-text-tertiary);margin:0}
.cd-acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;align-items:center}
.cd-primary{align-self:flex-start;margin-top:8px;display:inline-flex;align-items:center;gap:6px;border:1px solid var(--ui-accent);border-radius:999px;background:none;color:var(--ui-accent);font:inherit;font-size:11.5px;font-weight:500;padding:5px 13px;cursor:pointer;line-height:1.4}
.cd-primary:hover{background:var(--chrome-action-hover)}
.cd-primary[disabled]{opacity:.55;cursor:default}
.cd-err{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);border-left:2px solid var(--ui-text-quaternary);padding:4px 0 4px 9px;word-break:break-word}
.cd-ok{font-size:11px;line-height:1.55;color:var(--ui-text-tertiary);padding:0 2px;word-break:break-word}
.cd-alert{display:flex;flex-direction:column;gap:4px;border-left:2px solid var(--ui-text-quaternary);padding:4px 0 4px 9px}
.cd-alert-text{font-size:11px;line-height:1.55;color:var(--ui-text-secondary);word-break:break-word}
.cd-linkbtn{align-self:flex-start;background:none;border:0;padding:0;font:inherit;font-size:10.5px;color:var(--ui-accent);cursor:pointer}
.cd-linkbtn:hover{text-decoration:underline}
.cd-row{display:flex;align-items:center;gap:7px;min-height:30px;padding:0 6px;border-radius:8px;min-width:0;width:100%;text-align:left;background:none;border:0;cursor:pointer;font:inherit;color:inherit}
.cd-row:hover{background:var(--chrome-action-hover)}
.cd-row[data-current=true]{background:var(--chrome-action-hover)}
.cd-row[data-current=true] .cd-row-name{color:var(--ui-accent)}
.cd-row[disabled]{cursor:default;opacity:.6}
.cd-row-name{font-size:12px;color:var(--ui-text-primary);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cd-row-tag{margin-left:auto;font-size:9.5px;letter-spacing:.04em;color:var(--ui-text-quaternary);flex-shrink:0}
.cd-pre{font-family:var(--font-mono,monospace);font-size:10px;line-height:1.5;color:var(--ui-text-tertiary);margin:4px 0 0;padding:7px 9px;border-left:2px solid var(--ui-stroke-secondary);overflow:auto;white-space:pre-wrap;word-break:break-word;max-height:180px}
.cd-foot{display:flex;align-items:center;gap:6px;margin-top:auto;padding-top:12px;flex-wrap:wrap}
.cd-foot .cd-spacer{flex:1}
.cd-sect{border-top:1px solid var(--ui-stroke-secondary);padding-top:8px;margin-top:2px}
.cd-sect>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:6px;font-size:9.5px;letter-spacing:.11em;text-transform:uppercase;color:var(--ui-text-quaternary);padding:2px 0;user-select:none}
.cd-sect>summary::-webkit-details-marker{display:none}
.cd-sect>summary::before{content:'\\25B8';font-size:8px;letter-spacing:0;display:inline-block;width:8px}
.cd-sect[open]>summary::before{content:'\\25BE'}
.cd-sect>summary:hover{color:var(--ui-text-secondary)}
.cd-sect-body{display:flex;flex-direction:column;gap:6px;padding-top:4px}
.cd-switch{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:30px;font-size:11.5px;line-height:1.4;color:var(--ui-text-secondary);cursor:pointer}
.cd-switch input{accent-color:var(--ui-accent);margin:0;flex-shrink:0}
.cd-switch[data-disabled=true]{opacity:.55;cursor:default}
.cd-check{display:flex;align-items:flex-start;gap:7px;font-size:11.5px;line-height:1.5;color:var(--ui-text-secondary);cursor:pointer}
.cd-check input{accent-color:var(--ui-accent);margin:2px 0 0;flex-shrink:0}
.cd-sub{display:block;font-size:10.5px;line-height:1.5;color:var(--ui-text-quaternary)}
.cd-box{border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:6px}
.cd-h2{font-size:13px;font-weight:600;color:var(--ui-text-primary);margin:0;letter-spacing:-.01em}
.cd-subh{font-size:10.5px;font-weight:600;letter-spacing:.02em;color:var(--ui-text-secondary);margin:0}
.cd-kv{display:flex;flex-direction:column;gap:2px;padding:3px 0}
.cd-kv-k{font-size:10.5px;color:var(--ui-text-quaternary);line-height:1.4}
.cd-kv-v{font-size:11.5px;color:var(--ui-text-primary);line-height:1.45;word-break:break-word}
.cd-kv-v[data-old=true]{color:var(--ui-text-tertiary);text-decoration:line-through}
.cd-backbar{display:flex;align-items:center;gap:8px;min-height:24px}
.cd-page{height:100%;overflow-y:auto}
.cd-page .cd{max-width:640px;margin:0 auto;padding:24px 26px 30px;gap:14px}
.cd-page .cd-model{font-size:19px}
.cd-page .cd-name{font-size:14px}
.cd-page .cd-h2{font-size:15px}
`

// ── translations ─────────────────────────────────────────────────────────────
const STRINGS = {
  fr: {
    checking: 'Vérification…', unreachable: 'Injoignable', unknown: 'Inconnu',
    phaseReady: 'Prêt', phaseStarting: 'Démarrage…', phaseHuman: 'Utilisé par une personne',
    phaseRetired: 'En veille jusqu’au prochain réveil', phaseBench: 'Test en cours',
    phasePoweringOff: 'Extinction…', updateRolledBackShort: 'Mise à jour annulée',
    updateAttention: 'Mise à jour à vérifier', noModelTitle: 'Aucun modèle sélectionné',
    unreachableTitle: 'PC gaming injoignable',
    offlineHint: 'Vérifiez qu’il est branché, puis réveillez-le.',
    notConfigured: 'Renseignez l’URL et le jeton dans les réglages du plugin cadger.',
    noMac: 'Ajoutez l’adresse MAC dans les réglages pour pouvoir réveiller le PC gaming.',
    noModelHint: 'Choisissez un modèle dans Hermes ou activez le mode expert.',
    ctx: 'contexte', visionOn: 'lecture d’images', visionNo: 'texte seul', idle: 'inactivité',
    idleNever: 'extinction auto désactivée',
    wake: 'Réveiller le PC gaming', waking: 'Réveil en cours…', starting: 'Démarrage…',
    humanTitle: 'Le GPU est utilisé par une personne.',
    humanHint: 'cadger reprendra au prochain démarrage du PC gaming.',
    retiredHint: 'cadger revient au prochain réveil (après extinction complète).',
    poweringOffHint: 'Le PC gaming s’éteint.',
    readyNoAction: 'Prêt à répondre.',
    rollbackEngine: 'Mise à jour du moteur annulée — l’ancienne version a été restaurée automatiquement.',
    rollbackCadger: 'Mise à jour de cadger annulée — l’ancienne version a été restaurée automatiquement.',
    failedEngine: 'La dernière mise à jour du moteur a échoué — l’ancienne version reste en place.',
    failedCadger: 'La dernière mise à jour de cadger a échoué — l’ancienne installation reste en place.',
    details: 'Détails', hideDetails: 'Masquer les détails', copyDiag: 'Copier le diagnostic', copied: 'Copié ✓',
    copyFailed: 'Copie impossible', refresh: 'Actualiser', menu: 'Plus d’options',
    menuBackup: 'Sauvegarde et restauration', menuExpert: 'Mode expert', menuSimple: 'Mode simple',
    back: 'Retour', models: 'Modèles', engineSec: 'Moteur', benchmark: 'Benchmark', updates: 'Mises à jour',
    restart: 'Redémarrer le moteur', restarting: 'Redémarrage…', logs: 'Journal', hideLogs: 'Masquer le journal',
    engineLog: 'Journal du moteur', selected: 'sélectionné',
    noModels: 'Aucun modèle : le PC gaming est éteint ou injoignable.',
    benchMode: 'Lancer', benchStarting: 'Lancement…', benchCard: 'Test en cours',
    benchStarted: 'test lancé — suivez la carte benchmark',
    engineUpdate: 'Mise à jour du moteur', cadgerUpdate: 'Mise à jour de cadger',
    autoEngine: 'Mises à jour automatiques du moteur', autoCadger: 'Mises à jour automatiques de cadger',
    autoUpdateNote: 'S’appliquent à la prochaine passe du minuteur de mise à jour.',
    settingsSaved: 'Réglage enregistré.', updatesUnavailable: 'Réglages indisponibles : le PC gaming ne répond pas.',
    never: 'jamais', checked: 'vérifié', settingsWord: 'Réglage',
    errBackend: 'Le module cadger n’a pas répondu.', errToken: 'Jeton d’API manquant ou invalide.',
    errUnreachable: 'Le PC gaming est injoignable (éteint ou hors réseau).',
    notInstalledShort: 'Non installé',
    notInstalled: 'Le plugin cadger n’est pas installé pour cet agent. Installez-le dans cet agent ou ouvrez un agent qui l’a.',
    backupTitle: 'Sauvegarde et restauration',
    backupIntro: 'Un seul fichier JSON pour retrouver vos réglages après une réinstallation de Hermes ou du PC gaming.',
    includeToken: 'Inclure le jeton d’API', includeTokenHint: 'Décoché par défaut. Le jeton serait écrit en clair dans le fichier.',
    includePc: 'Inclure la configuration du PC gaming', includePcHint: 'Modèle, contexte, réglages du moteur. Le PC gaming doit être joignable.',
    download: 'Télécharger la sauvegarde', downloading: 'Préparation…', backupDone: 'Sauvegarde téléchargée.',
    backupFailed: 'La sauvegarde n’a pas pu être créée.',
    restoreTitle: 'Restaurer depuis un fichier', restorePick: 'Choisir un fichier…', reading: 'Lecture…',
    badFile: 'Ce fichier n’est pas une sauvegarde cadger valide : ',
    previewTitle: 'Aperçu avant application', hermesChanges: 'Réglages Hermes', pcChanges: 'Configuration du PC gaming',
    noHermesChange: 'Aucun changement côté Hermes.', noPcChange: 'Aucun changement côté PC gaming.',
    pcNotIncluded: 'Cette sauvegarde ne contient pas de configuration du PC gaming.',
    pcUnreachable: 'PC gaming injoignable : sa configuration ne peut pas être restaurée maintenant.',
    apply: 'Appliquer', applying: 'Application…', cancel: 'Annuler', applied: 'Restauration effectuée.',
    appliedPartial: 'Restauration partielle : lisez les messages ci-dessous.',
    tokenBoxTitle: 'Ce fichier contient un jeton d’API.',
    tokenBoxHint: 'Il n’est jamais écrit dans Hermes automatiquement. Copiez-le, puis collez-le dans Réglages → Plugins → cadger (API token).',
    copyToken: 'Copier le jeton', tokenCopied: 'Jeton copié ✓',
    backupNote: 'Les fichiers de modèles (GGUF) et les journaux ne sont pas inclus.',
    hermesLabels: { url: 'URL du PC gaming', mac: 'Adresse MAC de réveil', wake_timeout: 'Délai de réveil (s)', ui_mode: 'Mode d’interface', ui_language: 'Langue de l’interface', ui_sections: 'Sections expertes', 'provider.url': 'URL du fournisseur' },
    pcLabels: { engine: 'Moteur', 'settings.idle_timeout': 'Extinction automatique (s)', 'settings.engine_auto_update': 'Mises à jour auto du moteur', 'settings.cadger_auto_update': 'Mises à jour auto de cadger', 'model.ref': 'Modèle', 'model.family': 'Famille', 'model.model': 'Nom du modèle', 'model.context': 'Contexte', 'model.kv': 'Cache KV', 'model.vision': 'Lecture d’images', engine_env: 'Variables du moteur', engine_flags: 'Options du modèle' },
    on: 'oui', off: 'non', emptyDash: '—',
    stateLabels: { verified: 'vérifiée', applied: 'appliquée', pending: 'en attente', ready: 'prête à appliquer', rolled_back: 'annulée', failed: 'échouée', rollback_failed: 'restauration échouée', rejected: 'refusée', available: 'disponible', up_to_date: 'à jour', disabled: 'désactivée', deferred: 'reportée au prochain démarrage', serving: 'en cours de vérification' },
  },
  en: {
    checking: 'Checking…', unreachable: 'Unreachable', unknown: 'Unknown',
    phaseReady: 'Ready', phaseStarting: 'Starting…', phaseHuman: 'In use by a person',
    phaseRetired: 'Asleep until next wake', phaseBench: 'Benchmark running',
    phasePoweringOff: 'Powering off…', updateRolledBackShort: 'Update rolled back',
    updateAttention: 'Update needs attention', noModelTitle: 'No model selected',
    unreachableTitle: 'PC gaming unreachable',
    offlineHint: 'Check that it is plugged in, then wake it.',
    notConfigured: 'Set the PC gaming URL and token in the cadger plugin settings.',
    noMac: 'Add the wake MAC address in the settings to wake the PC gaming.',
    noModelHint: 'Pick a model in Hermes, or switch to expert mode.',
    ctx: 'context', visionOn: 'reads images', visionNo: 'text only', idle: 'idle',
    idleNever: 'auto power-off disabled',
    wake: 'Wake the PC gaming', waking: 'Waking…', starting: 'Starting…',
    humanTitle: 'Someone is using the GPU.',
    humanHint: 'cadger will resume at the next PC gaming boot.',
    retiredHint: 'cadger returns on the next wake (after a full power-off).',
    poweringOffHint: 'The PC gaming is powering off.',
    readyNoAction: 'Ready to answer.',
    rollbackEngine: 'Engine update rolled back — the previous version was restored automatically.',
    rollbackCadger: 'cadger update rolled back — the previous version was restored automatically.',
    failedEngine: 'The last engine update failed — the previous version is still in place.',
    failedCadger: 'The last cadger update failed — the previous installation is still in place.',
    details: 'Details', hideDetails: 'Hide details', copyDiag: 'Copy diagnostic', copied: 'Copied ✓',
    copyFailed: 'Copy failed', refresh: 'Refresh', menu: 'More options',
    menuBackup: 'Backup and restore', menuExpert: 'Expert mode', menuSimple: 'Simple mode',
    back: 'Back', models: 'Models', engineSec: 'Engine', benchmark: 'Benchmark', updates: 'Updates',
    restart: 'Restart engine', restarting: 'Restarting…', logs: 'Logs', hideLogs: 'Hide logs',
    engineLog: 'Engine log', selected: 'selected',
    noModels: 'No model list: the PC gaming is asleep or unreachable.',
    benchMode: 'Run', benchStarting: 'Starting…', benchCard: 'Benchmark running',
    benchStarted: 'benchmark started — watch the benchmark card',
    engineUpdate: 'Engine update', cadgerUpdate: 'cadger update',
    autoEngine: 'Automatic engine updates', autoCadger: 'Automatic cadger updates',
    autoUpdateNote: 'Applied on the next update timer pass.',
    settingsSaved: 'Setting saved.', updatesUnavailable: 'Settings unavailable: the PC gaming is not answering.',
    never: 'never', checked: 'checked', settingsWord: 'Setting',
    errBackend: 'The cadger backend did not answer.', errToken: 'API token missing or invalid.',
    errUnreachable: 'The PC gaming is unreachable (off, or no route to it).',
    notInstalledShort: 'Not installed',
    notInstalled: 'The cadger plugin is not installed for this agent. Install it in this agent or open an agent that has it.',
    backupTitle: 'Backup and restore',
    backupIntro: 'One JSON file to restore your settings after reinstalling Hermes or the PC gaming.',
    includeToken: 'Include the API token', includeTokenHint: 'Off by default. The token would be written in clear text.',
    includePc: 'Include the PC gaming configuration', includePcHint: 'Model, context, engine settings. The PC gaming must be reachable.',
    download: 'Download backup', downloading: 'Preparing…', backupDone: 'Backup downloaded.',
    backupFailed: 'The backup could not be created.',
    restoreTitle: 'Restore from a file', restorePick: 'Choose a file…', reading: 'Reading…',
    badFile: 'This file is not a valid cadger backup: ',
    previewTitle: 'Preview before applying', hermesChanges: 'Hermes settings', pcChanges: 'PC gaming configuration',
    noHermesChange: 'No Hermes change.', noPcChange: 'No PC gaming change.',
    pcNotIncluded: 'This backup does not contain a PC gaming configuration.',
    pcUnreachable: 'PC gaming unreachable: its configuration cannot be restored right now.',
    apply: 'Apply', applying: 'Applying…', cancel: 'Cancel', applied: 'Restore complete.',
    appliedPartial: 'Partial restore: read the messages below.',
    tokenBoxTitle: 'This file contains an API token.',
    tokenBoxHint: 'It is never written into Hermes automatically. Copy it, then paste it into Settings → Plugins → cadger (API token).',
    copyToken: 'Copy token', tokenCopied: 'Token copied ✓',
    backupNote: 'Model files (GGUF) and logs are not included.',
    hermesLabels: { url: 'PC gaming URL', mac: 'Wake MAC address', wake_timeout: 'Wake timeout (s)', ui_mode: 'Interface mode', ui_language: 'Interface language', ui_sections: 'Expert sections', 'provider.url': 'Provider URL' },
    pcLabels: { engine: 'Engine', 'settings.idle_timeout': 'Auto power-off (s)', 'settings.engine_auto_update': 'Engine auto-updates', 'settings.cadger_auto_update': 'cadger auto-updates', 'model.ref': 'Model', 'model.family': 'Family', 'model.model': 'Model name', 'model.context': 'Context', 'model.kv': 'KV cache', 'model.vision': 'Image reading', engine_env: 'Engine variables', engine_flags: 'Model options' },
    on: 'yes', off: 'no', emptyDash: '—',
    stateLabels: { verified: 'verified', applied: 'applied', pending: 'pending', ready: 'ready to apply', rolled_back: 'rolled back', failed: 'failed', rollback_failed: 'rollback failed', rejected: 'rejected', available: 'available', up_to_date: 'up to date', disabled: 'disabled', deferred: 'deferred to next boot', serving: 'being verified' },
  },
}

function tOf(lang, key) {
  const table = STRINGS[lang] || STRINGS.en
  return (table && table[key]) || STRINGS.en[key] || key
}

function mapOf(lang, group, key) {
  const table = (STRINGS[lang] || STRINGS.en)[group] || {}
  return table[key] || STRINGS.en[group][key] || key
}

function pickLang(setting) {
  if (setting === 'fr' || setting === 'en') return setting
  try {
    const name = String((typeof navigator !== 'undefined' && navigator.language) || '').toLowerCase()
    return name.startsWith('fr') ? 'fr' : 'en'
  } catch (err) { return 'en' }
}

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

function fmtCtx(value) {
  const s = String(value || '')
  if (/^\d+$/.test(s)) {
    const n = Number(s)
    if (n >= 1024 && n % 1024 === 0) return (n / 1024) + 'k'
  }
  return s
}

function shortRef(ref) {
  const s = String(ref || '')
  const colon = s.lastIndexOf(':')
  const tail = colon >= 0 ? s.slice(colon + 1) : s
  return tail.length > 14 ? tail.slice(0, 12) + '…' : tail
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

function errorOf(res, lang) {
  if (!res) return tOf(lang, 'errBackend')
  const err = res.error
  if (err && typeof err === 'object') {
    const code = text(err.code)
    if (code === 'unauthorized') return tOf(lang, 'errToken')
    if (code === 'not_configured') return tOf(lang, 'notConfigured')
    if (code === 'unreachable') return tOf(lang, 'errUnreachable')
    return text(err.message || code)
  }
  if (typeof err === 'string' && err) return err
  if (typeof res.detail === 'string' && res.detail) return res.detail
  if (res.http_status === 0) return tOf(lang, 'errUnreachable')
  if (res.note) return text(res.note)
  return ''
}

function copyText(value) {
  const raw = String(value === undefined || value === null ? '' : value)
  const fallback = () => {
    try {
      const area = document.createElement('textarea')
      area.value = raw
      area.setAttribute('readonly', 'readonly')
      area.style.position = 'fixed'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.select()
      const ok = document.execCommand('copy')
      area.remove()
      return Boolean(ok)
    } catch (err) { return false }
  }
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(raw).then(() => true).catch(() => fallback())
    }
  } catch (err) { /* fall through */ }
  return Promise.resolve(fallback())
}

function downloadJson(filename, data) {
  const blob = new Blob([JSON.stringify(data, null, 2) + '\n'], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename || 'cadger-backup.json'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  setTimeout(() => { try { URL.revokeObjectURL(url) } catch (err) { /* already gone */ } }, 1000)
}

function updateView(obj, lang) {
  if (!obj || !obj.state) return { state: tOf(lang, 'never'), detail: '' }
  const stateText = mapOf(lang, 'stateLabels', obj.state) || text(obj.state)
  const version = text(obj.available_version || obj.attempt_version || obj.downloaded_version
    || obj.failed_version || obj.rejected_version).replace(/^v/, '')
  const installed = text(obj.installed_version || '').replace(/^v/, '')
  const ref = text(obj.available_ref || obj.attempt_ref || obj.failed_ref || obj.current_ref || '')
  const detail = join([
    version ? 'v' + version : '',
    installed ? '→ v' + installed : '',
    ref ? shortRef(ref) : '',
    obj.checked_at ? tOf(lang, 'checked') + ' ' + text(obj.checked_at) : '',
    obj.reason ? text(obj.reason) : '',
  ])
  return { state: stateText, detail }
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

// ── backup & restore view -------------------------------------------------------
function ValueRow({ k, v, old }) {
  return jsx('div', { className: 'cd-kv', children: [
    jsx('span', { className: 'cd-kv-k', children: k }),
    jsx('span', { className: 'cd-kv-v', 'data-old': old ? 'true' : 'false', children: v }),
  ] })
}

function BackupPanel({ lang, pcConfigured, onBack }) {
  const t = (key) => tOf(lang, key)
  const [includeToken, setIncludeToken] = useState(false)
  const [includePc, setIncludePc] = useState(Boolean(pcConfigured))
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [warnings, setWarnings] = useState([])
  const [pending, setPending] = useState(null)
  const [preview, setPreview] = useState(null)
  const [result, setResult] = useState(null)
  const [token, setToken] = useState('')
  const [copied, setCopied] = useState('')

  const doExport = useCallback(async () => {
    setBusy('export'); setError(null); setNote(null); setWarnings([])
    try {
      const query = '?include_token=' + (includeToken ? '1' : '0') + '&include_pc=' + (includePc ? '1' : '0')
      const res = await rest('/backup' + query, { timeoutMs: 30000 })
      if (!res || res.http_status === 0 || res.http_status >= 400 || res.error) {
        setError(errorOf(res, lang) || t('backupFailed')); return
      }
      try { downloadJson(res.filename, res.backup) } catch (err) {
        setError(String((err && err.message) || err)); return
      }
      setWarnings(Array.isArray(res.warnings) ? res.warnings : [])
      setNote(t('backupDone'))
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [includeToken, includePc, lang])

  const handleParsed = useCallback(async (raw) => {
    setResult(null); setPreview(null); setPending(null); setWarnings([])
    setError(null); setNote(null); setToken(''); setCopied('')
    let data
    try { data = JSON.parse(raw) } catch (err) { setError(t('badFile') + 'JSON'); return }
    if (!data || typeof data !== 'object' || Array.isArray(data)) { setError(t('badFile') + 'JSON'); return }
    setPending(data)
    const secret = (data.secrets && typeof data.secrets.token === 'string') ? data.secrets.token : ''
    setToken(secret)
    setBusy('preview')
    try {
      const res = await rest('/restore', { method: 'POST', body: { backup: data, dry_run: true }, timeoutMs: 45000 })
      if (!res || res.http_status === 0 || res.http_status >= 400 || res.ok === false) {
        setError(errorOf(res, lang) || t('backupFailed')); return
      }
      setPreview(res)
      setWarnings(Array.isArray(res.warnings) ? res.warnings : [])
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang])

  const chooseFile = useCallback(() => {
    try {
      const input = document.createElement('input')
      input.type = 'file'
      input.accept = '.json,application/json'
      input.onchange = () => {
        const file = input.files && input.files[0]
        if (!file) return
        setBusy('read')
        const reader = new FileReader()
        reader.onload = () => { setBusy(''); handleParsed(String(reader.result || '')) }
        reader.onerror = () => { setBusy(''); setError(t('badFile') + 'read error') }
        reader.readAsText(file)
      }
      input.click()
    } catch (err) { setError(String((err && err.message) || err)) }
  }, [handleParsed, lang])

  const apply = useCallback(async () => {
    if (!pending) return
    setBusy('apply'); setError(null); setNote(null)
    try {
      const res = await rest('/restore', { method: 'POST', body: { backup: pending, dry_run: false }, timeoutMs: 60000 })
      if (!res || res.http_status === 0 || res.http_status >= 400) {
        setError(errorOf(res, lang) || t('backupFailed')); return
      }
      if (res.ok === false && res.error && !res.pc && !res.hermes) {
        setError(errorOf(res, lang)); return
      }
      setResult(res)
      setPreview(null)
      setWarnings(Array.isArray(res.warnings) ? res.warnings : [])
      if (res.ok) setNote(t('applied'))
      else setError(errorOf(res, lang) || t('appliedPartial'))
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [pending, lang])

  const cancelPending = useCallback(() => {
    setPending(null); setPreview(null); setResult(null); setToken(''); setCopied('')
    setError(null); setWarnings([]); setNote(null)
  }, [])

  const copyToken = useCallback(async () => {
    if (!token) return
    const ok = await copyText(token)
    setCopied(ok ? 'ok' : 'fail')
  }, [token])

  const rows = []
  rows.push(jsx('div', { key: 'bar', className: 'cd-backbar', children: [
    jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', onClick: onBack, children: '← ' + t('back') }),
  ] }))
  rows.push(jsx('h2', { key: 'title', className: 'cd-h2', children: t('backupTitle') }))
  rows.push(jsx('p', { key: 'intro', className: 'cd-hint', children: t('backupIntro') }))
  if (error) rows.push(jsx('div', { key: 'err', className: 'cd-err', children: error }))
  if (note) rows.push(jsx('div', { key: 'note', className: 'cd-ok', children: note }))
  if (warnings.length) {
    rows.push(jsx('div', { key: 'warn', className: 'cd-alert', children: warnings.map((w, i) =>
      jsx('span', { key: 'w' + i, className: 'cd-alert-text', children: text(w) })) }))
  }

  if (token) {
    rows.push(jsx('div', { key: 'token', className: 'cd-box', children: [
      jsx('span', { key: 'tt', className: 'cd-subh', children: t('tokenBoxTitle') }),
      jsx('span', { key: 'th', className: 'cd-hint', children: t('tokenBoxHint') }),
      jsx('div', { key: 'tr', className: 'cd-acts', style: { marginTop: '2px' }, children: [
        jsx('button', { key: 'tc', type: 'button', className: 'cd-primary', style: { marginTop: '0' }, onClick: copyToken,
          children: copied === 'ok' ? t('tokenCopied') : (copied === 'fail' ? t('copyFailed') : t('copyToken')) }),
        jsx('span', { key: 'tm', className: 'cd-meta', children: '••••••••' + token.slice(-4) }),
      ] }),
    ] }))
  }

  if (!pending) {
    rows.push(jsx('div', { key: 'exp', className: 'cd-box', children: [
      jsx('span', { key: 'eh', className: 'cd-subh', children: t('download') }),
      jsx('label', { key: 'et', className: 'cd-check', children: [
        jsx('input', { key: 'i', type: 'checkbox', checked: includeToken, disabled: Boolean(busy),
          onChange: (ev) => setIncludeToken(Boolean(ev.target.checked)) }),
        jsx('span', { key: 's', children: [t('includeToken'), jsx('span', { key: 'h', className: 'cd-sub', children: t('includeTokenHint') })] }),
      ] }),
      jsx('label', { key: 'ep', className: 'cd-check', 'data-disabled': pcConfigured ? 'false' : 'true', children: [
        jsx('input', { key: 'i', type: 'checkbox', checked: includePc, disabled: Boolean(busy) || !pcConfigured,
          onChange: (ev) => setIncludePc(Boolean(ev.target.checked)) }),
        jsx('span', { key: 's', children: [t('includePc'), jsx('span', { key: 'h', className: 'cd-sub', children: pcConfigured ? t('includePcHint') : t('notConfigured') })] }),
      ] }),
      jsx('div', { key: 'ea', className: 'cd-acts', style: { marginTop: '2px' }, children: [
        jsx('button', { key: 'd', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
          disabled: Boolean(busy), onClick: doExport,
          children: busy === 'export' ? t('downloading') : t('download') }),
      ] }),
      jsx('span', { key: 'en', className: 'cd-meta', children: t('backupNote') }),
    ] }))
    rows.push(jsx('div', { key: 'imp', className: 'cd-box', children: [
      jsx('span', { key: 'ih', className: 'cd-subh', children: t('restoreTitle') }),
      jsx('div', { key: 'ia', className: 'cd-acts', style: { marginTop: '2px' }, children: [
        jsx('button', { key: 'p', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
          disabled: Boolean(busy), onClick: chooseFile,
          children: busy === 'read' || busy === 'preview' ? t('reading') : t('restorePick') }),
      ] }),
    ] }))
    return jsx('div', { className: 'cd', children: rows })
  }

  const source = preview || result
  if (source) {
    const hermes = source.hermes || {}
    const changed = Array.isArray(hermes.changed) ? hermes.changed : []
    const target = hermes.target || {}
    const provider = hermes.provider || {}
    const hermesRows = []
    const before = hermes.current || {}
    changed.forEach((key) => {
      let value = ''
      let oldValue = ''
      if (key === 'provider.url') { value = text(provider.url); oldValue = text((before.provider || {}).url) }
      else { value = text(target[key]); oldValue = text(before[key]) }
      hermesRows.push(jsx(ValueRow, { key: key, k: mapOf(lang, 'hermesLabels', key),
        v: (value || t('emptyDash')) + (oldValue && oldValue !== value ? '  (← ' + oldValue + ')' : '') }))
    })
    const pc = source.pc
    const pcRows = []
    if (pc && pc.http_status !== 0 && !pc.error) {
      const list = Array.isArray(pc.changed) ? pc.changed : []
      list.forEach((key) => {
        let value = ''
        const profile = (pending && pending.pc) || {}
        if (key.indexOf('settings.') === 0) {
          const v = (profile.settings || {})[key.slice(9)]
          value = typeof v === 'boolean' ? t(v ? 'on' : 'off') : text(v)
        } else if (key.indexOf('model.') === 0) {
          value = text((profile.model || {})[key.slice(6)])
        } else if (key === 'engine_env') {
          const env = profile.engine_env || {}
          value = Object.keys(env).map((name) => name + '=' + env[name]).join(', ')
        } else if (key === 'engine_flags') {
          value = (profile.engine_flags || []).join(' ')
        } else if (key === 'engine') {
          value = text(profile.engine)
        }
        pcRows.push(jsx(ValueRow, { key: key, k: mapOf(lang, 'pcLabels', key), v: value || t('emptyDash') }))
      })
      if (Array.isArray(pc.warnings)) {
        pc.warnings.forEach((w, i) => pcRows.push(jsx('div', { key: 'pw' + i, className: 'cd-hint', children: text(w) })))
      }
    }
    rows.push(jsx('div', { key: 'prev', className: 'cd-box', children: [
      jsx('span', { key: 'ph', className: 'cd-subh', children: source === preview ? t('previewTitle') : t('applied') }),
      jsx('span', { key: 'hh', className: 'cd-subh', children: t('hermesChanges') }),
      hermesRows.length ? jsx('div', { key: 'hl', children: hermesRows })
        : jsx('span', { key: 'hn', className: 'cd-hint', children: t('noHermesChange') }),
      jsx('span', { key: 'pch', className: 'cd-subh', children: t('pcChanges') }),
      !(pending && pending.pc) ? jsx('span', { key: 'np', className: 'cd-hint', children: t('pcNotIncluded') })
        : pc && pc.http_status === 0 ? jsx('span', { key: 'ur', className: 'cd-hint', children: t('pcUnreachable') })
        : pc && pc.error ? jsx('span', { key: 'pe', className: 'cd-err', children: errorOf(pc, lang) })
        : pcRows.length ? jsx('div', { key: 'pl', children: pcRows })
        : jsx('span', { key: 'pn', className: 'cd-hint', children: t('noPcChange') }),
    ] }))
    if (preview) {
      rows.push(jsx('div', { key: 'apply', className: 'cd-acts', children: [
        jsx('button', { key: 'a', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
          disabled: Boolean(busy), onClick: apply, children: busy === 'apply' ? t('applying') : t('apply') }),
        jsx('button', { key: 'c', type: 'button', className: 'cd-linkbtn', disabled: Boolean(busy),
          onClick: cancelPending, children: t('cancel') }),
      ] }))
    } else if (result) {
      rows.push(jsx('div', { key: 'again', className: 'cd-acts', children: [
        jsx('button', { key: 'c', type: 'button', className: 'cd-linkbtn', onClick: cancelPending, children: t('restorePick') }),
      ] }))
    }
  } else if (busy === 'preview') {
    rows.push(jsx('div', { key: 'loading', className: 'cd-ok', children: t('reading') }))
  }
  return jsx('div', { className: 'cd', children: rows })
}

// ── main pane -------------------------------------------------------------------
function CadgerBody() {
  // The agent this page is shown for: ctx.rest targets it, and so must our SSE URL.
  const activeProfile = useValue(host.state.profile)
  const [snap, setSnap] = useState(null)
  const [models, setModels] = useState(null)
  const [live, setLive] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [logs, setLogs] = useState(null)
  const [prefs, setPrefs] = useState(null)
  const [mode, setMode] = useState('simple')
  const [lang, setLang] = useState('en')
  const [sections, setSections] = useState([])
  const [menuOpen, setMenuOpen] = useState(false)
  const [panel, setPanel] = useState('main')
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [copied, setCopied] = useState('')
  const [pcSettings, setPcSettings] = useState(null)

  const t = (key) => tOf(lang, key)

  const loadState = useCallback(async () => {
    try {
      const res = await rest('/state', { timeoutMs: 8000 })
      if (res && res.http_status === 200 && res.phase) { setSnap(res); setError(null) }
      else if (res && res.http_status === 0) {
        setSnap(null)
        setError(errorOf(res, lang) || tOf(lang, 'errUnreachable'))
      }
    } catch (err) { /* backend not mounted yet: keep the last snapshot */ }
  }, [lang])

  const loadModels = useCallback(async () => {
    try {
      const res = await rest('/models', { timeoutMs: 10000 })
      if (res && res.http_status === 200) setModels(res)
    } catch (err) { /* optional */ }
  }, [])

  const loadStatus = useCallback(async () => {
    try {
      const res = await rest('/status', { timeoutMs: 8000 })
      if (!res || typeof res.configured !== 'boolean') {
        // 404 "Plugin not found": this agent does not carry the cadger plugin.
        setPrefs({ configured: false, mac_set: false, token_set: false, url: '', unavailable: true })
        return
      }
      setPrefs({ configured: Boolean(res.configured), mac_set: Boolean(res.mac_set),
        token_set: Boolean(res.token_set), url: res.url || '', unavailable: false })
      const ui = res.ui || {}
      setLang(pickLang(ui.language))
      setSections(Array.isArray(ui.sections) ? ui.sections : [])
      let local = ''
      try { local = localStorage.getItem(MODE_KEY) || '' } catch (err) { local = '' }
      const wanted = (local === 'simple' || local === 'expert') ? local
        : (ui.mode === 'expert' ? 'expert' : 'simple')
      setMode(wanted)
    } catch (err) {
      setPrefs({ configured: false, mac_set: false, token_set: false, url: '', unavailable: true })
    }
  }, [])

  const loadPcSettings = useCallback(async () => {
    try {
      const res = await rest('/settings', { timeoutMs: 8000 })
      if (res && res.http_status === 200) setPcSettings(res)
      else setPcSettings(null)
    } catch (err) { /* optional */ }
  }, [])

  const refresh = useCallback(async () => {
    await loadState(); await loadModels(); await loadStatus()
  }, [loadState, loadModels, loadStatus])

  // Reload when the focused agent changes (ctx.rest follows it).
  useEffect(() => { refresh() }, [activeProfile, refresh])

  // Initial snapshot + preferences + SSE stream, with polling fallback and exponential backoff.
  useEffect(() => {
    let closed = false
    let es = null
    let backoff = 2000
    let reconnect = null
    let poll = null
    const eventsUrl = EVENTS_URL + (activeProfile ? '?profile=' + encodeURIComponent(activeProfile) : '')

    const startPolling = () => {
      if (poll !== null) return
      poll = setInterval(() => { if (!closed) loadState() }, Math.max(backoff, 5000))
    }
    const stopPolling = () => { if (poll !== null) { clearInterval(poll); poll = null } }

    const connect = () => {
      if (closed) return
      if (typeof EventSource === 'undefined') { startPolling(); return }
      try {
        es = new EventSource(eventsUrl)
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
      const onErrorEvent = () => {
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
  }, [activeProfile, loadState])

  const sectionOn = useCallback((name) => sections.length === 0 || sections.indexOf(name) >= 0, [sections])
  const wantUpdates = mode === 'expert' && panel === 'main' && sectionOn('updates')
  useEffect(() => { if (wantUpdates) loadPcSettings() }, [wantUpdates, loadPcSettings])

  const act = useCallback(async (name, path, body, okNote) => {
    setBusy(name); setNote(null); setError(null)
    try {
      const res = await rest(path, { method: 'POST', body, timeoutMs: 60000 })
      const bad = !res || res.error || res.http_status >= 400 || res.http_status === 0
      if (bad) setError(errorOf(res, lang) || 'refused')
      else setNote((typeof okNote === 'string' && okNote) ? okNote : text(res && (res.note || res.message)) || null)
    } catch (err) {
      setError(String((err && err.message) || err))
    } finally {
      setBusy('')
      loadState()
      if (name.startsWith('select') || name === 'wake') loadModels()
    }
  }, [loadState, loadModels, lang])

  const toggleLogs = useCallback(async () => {
    if (logs) { setLogs(null); return }
    setBusy('logs')
    try {
      const res = await rest('/engine/logs?lines=60', { timeoutMs: 10000 })
      setLogs(res && res.http_status === 200 ? res : { log_tail: errorOf(res, lang) || 'no log' })
    } catch (err) { setLogs({ log_tail: String((err && err.message) || err) }) }
    finally { setBusy('') }
  }, [logs, lang])

  const toggleMode = useCallback(() => {
    setMenuOpen(false)
    setMode((prev) => {
      const next = prev === 'expert' ? 'simple' : 'expert'
      try { localStorage.setItem(MODE_KEY, next) } catch (err) { /* private mode */ }
      return next
    })
  }, [])

  const toggleSetting = useCallback(async (field, value) => {
    setBusy('setting-' + field); setNote(null); setError(null)
    try {
      const res = await rest('/settings', { method: 'POST', body: { [field]: value }, timeoutMs: 30000 })
      if (res && res.http_status === 200 && !res.error) {
        setPcSettings(res)
        setNote(tOf(lang, 'settingsSaved'))
      } else setError(errorOf(res, lang) || 'refused')
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang])

  const phase = snap ? text(snap.phase) : ''
  const retired = Boolean(snap && snap.retired)
  const human = Boolean(snap && snap.human)
  const model = (snap && snap.model) || {}
  const ref = model.ref || ((model.family && model.model) ? `${model.family}/${model.model}` : '')
  const available = (models && Array.isArray(models.available)) ? models.available : []
  const benchValues = (snap && snap.capabilities && snap.capabilities.bench_values) || []
  const bench = snap && snap.benchmark
  const upd = (snap && snap.engine_update) || {}
  const cadupd = (snap && snap.cadger_update) || {}
  const engineBad = upd.state === 'rolled_back' || upd.state === 'failed' || upd.state === 'rollback_failed'
  const cadgerBad = cadupd.state === 'rolled_back' || cadupd.state === 'failed' || cadupd.state === 'rollback_failed'
  const updBad = engineBad || cadgerBad
  const rolledBack = upd.state === 'rolled_back' || cadupd.state === 'rolled_back'
  const modelSelected = Boolean(snap && (snap.model_selected || ref))
  const waiting = phase === 'booting' || phase === 'starting' || phase === 'draining'
  const noModel = Boolean(snap) && !ref && !modelSelected

  const unavailable = Boolean(prefs && prefs.unavailable)
  let label
  if (!snap) label = unavailable ? t('notInstalledShort') : error ? t('unreachable') : t('checking')
  else if (updBad) label = rolledBack ? t('updateRolledBackShort') : t('updateAttention')
  else if (human) label = t('phaseHuman')
  else if (retired || phase === 'off') label = t('phaseRetired')
  else if (noModel) label = t('noModelTitle')
  else if (phase === 'serving' || phase === 'idle') label = t('phaseReady')
  else if (waiting) label = t('phaseStarting')
  else if (phase === 'benchmarking') label = t('phaseBench')
  else if (phase === 'powering_off') label = t('phasePoweringOff')
  else label = phase || t('unknown')

  const dot = !snap ? (unavailable ? 'warning' : error ? 'error' : 'idle')
    : (updBad || human || retired || phase === 'off' || noModel) ? 'warning'
    : (phase === 'serving' || (phase === 'idle' && modelSelected)) ? 'success' : 'idle'

  if (panel === 'backup') {
    return jsx('div', { className: 'cd', children: jsx(BackupPanel, {
      lang, pcConfigured: Boolean(prefs && prefs.configured),
      onBack: () => { setPanel('main'); loadState(); loadModels(); loadStatus() },
    }) })
  }

  const visionLabel = model.vision ? (model.vision === 'no' ? t('visionNo') : t('visionOn')) : ''
  const ctxLabel = model.context ? t('ctx') + ' ' + fmtCtx(model.context) : ''
  const simpleMeta = ref ? join([ctxLabel, visionLabel]) || t('readyNoAction') : ''
  const idleLabel = snap ? (snap.idle_timeout > 0
    ? t('idle') + ' ' + text(snap.idle_seconds) + 's / ' + text(snap.idle_timeout) + 's'
    : t('idleNever')) : ''
  const expertMeta = snap ? join([snap.engine, ctxLabel, text(model.kv), visionLabel, idleLabel]) : ''

  const children = []
  children.push(jsx('div', { key: 'head', className: 'cd-head', children: [
    jsx(StatusDot, { key: 'd', status: dot }),
    jsx('span', { key: 'n', className: 'cd-name', children: 'cadger' }),
    jsx('span', { key: 'p', className: 'cd-pill', children: label }),
    jsx('button', { key: 'r', type: 'button', className: 'cd-iconbtn', title: t('refresh'), 'aria-label': t('refresh'),
      disabled: Boolean(busy), onClick: refresh, children: '↻' }),
    jsx('button', { key: 'm', type: 'button', className: 'cd-iconbtn', title: t('menu'), 'aria-label': t('menu'),
      'aria-expanded': menuOpen ? 'true' : 'false', onClick: () => setMenuOpen(!menuOpen), children: '⋯' }),
  ] }))

  if (menuOpen) {
    children.push(jsx('div', { key: 'menu', className: 'cd-menu', role: 'menu', children: [
      jsx('button', { key: 'b', type: 'button', role: 'menuitem', className: 'cd-menuitem',
        onClick: () => { setMenuOpen(false); setPanel('backup') }, children: t('menuBackup') }),
      jsx('button', { key: 'x', type: 'button', role: 'menuitem', className: 'cd-menuitem',
        onClick: toggleMode, children: mode === 'expert' ? t('menuSimple') : t('menuExpert') }),
    ] }))
  }

  // When there is no snapshot the hero card already says the PC gaming is unreachable:
  // do not repeat the same sentence in a banner above it.
  if (error && snap) children.push(jsx('div', { key: 'e', className: 'cd-err', children: error }))
  if (note) children.push(jsx('div', { key: 'n', className: 'cd-ok', children: note }))

  if (updBad) {
    const lines = []
    if (engineBad) lines.push(upd.state === 'rolled_back' ? t('rollbackEngine') : t('failedEngine'))
    if (cadgerBad) lines.push(cadupd.state === 'rolled_back' ? t('rollbackCadger') : t('failedCadger'))
    const diag = JSON.stringify({
      version: text(snap && snap.version), phase, engine_update: upd, cadger_update: cadupd,
    }, null, 2)
    const alertChildren = lines.map((line, i) =>
      jsx('span', { key: 'l' + i, className: 'cd-alert-text', children: line }))
    alertChildren.push(jsx('div', { key: 'a', className: 'cd-acts', style: { marginTop: '0', gap: '10px' }, children: [
      jsx('button', { key: 'd', type: 'button', className: 'cd-linkbtn',
        onClick: () => setDetailsOpen(!detailsOpen), children: detailsOpen ? t('hideDetails') : t('details') }),
      jsx('button', { key: 'c', type: 'button', className: 'cd-linkbtn',
        onClick: async () => {
          const ok = await copyText(diag)
          setCopied(ok ? 'diag' : 'diagFail')
          setTimeout(() => setCopied(''), 2000)
        },
        children: copied === 'diag' ? t('copied') : copied === 'diagFail' ? t('copyFailed') : t('copyDiag') }),
    ] }))
    if (detailsOpen) alertChildren.push(jsx('pre', { key: 'pre', className: 'cd-pre', children: diag }))
    children.push(jsx('div', { key: 'upd', className: 'cd-alert', children: alertChildren }))
  }

  // Hero card: status in plain words + the one useful action.
  const heroChildren = []
  heroChildren.push(jsx('div', { key: 'm', className: 'cd-model', 'data-off': !ref ? 'true' : 'false', title: text(ref),
    children: snap ? (ref ? pretty(ref) : t('noModelTitle'))
      : (unavailable ? t('notInstalledShort') : t('unreachableTitle')) }))
  heroChildren.push(jsx('div', { key: 'meta', className: 'cd-meta', children: snap
    ? (mode === 'expert' ? expertMeta : simpleMeta)
    : (unavailable ? t('notInstalled')
      : (prefs && !prefs.configured ? t('notConfigured') : t('offlineHint'))) }))

  if (!snap) {
    if (unavailable) {
      // nothing to do here: the plugin is not installed for this agent
    } else if (prefs && prefs.configured && prefs.mac_set) {
      heroChildren.push(jsx('button', { key: 'wake', type: 'button', className: 'cd-primary', disabled: Boolean(busy),
        onClick: () => act('wake', '/wake', undefined, ''),
        children: busy === 'wake' ? t('waking') : t('wake') }))
    } else if (prefs && prefs.configured && !prefs.mac_set) {
      heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('noMac') }))
    } else if (!prefs) {
      heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('checking') }))
    }
  } else if (human) {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('humanTitle') + ' ' + t('humanHint') }))
  } else if (retired || phase === 'off') {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('retiredHint') }))
  } else if (phase === 'powering_off') {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('poweringOffHint') }))
  } else if (waiting) {
    heroChildren.push(jsx('button', { key: 'start', type: 'button', className: 'cd-primary', disabled: true,
      children: t('starting') }))
  } else if (noModel) {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('noModelHint') }))
  } else if (phase === 'serving' || phase === 'idle') {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('readyNoAction') }))
  } else if (phase === 'benchmarking') {
    heroChildren.push(jsx('p', { key: 'hint', className: 'cd-hint', children: t('benchCard') }))
  }
  children.push(jsx('div', { key: 'hero', className: 'cd-card', children: heroChildren }))

  if (mode === 'expert') {
    // Models
    if (sectionOn('models')) {
      const body = []
      if (available.length) {
        available.forEach((entry) => {
          const id = text(entry)
          const body2 = selectBody(entry)
          body.push(jsx('button', { key: id, type: 'button', className: 'cd-row', 'data-current': id === ref ? 'true' : 'false',
            disabled: Boolean(busy), title: id,
            onClick: () => body2 && act('select-' + id, '/model', body2, t('selected') + ' : ' + id),
            children: [
              jsx(StatusDot, { key: 'd', status: id === ref ? 'success' : 'idle' }),
              jsx('span', { key: 'n', className: 'cd-row-name', children: pretty(id) }),
              jsx('span', { key: 't', className: 'cd-row-tag', children: id === ref ? t('selected') : '' }),
            ] }))
        })
      } else {
        body.push(jsx('div', { key: 'empty', className: 'cd-hint', children: t('noModels') }))
      }
      children.push(jsx('details', { key: 'sec-models', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('models') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: body }),
      ] }))
    }

    // Engine (restart + logs)
    if (sectionOn('engine')) {
      const body = [
        jsx('div', { key: 'acts', className: 'cd-acts', style: { marginTop: '0' }, children: [
          jsx(Button, { key: 'r', size: 'micro', variant: 'ghost', disabled: Boolean(busy) || human || retired,
            onClick: () => act('restart', '/restart', {}, ''),
            children: busy === 'restart' ? t('restarting') : t('restart') }),
          jsx(Button, { key: 'l', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
            onClick: toggleLogs, children: logs ? t('hideLogs') : t('logs') }),
        ] }),
      ]
      if (logs) {
        body.push(jsx('pre', { key: 'logs', className: 'cd-pre', children:
          text((logs.last_start && logs.last_start.result) ? 'last start: ' + logs.last_start.result : '')
          + '\n' + text(logs.log_tail || logs.launch_tail || '') }))
      }
      children.push(jsx('details', { key: 'sec-engine', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('engineSec') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: body }),
      ] }))
    }

    // Benchmark
    if (sectionOn('benchmark') && (bench || benchValues.length)) {
      const body = []
      if (bench) {
        body.push(jsx('div', { key: 'bench', className: 'cd-meta', children: join([
          t('benchCard'), bench.id, bench.state, bench.mode && 'mode ' + bench.mode]) }))
        if (bench.message) body.push(jsx('div', { key: 'msg', className: 'cd-hint', children: text(bench.message) }))
      }
      if (benchValues.length) {
        body.push(jsx('div', { key: 'acts', className: 'cd-acts', style: { marginTop: '0' }, children: benchValues.map((value) =>
          jsx(Button, { key: value, size: 'micro', variant: 'ghost', disabled: Boolean(busy),
            title: value,
            onClick: () => act('bench-' + value, '/engine/bench', { mode: value }, value + ' : ' + t('benchStarted')),
            children: busy === 'bench-' + value ? t('benchStarting') : t('benchMode') + ' ' + value })) }))
      }
      children.push(jsx('details', { key: 'sec-bench', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('benchmark') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: body }),
      ] }))
    }

    // Updates
    if (sectionOn('updates')) {
      const body = []
      const ev = updateView(upd, lang)
      const cv = updateView(cadupd, lang)
      body.push(jsx(ValueRow, { key: 'eu', k: t('engineUpdate'), v: ev.state + (ev.detail ? ' · ' + ev.detail : '') }))
      body.push(jsx(ValueRow, { key: 'cu', k: t('cadgerUpdate'), v: cv.state + (cv.detail ? ' · ' + cv.detail : '') }))
      if (pcSettings && pcSettings.http_status === 200) {
        const switches = [['engine_auto_update', 'autoEngine'], ['cadger_auto_update', 'autoCadger']]
        switches.forEach((pair) => {
          const field = pair[0]
          body.push(jsx('label', { key: field, className: 'cd-switch', 'data-disabled': busy ? 'true' : 'false', children: [
            jsx('span', { key: 's', children: t(pair[1]) }),
            jsx('input', { key: 'i', type: 'checkbox', checked: Boolean(pcSettings[field]), disabled: Boolean(busy),
              onChange: (ev) => toggleSetting(field, Boolean(ev.target.checked)) }),
          ] }))
        })
        body.push(jsx('span', { key: 'note', className: 'cd-meta', children: t('autoUpdateNote') }))
      } else {
        body.push(jsx('span', { key: 'unavail', className: 'cd-hint', children: t('updatesUnavailable') }))
      }
      children.push(jsx('details', { key: 'sec-updates', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('updates') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: body }),
      ] }))
    }
  }

  const footParts = ['cadger', text(snap && snap.version)]
  if (mode === 'expert') {
    footParts.push(live ? 'live' : 'polling')
    if (phase) footParts.push(phase)
  }
  children.push(jsx('div', { key: 'foot', className: 'cd-foot', children: [
    jsx('span', { key: 'v', className: 'cd-ok', children: join(footParts) }),
    jsx('span', { key: 'sp', className: 'cd-spacer' }),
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
  description: 'PC gaming state, models, benchmark and Wake for cadger, with backup and restore.',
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
