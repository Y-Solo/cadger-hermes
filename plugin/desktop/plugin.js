// The cadger pane — a calm control panel for a PC gaming that serves an LLM only
// while nobody is using it.
//
// Simple by default: one status card, one useful action, plain-language status.
// Expert on demand (the ⋯ menu, or the ui_mode / ui_sections plugin settings):
// models, engine (restart + logs), benchmark and update sections.
//
// State is polled through the plugin's dashboard backend (GET /state ->
// GET /api/v1/state, ~3 s, every 15 s while the page is hidden; refreshed at
// once when it becomes visible again). The Hermes plugin HTTP proxy buffers
// streaming responses, so an EventSource relay would only time out.
//
// Backup & restore (⋯ menu): one portable JSON file carries the Hermes plugin
// settings and, when the PC gaming answers, its non-secret config profile. The
// API token is excluded unless explicitly ticked. A restore writes it into
// Hermes (CADGER_TOKEN, through Hermes' public env writer) only when the user
// ticks "Also restore the API key"; otherwise the pane offers a copy button and
// the user pastes it in the plugin's token field.
//
// A DISK plugin: plain ESM loaded uncompiled, UI built with jsx() calls, CSS
// injected once, colours from theme variables only.
import { jsx } from 'react/jsx-runtime'
import { Component, useCallback, useEffect, useState } from 'react'
import { Button, StatusDot, host, useValue, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'

let rest = async () => ({ http_status: 0, error: { code: 'not_ready', message: 'cadger plugin is not registered' } })

const MODE_KEY = 'cadger.ui.mode'
const POLL_MS = 3000
const HIDDEN_POLL_MS = 15000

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
.cd-item{display:flex;flex-direction:column;gap:4px;padding:9px 0;border-top:1px solid var(--ui-stroke-secondary);min-width:0}
.cd-item:first-child{border-top:0;padding-top:2px}
.cd-item-head{display:flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap}
.cd-item-name{font-size:12px;font-weight:600;color:var(--ui-text-primary);letter-spacing:-.01em;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
.cd-badge{font-size:9.5px;letter-spacing:.03em;border:1px solid var(--ui-stroke-secondary);border-radius:999px;padding:1px 7px;color:var(--ui-text-secondary);white-space:nowrap;line-height:1.5}
.cd-badge-accent{color:var(--ui-accent);border-color:var(--ui-accent)}
.cd-item-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:2px}
.cd-progress{height:4px;border-radius:999px;background:var(--chrome-action-hover);overflow:hidden;margin-top:3px}
.cd-progress>span{display:block;height:100%;background:var(--ui-accent);border-radius:999px}
.cd-confirm{border:1px solid var(--ui-stroke-secondary);border-radius:8px;padding:8px 10px;display:flex;flex-direction:column;gap:6px}
.cd-input,.cd-select{width:100%;box-sizing:border-box;border:1px solid var(--ui-stroke-secondary);border-radius:8px;background:none;color:var(--ui-text-primary);font:inherit;font-size:11.5px;padding:5px 8px;line-height:1.4}
.cd-select{max-width:220px}
.cd-input::placeholder{color:var(--ui-text-quaternary)}
.cd-row2{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:34px;padding:2px 0}
.cd-row2-label{font-size:11.5px;color:var(--ui-text-secondary);line-height:1.4;min-width:0}
.cd-row2-ctl{flex-shrink:0;max-width:58%;display:flex;justify-content:flex-end}
.cd-divider{border-top:1px solid var(--ui-stroke-secondary);margin:8px 0 4px}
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
    notConfigured: 'Renseignez l’URL et le jeton dans les réglages du plugin Cadger.',
    noMac: 'Ajoutez l’adresse MAC dans les réglages pour pouvoir réveiller le PC gaming.',
    noModelHint: 'Choisissez un modèle dans Hermes ou activez le mode expert.',
    ctx: 'contexte', visionOn: 'lecture d’images', visionNo: 'texte seul', idle: 'inactivité',
    idleNever: 'extinction auto désactivée',
    wake: 'Réveiller le PC gaming', waking: 'Réveil en cours…', starting: 'Démarrage…',
    wakeSent: 'Paquet de réveil envoyé — le PC gaming démarre et charge son modèle (quelques minutes).',
    wakeAlreadyOn: 'Le PC gaming est déjà allumé.',
    humanTitle: 'Le GPU est utilisé par une personne.',
    humanHint: 'Cadger reprendra au prochain démarrage du PC gaming.',
    retiredHint: 'Cadger revient au prochain réveil (après extinction complète).',
    poweringOffHint: 'Le PC gaming s’éteint.',
    readyNoAction: 'Prêt à répondre.',
    rollbackEngine: 'Mise à jour du moteur annulée — l’ancienne version a été restaurée automatiquement.',
    rollbackCadger: 'Mise à jour de Cadger annulée — l’ancienne version a été restaurée automatiquement.',
    failedEngine: 'La dernière mise à jour du moteur a échoué — l’ancienne version reste en place.',
    failedCadger: 'La dernière mise à jour de Cadger a échoué — l’ancienne installation reste en place.',
    details: 'Détails', hideDetails: 'Masquer les détails', copyDiag: 'Copier le diagnostic', copied: 'Copié ✓',
    copyFailed: 'Copie impossible', refresh: 'Actualiser', menu: 'Plus d’options',
    menuBackup: 'Sauvegarde et restauration', menuExpert: 'Mode expert', menuSimple: 'Mode simple',
    back: 'Retour', models: 'Modèles', engineSec: 'Moteur', benchmark: 'Benchmark', updates: 'Mises à jour',
    restart: 'Redémarrer le moteur', restarting: 'Redémarrage…', logs: 'Journal', hideLogs: 'Masquer le journal',
    engineLog: 'Journal du moteur', selected: 'sélectionné',
    noModels: 'Aucun modèle : le PC gaming est éteint ou injoignable.',
    benchMode: 'Lancer', benchStarting: 'Lancement…', benchCard: 'Test en cours',
    benchStarted: 'test lancé — suivez la carte benchmark',
    engineUpdate: 'Mise à jour du moteur', cadgerUpdate: 'Mise à jour de Cadger',
    autoEngine: 'Mises à jour automatiques du moteur', autoCadger: 'Mises à jour automatiques de Cadger',
    autoUpdateNote: 'S’appliquent à la prochaine passe du minuteur de mise à jour.',
    settingsSaved: 'Réglage enregistré.', updatesUnavailable: 'Réglages indisponibles : le PC gaming ne répond pas.',
    never: 'jamais', checked: 'vérifié', settingsWord: 'Réglage',
    errBackend: 'Le module Cadger n’a pas répondu.', errToken: 'Jeton d’API manquant ou invalide.',
    errUnreachable: 'Le PC gaming est injoignable (éteint ou hors réseau).',
    notInstalledShort: 'Non installé',
    notInstalled: 'Le plugin Cadger n’est pas installé pour cet agent. Installez-le dans cet agent ou ouvrez un agent qui l’a.',
    backupTitle: 'Sauvegarde et restauration',
    backupIntro: 'Un seul fichier JSON pour retrouver vos réglages après une réinstallation de Hermes ou du PC gaming.',
    includeToken: 'Inclure le jeton d’API', includeTokenHint: 'Décoché par défaut. Le jeton serait écrit en clair dans le fichier.',
    includePc: 'Inclure la configuration du PC gaming', includePcHint: 'Modèle, contexte, réglages du moteur. Le PC gaming doit être joignable.',
    download: 'Télécharger la sauvegarde', downloading: 'Préparation…', backupDone: 'Sauvegarde téléchargée.',
    backupFailed: 'La sauvegarde n’a pas pu être créée.',
    restoreTitle: 'Restaurer depuis un fichier', restorePick: 'Choisir un fichier…', reading: 'Lecture…',
    badFile: 'Ce fichier n’est pas une sauvegarde Cadger valide : ',
    previewTitle: 'Aperçu avant application', hermesChanges: 'Réglages Hermes', pcChanges: 'Configuration du PC gaming',
    noHermesChange: 'Aucun changement côté Hermes.', noPcChange: 'Aucun changement côté PC gaming.',
    pcNotIncluded: 'Cette sauvegarde ne contient pas de configuration du PC gaming.',
    pcUnreachable: 'PC gaming injoignable : sa configuration ne peut pas être restaurée maintenant.',
    apply: 'Appliquer', applying: 'Application…', cancel: 'Annuler', applied: 'Restauration effectuée.',
    appliedPartial: 'Restauration partielle : lisez les messages ci-dessous.',
    tokenBoxTitle: 'Ce fichier contient un jeton d’API.',
    tokenBoxHint: 'Il peut être restauré automatiquement dans Hermes (CADGER_TOKEN), ou copié pour être collé dans Réglages → Plugins → Cadger (jeton d’API).',
    restoreToken: 'Restaurer aussi la clé API dans Hermes', restoreTokenHint: 'L’écrit dans l’environnement du profil (CADGER_TOKEN) ; le plugin et le fournisseur l’utilisent.',
    tokenLabel: 'Clé API', tokenWillRestore: 'Sera restaurée dans Hermes (CADGER_TOKEN).', tokenRestored: 'Restaurée dans Hermes (CADGER_TOKEN).', tokenCopyHint: 'À copier et coller dans Hermes.',
    copyToken: 'Copier le jeton', tokenCopied: 'Jeton copié ✓',
    backupNote: 'Les fichiers de modèles (GGUF) et les journaux ne sont pas inclus.',
    journalTitle: 'Journal des réveils', journalLoad: 'Afficher le journal', journalHide: 'Masquer le journal',
    journalEmpty: 'Aucun événement pour le moment.', journalHint: 'Réveils, bascules de modèle et tâches abandonnées (50 derniers événements).',
    modelsTitle: 'Modèles',
    modelsIntro: 'Téléchargez les modèles qui vous intéressent, puis activez celui que le PC gaming doit servir. Un seul modèle est actif à la fois.',
    modelsInstalled: 'Installés', modelsToAdd: 'Ajouter un modèle',
    useModel: 'Utiliser', usingModel: 'Activation…',
    modelActiveBadge: 'Actif', modelProfileBadge: 'Modèle de ce profil', modelDownloadingBadge: 'Téléchargement…',
    modelPartialBadge: 'Incomplet', modelMissingBadge: 'Non installé',
    modelsEmpty: 'Aucun modèle installé pour le moment.',
    modelsAllInstalled: 'Tous les modèles proposés sont installés.',
    downloadAction: 'Télécharger', downloadingModel: 'Téléchargement…',
    downloadsNote: 'Le téléchargement continue si vous quittez cette page ; le PC gaming reste allumé jusqu’à la fin.',
    downloadVisionOnly: 'Ajouter la lecture d’images', includeVision: 'Inclure la lecture d’images',
    visionMissingHint: 'lecture d’images non installée', visionInstalled: 'lecture d’images',
    deleteModel: 'Supprimer', deleteConfirmTitle: 'Supprimer définitivement ce modèle ?',
    deleteConfirmBody: 'Cela libère {size} sur le disque du PC gaming. Le lecteur d’images sera supprimé aussi s’il n’est utilisé par aucun autre modèle. Vous pourrez le retélécharger plus tard.',
    deleteActiveHint: 'Modèle actif : activez d’abord un autre modèle pour pouvoir le supprimer.',
    confirmDelete: 'Supprimer', deletingModel: 'Suppression…', modelUsed: 'Modèle activé — le moteur redémarre.',
    modelDeleted: 'Modèle supprimé.', downloadDone: 'Téléchargé et vérifié.', downloadDoneSelected: 'Téléchargé, vérifié et activé.', downloadFailed: 'Téléchargement impossible.',
    readerInstallBtn: 'Installer la lecture d’images ({size})', readerInstalling: 'Installation du lecteur d’images…',
    readerAdded: 'Lecteur d’images installé — le moteur redémarre.', readerFailed: 'Installation du lecteur d’images impossible.',
    customTitle: 'Ajouter par URL (avancé)', customName: 'Nom du fichier (.gguf)', customUrl: 'URL du fichier',
    customSha: 'SHA-256 (optionnel, recommandé)', customIsVision: 'C’est un lecteur d’images (mmproj-…gguf)',
    customStart: 'Télécharger ce fichier', customHint: 'Pour un modèle absent de la liste ci-dessus. Le fichier doit finir par .gguf.',
    settingsTitle: 'Réglages', settingsIntro: 'L’essentiel, sans jargon. Les changements de modèle redémarrent le moteur quelques secondes.',
    generalSec: 'Général', updatesSec: 'Mises à jour',
    powerOffLabel: 'Extinction automatique', powerOffNever: 'Jamais', powerOffCustom: 'Personnalisé…',
    powerOffMinutes: 'Après {n} minutes', powerOffHour: 'Après 1 heure', secondsLabel: 'Secondes',
    idleHint: 'Quand personne n’utilise le PC gaming depuis ce délai, il s’éteint tout seul.',
    savedNote: 'Enregistré.', savedRestart: 'Enregistré — le moteur redémarre.',
    updatesCheckBtn: 'Mettre à jour maintenant', updatesChecking: 'Mise à jour…',
    updatesCheckStarted: 'Vérification lancée — si une mise à jour existe, elle s’installe tout de suite (le moteur redémarre ~30 s).',
    updatesRule: 'Le bouton vérifie et installe immédiatement : le moteur redémarre quelques dizaines de secondes si une mise à jour est trouvée. Ne l’utilisez pas pendant une réponse en cours.',
    contextLabel: 'Taille du contexte', contextDefault: 'Par défaut du moteur', contextCustom: 'Personnalisé…',
    contextHint: '64k minimum pour Hermes. Changer le contexte relance la préparation du modèle (quelques secondes à quelques minutes).',
    ctxTooSmall: 'Contexte trop petit pour Hermes (64k minimum).', openSettings: 'Ouvrir Réglages',
    tokensLabel: 'tokens',
    visionLabel: 'Lecture d’images', visionNoOpt: 'Non', visionYesOpt: 'Oui', visionGpuOpt: 'Oui (GPU)', visionCpuOpt: 'Oui (processeur)',
    visionHintMissing: 'Le lecteur d’images n’est pas encore installé pour ce modèle.',
    visionHintNone: 'Ce modèle ne propose pas la lecture d’images.',
    kvLabel: 'Cache KV', kvAuto: 'Automatique (recommandé)', kvQ8: 'q8_0 (moins de VRAM)', kvCustom: 'Personnalisé…',
    kvHint: 'Automatique laisse le moteur choisir. q8_0 divise environ par deux la mémoire du cache.',
    mtpLabel: 'Couche de brouillon (MTP)', autoOpt: 'Automatique', onOpt: 'Activé', offOpt: 'Désactivé',
    drafterLabel: 'Méthode de brouillon (DRAFTER)', vramLabel: 'VRAM réservée à l’écran (MiB)',
    vramPlaceholder: 'Défaut du moteur (700)', vramHint: 'À augmenter si l’écran de connexion devient noir. Vide = valeur du moteur.',
    polyHint: 'Ces réglages sont propres à {engine}. Chaque changement redémarre le moteur et s’applique au démarrage suivant.',
    hermesLabels: { url: 'URL du PC gaming', mac: 'Adresse MAC de réveil', wake_timeout: 'Délai de réveil (s)', ui_mode: 'Mode d’interface', ui_language: 'Langue de l’interface', ui_sections: 'Sections expertes', model: 'Modèle du PC gaming', 'provider.url': 'URL du fournisseur' },
    pcLabels: { engine: 'Moteur', 'settings.idle_timeout': 'Extinction automatique (s)', 'settings.engine_auto_update': 'Mises à jour auto du moteur', 'settings.cadger_auto_update': 'Mises à jour auto de Cadger', 'model.ref': 'Modèle', 'model.family': 'Famille', 'model.model': 'Nom du modèle', 'model.context': 'Contexte', 'model.kv': 'Cache KV', 'model.vision': 'Lecture d’images', engine_env: 'Variables du moteur', engine_flags: 'Options du modèle' },
    on: 'oui', off: 'non', emptyDash: '—',
    stateLabels: { verified: 'vérifiée', applied: 'appliquée', pending: 'installation en cours…', ready: 'prête à appliquer', rolled_back: 'annulée', failed: 'échouée', rollback_failed: 'restauration échouée', rejected: 'refusée', available: 'disponible', up_to_date: 'à jour', disabled: 'désactivée', deferred: 'reportée au prochain démarrage', serving: 'en cours de vérification' },
  },
  en: {
    checking: 'Checking…', unreachable: 'Unreachable', unknown: 'Unknown',
    phaseReady: 'Ready', phaseStarting: 'Starting…', phaseHuman: 'In use by a person',
    phaseRetired: 'Asleep until next wake', phaseBench: 'Benchmark running',
    phasePoweringOff: 'Powering off…', updateRolledBackShort: 'Update rolled back',
    updateAttention: 'Update needs attention', noModelTitle: 'No model selected',
    unreachableTitle: 'PC gaming unreachable',
    offlineHint: 'Check that it is plugged in, then wake it.',
    notConfigured: 'Set the PC gaming URL and token in the Cadger plugin settings.',
    noMac: 'Add the wake MAC address in the settings to wake the PC gaming.',
    noModelHint: 'Pick a model in Hermes, or switch to expert mode.',
    ctx: 'context', visionOn: 'reads images', visionNo: 'text only', idle: 'idle',
    idleNever: 'auto power-off disabled',
    wake: 'Wake the PC gaming', waking: 'Waking…', starting: 'Starting…',
    wakeSent: 'Wake packet sent — the PC gaming is booting and loading its model (a few minutes).',
    wakeAlreadyOn: 'The PC gaming is already on.',
    humanTitle: 'Someone is using the GPU.',
    humanHint: 'Cadger will resume at the next PC gaming boot.',
    retiredHint: 'Cadger returns on the next wake (after a full power-off).',
    poweringOffHint: 'The PC gaming is powering off.',
    readyNoAction: 'Ready to answer.',
    rollbackEngine: 'Engine update rolled back — the previous version was restored automatically.',
    rollbackCadger: 'Cadger update rolled back — the previous version was restored automatically.',
    failedEngine: 'The last engine update failed — the previous version is still in place.',
    failedCadger: 'The last Cadger update failed — the previous installation is still in place.',
    details: 'Details', hideDetails: 'Hide details', copyDiag: 'Copy diagnostic', copied: 'Copied ✓',
    copyFailed: 'Copy failed', refresh: 'Refresh', menu: 'More options',
    menuBackup: 'Backup and restore', menuExpert: 'Expert mode', menuSimple: 'Simple mode',
    back: 'Back', models: 'Models', engineSec: 'Engine', benchmark: 'Benchmark', updates: 'Updates',
    restart: 'Restart engine', restarting: 'Restarting…', logs: 'Logs', hideLogs: 'Hide logs',
    engineLog: 'Engine log', selected: 'selected',
    noModels: 'No model list: the PC gaming is asleep or unreachable.',
    benchMode: 'Run', benchStarting: 'Starting…', benchCard: 'Benchmark running',
    benchStarted: 'benchmark started — watch the benchmark card',
    engineUpdate: 'Engine update', cadgerUpdate: 'Cadger update',
    autoEngine: 'Automatic engine updates', autoCadger: 'Automatic Cadger updates',
    autoUpdateNote: 'Applied on the next update timer pass.',
    settingsSaved: 'Setting saved.', updatesUnavailable: 'Settings unavailable: the PC gaming is not answering.',
    never: 'never', checked: 'checked', settingsWord: 'Setting',
    errBackend: 'The Cadger backend did not answer.', errToken: 'API token missing or invalid.',
    errUnreachable: 'The PC gaming is unreachable (off, or no route to it).',
    notInstalledShort: 'Not installed',
    notInstalled: 'The Cadger plugin is not installed for this agent. Install it in this agent or open an agent that has it.',
    backupTitle: 'Backup and restore',
    backupIntro: 'One JSON file to restore your settings after reinstalling Hermes or the PC gaming.',
    includeToken: 'Include the API token', includeTokenHint: 'Off by default. The token would be written in clear text.',
    includePc: 'Include the PC gaming configuration', includePcHint: 'Model, context, engine settings. The PC gaming must be reachable.',
    download: 'Download backup', downloading: 'Preparing…', backupDone: 'Backup downloaded.',
    backupFailed: 'The backup could not be created.',
    restoreTitle: 'Restore from a file', restorePick: 'Choose a file…', reading: 'Reading…',
    badFile: 'This file is not a valid Cadger backup: ',
    previewTitle: 'Preview before applying', hermesChanges: 'Hermes settings', pcChanges: 'PC gaming configuration',
    noHermesChange: 'No Hermes change.', noPcChange: 'No PC gaming change.',
    pcNotIncluded: 'This backup does not contain a PC gaming configuration.',
    pcUnreachable: 'PC gaming unreachable: its configuration cannot be restored right now.',
    apply: 'Apply', applying: 'Applying…', cancel: 'Cancel', applied: 'Restore complete.',
    appliedPartial: 'Partial restore: read the messages below.',
    tokenBoxTitle: 'This file contains an API token.',
    tokenBoxHint: 'It can be restored into Hermes automatically (CADGER_TOKEN), or copied to paste into Settings → Plugins → cadger (API token).',
    restoreToken: 'Also restore the API key in Hermes', restoreTokenHint: 'Writes it to the profile environment (CADGER_TOKEN); the plugin and the provider use it.',
    tokenLabel: 'API key', tokenWillRestore: 'Will be restored in Hermes (CADGER_TOKEN).', tokenRestored: 'Restored in Hermes (CADGER_TOKEN).', tokenCopyHint: 'Copy and paste into Hermes.',
    copyToken: 'Copy token', tokenCopied: 'Token copied ✓',
    backupNote: 'Model files (GGUF) and logs are not included.',
    journalTitle: 'Wake journal', journalLoad: 'Show journal', journalHide: 'Hide journal',
    journalEmpty: 'No event yet.', journalHint: 'Wakes, model switches and abandoned tasks (last 50 events).',
    modelsTitle: 'Models',
    modelsIntro: 'Download the models you want, then activate the one the PC gaming should serve. One model is active at a time.',
    modelsInstalled: 'Installed', modelsToAdd: 'Add a model',
    useModel: 'Use', usingModel: 'Switching…',
    modelActiveBadge: 'Active', modelProfileBadge: 'This profile’s model', modelDownloadingBadge: 'Downloading…',
    modelPartialBadge: 'Partial', modelMissingBadge: 'Not installed',
    modelsEmpty: 'No model installed yet.',
    modelsAllInstalled: 'All offered models are installed.',
    downloadAction: 'Download', downloadingModel: 'Downloading…',
    downloadsNote: 'The download keeps going if you leave this page; the PC gaming stays on until it finishes.',
    downloadVisionOnly: 'Add image reading', includeVision: 'Include image reading',
    visionMissingHint: 'image reading not installed', visionInstalled: 'image reading',
    deleteModel: 'Delete', deleteConfirmTitle: 'Permanently delete this model?',
    deleteConfirmBody: 'This frees {size} on the PC gaming disk. Its picture reader is deleted too when no other model uses it. You can download it again later.',
    deleteActiveHint: 'Active model: switch to another model first to delete it.',
    confirmDelete: 'Delete', deletingModel: 'Deleting…', modelUsed: 'Model activated — the engine restarts.',
    modelDeleted: 'Model deleted.', downloadDone: 'Downloaded and verified.', downloadDoneSelected: 'Downloaded, verified and selected.', downloadFailed: 'Download failed.',
    readerInstallBtn: 'Install the picture reader ({size})', readerInstalling: 'Installing the picture reader…',
    readerAdded: 'Picture reader installed — the engine restarts.', readerFailed: 'Could not install the picture reader.',
    customTitle: 'Add from a URL (advanced)', customName: 'File name (.gguf)', customUrl: 'File URL',
    customSha: 'SHA-256 (optional, recommended)', customIsVision: 'This is a picture reader (mmproj-….gguf)',
    customStart: 'Download this file', customHint: 'For a model not listed above. The file name must end with .gguf.',
    settingsTitle: 'Settings', settingsIntro: 'The essentials, no jargon. Model changes restart the engine for a few seconds.',
    generalSec: 'General', updatesSec: 'Updates',
    powerOffLabel: 'Auto power-off', powerOffNever: 'Never', powerOffCustom: 'Custom…',
    powerOffMinutes: 'After {n} minutes', powerOffHour: 'After 1 hour', secondsLabel: 'Seconds',
    idleHint: 'When nobody has used the PC gaming for this long, it powers itself off.',
    savedNote: 'Saved.', savedRestart: 'Saved — the engine restarts.',
    updatesCheckBtn: 'Update now', updatesChecking: 'Updating…',
    updatesCheckStarted: 'Check started — if an update exists it installs right away (the engine restarts, ~30 s).',
    updatesRule: 'The button checks and installs immediately: the engine restarts for a few tens of seconds when an update is found. Do not use it while a reply is being generated.',
    contextLabel: 'Context window', contextDefault: 'Engine default', contextCustom: 'Custom…',
    contextHint: '64k minimum for Hermes. Changing the context re-runs the model setup (seconds to minutes).',
    ctxTooSmall: 'Context window too small for Hermes (64k minimum).', openSettings: 'Open settings',
    tokensLabel: 'tokens',
    visionLabel: 'Image reading', visionNoOpt: 'No', visionYesOpt: 'Yes', visionGpuOpt: 'Yes (GPU)', visionCpuOpt: 'Yes (CPU)',
    visionHintMissing: 'The picture reader is not installed yet for this model.',
    visionHintNone: 'This model does not offer image reading.',
    kvLabel: 'KV cache', kvAuto: 'Automatic (recommended)', kvQ8: 'q8_0 (less VRAM)', kvCustom: 'Custom…',
    kvHint: 'Automatic lets the engine choose. q8_0 roughly halves the cache memory.',
    mtpLabel: 'Draft layer (MTP)', autoOpt: 'Automatic', onOpt: 'On', offOpt: 'Off',
    drafterLabel: 'Draft method (DRAFTER)', vramLabel: 'VRAM kept for the display (MiB)',
    vramPlaceholder: 'Engine default (700)', vramHint: 'Raise it if the login screen turns black. Empty = engine default.',
    polyHint: 'These settings belong to {engine}. Each change restarts the engine and applies on the next start.',
    hermesLabels: { url: 'PC gaming URL', mac: 'Wake MAC address', wake_timeout: 'Wake timeout (s)', ui_mode: 'Interface mode', ui_language: 'Interface language', ui_sections: 'Expert sections', model: 'PC gaming model', 'provider.url': 'Provider URL' },
    pcLabels: { engine: 'Engine', 'settings.idle_timeout': 'Auto power-off (s)', 'settings.engine_auto_update': 'Engine auto-updates', 'settings.cadger_auto_update': 'cadger auto-updates', 'model.ref': 'Model', 'model.family': 'Family', 'model.model': 'Model name', 'model.context': 'Context', 'model.kv': 'KV cache', 'model.vision': 'Image reading', engine_env: 'Engine variables', engine_flags: 'Model options' },
    on: 'yes', off: 'no', emptyDash: '—',
    stateLabels: { verified: 'verified', applied: 'applied', pending: 'installing…', ready: 'ready to apply', rolled_back: 'rolled back', failed: 'failed', rollback_failed: 'rollback failed', rejected: 'rejected', available: 'available', up_to_date: 'up to date', disabled: 'disabled', deferred: 'deferred to next boot', serving: 'being verified' },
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

function fmtBytes(value, lang) {
  const n = Number(value) || 0
  const units = lang === 'fr' ? ['o', 'Ko', 'Mo', 'Go', 'To'] : ['B', 'KB', 'MB', 'GB', 'TB']
  let size = n
  let unit = 0
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++ }
  const rounded = size >= 100 || unit === 0 ? String(Math.round(size)) : size.toFixed(1)
  const text = lang === 'fr' ? rounded.replace('.', ',') : rounded
  return text + ' ' + units[unit]
}

// A cadger model reference -> {family, model}.
function parseRef(ref) {
  const value = String(ref || '').trim()
  if (!value) return null
  if (value.startsWith('file:')) return { family: 'file', model: value.slice(5) }
  const slash = value.indexOf('/')
  if (slash > 0) return { family: value.slice(0, slash), model: value.slice(slash + 1) }
  return { family: 'file', model: value }
}

function percentOf(done, total) {
  const d = Number(done) || 0
  const t = Number(total) || 0
  if (t <= 0) return 0
  return Math.max(0, Math.min(100, Math.round(100 * d / t)))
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
  const installed = text(obj && obj.installed_version || '').replace(/^v/, '')
  if (!obj || !obj.state) {
    if (!installed) return { state: tOf(lang, 'never'), detail: '' }
    return { state: mapOf(lang, 'stateLabels', 'up_to_date'), detail: 'v' + installed }
  }
  const stateText = mapOf(lang, 'stateLabels', obj.state) || text(obj.state)
  const version = text(obj.available_version || obj.attempt_version || obj.downloaded_version
    || obj.failed_version || obj.rejected_version).replace(/^v/, '')
  // Once verified, show the image that is actually running (current_ref), not the
  // digest that was attempted before a re-resolve.
  const ref = text((obj.state === 'verified' && (obj.current_ref || obj.attempt_ref))
    || obj.available_ref || obj.attempt_ref || obj.failed_ref || obj.current_ref || '')
  const detail = join([
    version ? 'v' + version : '',
    installed && installed !== version ? '→ v' + installed : '',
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
  const [restoreToken, setRestoreToken] = useState(false)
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

  const previewWith = useCallback(async (data, withToken) => {
    setRestoreToken(Boolean(withToken)); setError(null); setNote(null)
    setBusy('preview')
    try {
      const res = await rest('/restore', { method: 'POST', body: { backup: data, dry_run: true, restore_token: Boolean(withToken) }, timeoutMs: 45000 })
      if (!res || res.http_status === 0 || res.http_status >= 400 || res.ok === false) {
        setError(errorOf(res, lang) || t('backupFailed')); return
      }
      setPreview(res)
      setWarnings(Array.isArray(res.warnings) ? res.warnings : [])
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang])

  const handleParsed = useCallback(async (raw) => {
    setResult(null); setPreview(null); setPending(null); setWarnings([])
    setError(null); setNote(null); setToken(''); setCopied(''); setRestoreToken(false)
    let data
    try { data = JSON.parse(raw) } catch (err) { setError(t('badFile') + 'JSON'); return }
    if (!data || typeof data !== 'object' || Array.isArray(data)) { setError(t('badFile') + 'JSON'); return }
    setPending(data)
    const secret = (data.secrets && typeof data.secrets.token === 'string') ? data.secrets.token : ''
    setToken(secret)
    await previewWith(data, Boolean(secret))
  }, [previewWith])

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
      const res = await rest('/restore', { method: 'POST', body: { backup: pending, dry_run: false, restore_token: Boolean(restoreToken && token) }, timeoutMs: 60000 })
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
  }, [pending, restoreToken, token, lang])

  const cancelPending = useCallback(() => {
    setPending(null); setPreview(null); setResult(null); setToken(''); setCopied(''); setRestoreToken(false)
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
      jsx('label', { key: 'tck', className: 'cd-check', children: [
        jsx('input', { key: 'i', type: 'checkbox', checked: restoreToken, disabled: Boolean(busy) || !preview,
          onChange: (ev) => { const v = Boolean(ev.target.checked); setRestoreToken(v); if (pending) previewWith(pending, v) } }),
        jsx('span', { key: 's', children: [t('restoreToken'), jsx('span', { key: 'h', className: 'cd-sub', children: t('restoreTokenHint') })] }),
      ] }),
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
      !(source.secrets && source.secrets.token_present) ? null
        : jsx(ValueRow, { key: 'tk', k: t('tokenLabel'),
          v: source === preview ? (source.secrets.restore ? t('tokenWillRestore') : t('tokenCopyHint'))
            : (source.secrets.restored ? t('tokenRestored') : t('tokenCopyHint')) }),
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

// ── models library view ---------------------------------------------------------
function ModelsPanel({ lang, tuning, onBack, onChanged }) {
  const t = (key) => tOf(lang, key)
  const [lib, setLib] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [confirmRef, setConfirmRef] = useState('')
  const [op, setOp] = useState(null)
  const [visionChoice, setVisionChoice] = useState({})
  const [cName, setCName] = useState('')
  const [cUrl, setCUrl] = useState('')
  const [cSha, setCSha] = useState('')
  const [cVision, setCVision] = useState(false)
  const opId = op && op.id ? op.id : ''

  const loadLibrary = useCallback(async (quiet) => {
    try {
      const res = await rest('/library', { timeoutMs: 20000 })
      if (res && res.http_status === 200 && Array.isArray(res.models)) {
        setLib(res)
        if (!quiet) setError(null)
      } else if (!quiet) {
        setError(errorOf(res, lang) || t('downloadFailed'))
      }
      // A download may have been started before this panel was opened (or reopened):
      // adopt the running operation so its progress bar comes back and polling resumes.
      const ops = await rest('/operations', { timeoutMs: 15000 })
      if (ops && ops.http_status === 200 && Array.isArray(ops.operations)) {
        const running = ops.operations.find((o) => o && o.state === 'running'
          && (o.kind === 'model_download' || o.kind === 'fetch'))
        if (running) {
          const ref = running.kind === 'fetch' ? 'file:' + (running.name || '') : (running.name || '')
          setOp((prev) => (prev && prev.id ? prev : { id: running.id, ref,
            label: running.label || running.name || ref,
            bytes_done: running.bytes_done || 0, bytes_total: running.bytes_total || null,
            message: running.message || '' }))
        }
      }
    } catch (err) { if (!quiet) setError(String((err && err.message) || err)) }
  }, [lang])

  useEffect(() => { loadLibrary() }, [loadLibrary])

  // Follow the running download operation until it ends.
  useEffect(() => {
    if (!opId) return
    let closed = false
    let timer = null
    const poll = async () => {
      try {
        const res = await rest('/operations/' + encodeURIComponent(opId), { timeoutMs: 15000 })
        if (closed) return
        if (res && res.http_status === 200 && res.id) {
          if (res.state === 'done') {
            // A reader added to the active model is turned on right away, so the
            // person does not have to find and flip the image-reading switch.
            const autoVision = Boolean(op && op.forActive)
            setOp(null)
            setNote(tOf(lang, autoVision ? 'readerAdded'
              : (res.result && res.result.selected ? 'downloadDoneSelected' : 'downloadDone')))
            if (autoVision) {
              try {
                const tuned = await rest('/model', { method: 'POST', body: { vision: 'yes' }, timeoutMs: 60000 })
                if (!tuned || tuned.error || tuned.http_status >= 400 || tuned.http_status === 0) {
                  setError(errorOf(tuned, lang) || 'refused')
                }
              } catch (err) { setError(String((err && err.message) || err)) }
            }
            await loadLibrary(true)
            if (onChanged) onChanged()
            return
          }
          if (res.state === 'failed') {
            setOp(null)
            setError(tOf(lang, 'downloadFailed') + (res.message ? ' ' + text(res.message) : ''))
            await loadLibrary(true)
            return
          }
          setOp((prev) => (prev && prev.id === opId ? { ...prev, ...res } : prev))
        } else if (res && res.http_status === 404) {
          // The operation is gone (controller restarted): stop spinning and refresh.
          setOp(null)
          setError(tOf(lang, 'downloadFailed'))
          await loadLibrary(true)
          return
        }
      } catch (err) { /* transient: retry */ }
      if (!closed) timer = setTimeout(poll, 1200)
    }
    timer = setTimeout(poll, 1000)
    return () => { closed = true; if (timer) clearTimeout(timer) }
  }, [opId, lang, loadLibrary, onChanged])

  const useModel = useCallback(async (entry) => {
    const target = parseRef(entry.ref)
    if (!target) return
    setBusy('use-' + entry.ref); setError(null); setNote(null)
    try {
      const hasReader = Boolean(entry.vision && entry.vision.present)
      const previous = tuning && tuning.vision && tuning.vision !== 'no' ? tuning.vision : 'yes'
      const vision = hasReader ? previous : 'no'
      const res = await rest('/model', { method: 'POST', timeoutMs: 60000,
        body: { family: target.family, model: target.model, vision, prefer_ref: entry.ref } })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setNote(t('modelUsed'))
        await loadLibrary(true)
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [tuning, lang, loadLibrary, onChanged])

  const startDownload = useCallback(async (entry, withVision) => {
    setBusy('dl-' + entry.ref); setError(null); setNote(null)
    try {
      const res = await rest('/library/download', { method: 'POST', timeoutMs: 30000,
        body: { ref: entry.ref, vision: Boolean(withVision) } })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0 || !res.operation_id) {
        setError(errorOf(res, lang) || t('downloadFailed'))
      } else {
        const operation = res.operation || {}
        setOp({ id: res.operation_id, ref: entry.ref, label: entry.name,
          bytes_done: operation.bytes_done || 0, bytes_total: operation.bytes_total || null,
          message: operation.message || '', forActive: Boolean(entry.active) && Boolean(withVision) })
        await loadLibrary(true)
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, loadLibrary])

  const removeModel = useCallback(async (ref) => {
    setBusy('del-' + ref); setError(null); setNote(null)
    try {
      const res = await rest('/library/delete', { method: 'POST', timeoutMs: 30000,
        body: { ref, delete_vision: true } })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setConfirmRef('')
        setNote(t('modelDeleted'))
        await loadLibrary(true)
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, loadLibrary, onChanged])

  const startCustom = useCallback(async () => {
    const name = cName.trim()
    const url = cUrl.trim()
    if (!name || !url) { setError(t('customHint')); return }
    setBusy('custom'); setError(null); setNote(null)
    try {
      const body = { name, url }
      if (cSha.trim()) body.sha256 = cSha.trim().toLowerCase()
      const res = await rest('/models/fetch', { method: 'POST', body, timeoutMs: 30000 })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0 || !res.operation_id) {
        setError(errorOf(res, lang) || t('downloadFailed'))
      } else {
        const operation = res.operation || {}
        setOp({ id: res.operation_id, ref: 'file:' + name, label: name,
          bytes_done: operation.bytes_done || 0, bytes_total: operation.bytes_total || null,
          message: operation.message || '' })
        setCName(''); setCUrl(''); setCSha(''); setCVision(false)
        await loadLibrary(true)
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [cName, cUrl, cSha, lang, loadLibrary])

  const rows = []
  rows.push(jsx('div', { key: 'bar', className: 'cd-backbar', children: [
    jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', onClick: onBack, children: '← ' + t('back') }),
  ] }))
  rows.push(jsx('h2', { key: 'title', className: 'cd-h2', children: t('modelsTitle') }))
  rows.push(jsx('p', { key: 'intro', className: 'cd-hint', children: t('modelsIntro') }))
  if (error) rows.push(jsx('div', { key: 'err', className: 'cd-err', children: error }))
  if (note) rows.push(jsx('div', { key: 'note', className: 'cd-ok', children: note }))
  if (op) rows.push(jsx('p', { key: 'dlnote', className: 'cd-hint', children: t('downloadsNote') }))

  if (!lib) {
    if (!error) rows.push(jsx('div', { key: 'loading', className: 'cd-ok', children: t('checking') }))
    return jsx('div', { className: 'cd', children: rows })
  }

  const models = Array.isArray(lib.models) ? lib.models : []
  const installed = models.filter((m) => m.installed)
  const offered = models.filter((m) => m.offered && !m.installed)
  const preferredRef = String(lib.preferred_model || '').trim()
  const progressOf = (ref) => (op && op.ref === ref ? op : null)

  // Installed models
  rows.push(jsx('div', { key: 'insthead', className: 'cd-subh', children: t('modelsInstalled') }))
  if (!installed.length) rows.push(jsx('div', { key: 'empty', className: 'cd-hint', children: t('modelsEmpty') }))
  installed.forEach((entry) => {
    const active = Boolean(entry.active)
    const chosen = preferredRef ? entry.ref === preferredRef : active
    const running = progressOf(entry.ref)
    const confirming = confirmRef === entry.ref
    const children = [
      jsx('div', { key: 'head', className: 'cd-item-head', children: [
        jsx(StatusDot, { key: 'd', status: chosen ? 'success' : 'idle' }),
        jsx('span', { key: 'n', className: 'cd-item-name', title: entry.ref,
          children: entry.offered ? text(entry.name) : pretty(entry.ref) }),
        chosen ? jsx('span', { key: 'a', className: 'cd-badge cd-badge-accent', children: t('modelProfileBadge') })
          : (active ? jsx('span', { key: 'a', className: 'cd-badge cd-badge-accent', children: t('modelActiveBadge') }) : null),
        jsx('span', { key: 's', className: 'cd-badge', children: fmtBytes(entry.size, lang) }),
      ] }),
      jsx('div', { key: 'meta', className: 'cd-meta', children: join([
        entry.vision ? (entry.vision.present ? t('visionInstalled')
          : t('visionMissingHint') + (entry.vision.bytes ? ' (' + fmtBytes(entry.vision.bytes, lang) + ')' : '')) : '',
        entry.offered ? text(entry.why) : '',
      ]) }),
    ]
    if (running || entry.state === 'downloading') {
      const pct = running ? percentOf(running.bytes_done, running.bytes_total) : 0
      children.push(jsx('div', { key: 'prog', className: 'cd-progress', children:
        jsx('span', { style: { width: Math.max(2, pct) + '%' } }) }))
      children.push(jsx('div', { key: 'pmeta', className: 'cd-meta', children:
        running ? join([running.bytes_total ? pct + ' %' : '', t('downloadingModel')]) : t('downloadingModel') }))
    } else if (confirming) {
      children.push(jsx('div', { key: 'confirm', className: 'cd-confirm', children: [
        jsx('span', { key: 'ct', className: 'cd-subh', children: t('deleteConfirmTitle') }),
        jsx('span', { key: 'cb', className: 'cd-hint',
          children: t('deleteConfirmBody').replace('{size}', fmtBytes(entry.size, lang)) }),
        jsx('div', { key: 'ca', className: 'cd-item-actions', children: [
          jsx('button', { key: 'y', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
            disabled: Boolean(busy), onClick: () => removeModel(entry.ref),
            children: busy === 'del-' + entry.ref ? t('deletingModel') : t('confirmDelete') }),
          jsx('button', { key: 'n', type: 'button', className: 'cd-linkbtn',
            onClick: () => setConfirmRef(''), children: t('cancel') }),
        ] }),
      ] }))
    } else {
      const actions = []
      if (!chosen) {
        actions.push(jsx('button', { key: 'u', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
          disabled: Boolean(busy) || Boolean(op), onClick: () => useModel(entry),
          children: busy === 'use-' + entry.ref ? t('usingModel') : t('useModel') }))
      }
      if (entry.offered && entry.vision && !entry.vision.present) {
        actions.push(jsx('button', { key: 'v', type: 'button', className: active ? 'cd-primary' : 'cd-linkbtn',
          style: active ? { marginTop: '0' } : undefined,
          disabled: Boolean(busy) || Boolean(op), onClick: () => startDownload(entry, true),
          children: busy === 'dl-' + entry.ref ? t('downloadingModel') : t('downloadVisionOnly') }))
      }
      if (entry.can_delete) {
        actions.push(jsx('button', { key: 'x', type: 'button', className: 'cd-linkbtn',
          disabled: Boolean(busy) || Boolean(op), onClick: () => { setConfirmRef(entry.ref); setNote(null) },
          children: t('deleteModel') }))
      }
      if (actions.length) children.push(jsx('div', { key: 'acts', className: 'cd-item-actions', children: actions }))
      if (active && entry.can_delete === false) {
        children.push(jsx('div', { key: 'ah', className: 'cd-meta', children: t('deleteActiveHint') }))
      }
    }
    rows.push(jsx('div', { key: 'model-' + entry.ref, className: 'cd-item', children }))
  })

  // Offers not installed yet
  rows.push(jsx('div', { key: 'addhead', className: 'cd-subh', style: { marginTop: '10px' }, children: t('modelsToAdd') }))
  if (offered.length) {
    offered.forEach((entry) => {
      const running = progressOf(entry.ref)
      const include = Boolean(entry.vision) && visionChoice[entry.ref] !== false
      const children = [
        jsx('div', { key: 'head', className: 'cd-item-head', children: [
          jsx('span', { key: 'n', className: 'cd-item-name', title: entry.ref, children: text(entry.name) }),
          jsx('span', { key: 's', className: 'cd-badge', children: fmtBytes(entry.size, lang) }),
          entry.state === 'partial' ? jsx('span', { key: 'p', className: 'cd-badge', children: t('modelPartialBadge') }) : null,
        ] }),
        jsx('div', { key: 'why', className: 'cd-meta', children: text(entry.why) }),
      ]
      if (running || entry.state === 'downloading') {
        const pct = running ? percentOf(running.bytes_done, running.bytes_total) : 0
        children.push(jsx('div', { key: 'prog', className: 'cd-progress', children:
          jsx('span', { style: { width: Math.max(2, pct) + '%' } }) }))
        children.push(jsx('div', { key: 'pmeta', className: 'cd-meta', children:
          running ? join([running.bytes_total ? pct + ' %' : '', t('downloadingModel')]) : t('downloadingModel') }))
      } else {
        const actions = []
        if (entry.vision) {
          actions.push(jsx('label', { key: 'v', className: 'cd-check', children: [
            jsx('input', { key: 'i', type: 'checkbox', checked: include, disabled: Boolean(busy) || Boolean(op),
              onChange: (ev) => setVisionChoice({ ...visionChoice, [entry.ref]: Boolean(ev.target.checked) }) }),
            jsx('span', { key: 's', children: [t('includeVision'),
              jsx('span', { key: 'h', className: 'cd-sub',
                children: fmtBytes(entry.vision.bytes, lang) + ' · ' + text(entry.vision.name) })] }),
          ] }))
        }
        actions.push(jsx('button', { key: 'd', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
          disabled: Boolean(busy) || Boolean(op), onClick: () => startDownload(entry, include),
          children: busy === 'dl-' + entry.ref ? t('downloadingModel') : t('downloadAction') }))
        children.push(jsx('div', { key: 'acts', className: 'cd-item-actions', children: actions }))
      }
      rows.push(jsx('div', { key: 'offer-' + entry.ref, className: 'cd-item', children }))
    })
  } else {
    rows.push(jsx('div', { key: 'all', className: 'cd-hint', children: t('modelsAllInstalled') }))
  }

  // Custom URL (advanced)
  const customChildren = [
    jsx('span', { key: 'h', className: 'cd-hint', children: t('customHint') }),
    jsx('label', { key: 'n', className: 'cd-field', children: [
      jsx('span', { key: 'l', className: 'cd-kv-k', children: t('customName') }),
      jsx('input', { key: 'i', className: 'cd-input', value: cName, disabled: Boolean(busy) || Boolean(op),
        placeholder: 'model.gguf', onChange: (ev) => setCName(ev.target.value) }),
    ] }),
    jsx('label', { key: 'u', className: 'cd-field', children: [
      jsx('span', { key: 'l', className: 'cd-kv-k', children: t('customUrl') }),
      jsx('input', { key: 'i', className: 'cd-input', value: cUrl, disabled: Boolean(busy) || Boolean(op),
        placeholder: 'https://…', onChange: (ev) => setCUrl(ev.target.value) }),
    ] }),
    jsx('label', { key: 's', className: 'cd-field', children: [
      jsx('span', { key: 'l', className: 'cd-kv-k', children: t('customSha') }),
      jsx('input', { key: 'i', className: 'cd-input', value: cSha, disabled: Boolean(busy) || Boolean(op),
        placeholder: '64 caractères hexadécimaux', onChange: (ev) => setCSha(ev.target.value) }),
    ] }),
    jsx('label', { key: 'v', className: 'cd-check', children: [
      jsx('input', { key: 'i', type: 'checkbox', checked: cVision, disabled: Boolean(busy) || Boolean(op),
        onChange: (ev) => setCVision(Boolean(ev.target.checked)) }),
      jsx('span', { key: 's', children: t('customIsVision') }),
    ] }),
    jsx('div', { key: 'a', className: 'cd-item-actions', children: [
      jsx('button', { key: 'b', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
        disabled: Boolean(busy) || Boolean(op), onClick: startCustom,
        children: busy === 'custom' ? t('downloadingModel') : t('customStart') }),
    ] }),
  ]
  rows.push(jsx('details', { key: 'custom', className: 'cd-sect', children: [
    jsx('summary', { key: 's', children: t('customTitle') }),
    jsx('div', { key: 'b', className: 'cd-sect-body', children: customChildren }),
  ] }))

  return jsx('div', { className: 'cd', children: rows })
}

// ── settings view ---------------------------------------------------------------
function SettingsPanel({ lang, snap, onBack, onChanged }) {
  const t = (key) => tOf(lang, key)
  const [settings, setSettings] = useState(null)
  const [engine, setEngine] = useState(null)
  const [lib, setLib] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [showIdleCustom, setShowIdleCustom] = useState(false)
  const [idleCustom, setIdleCustom] = useState('')
  const [showCtxCustom, setShowCtxCustom] = useState(false)
  const [ctxCustom, setCtxCustom] = useState('')
  const [showKvCustom, setShowKvCustom] = useState(false)
  const [kvCustom, setKvCustom] = useState('')
  const [vram, setVram] = useState('')
  const [readerOp, setReaderOp] = useState(null)

  const load = useCallback(async (quiet) => {
    try {
      const s = await rest('/settings', { timeoutMs: 20000 })
      if (s && s.http_status === 200 && typeof s.idle_timeout === 'number') {
        setSettings(s)
        if (!quiet) setError(null)
      } else if (!quiet) setError(errorOf(s, lang) || 'refused')
      const e = await rest('/engine', { timeoutMs: 20000 })
      if (e && (e.http_status === 200 || e.engine) && !e.error) {
        setEngine(e)
        setVram((e.env && e.env.VRAM_RESERVE) || '')
        setCtxCustom(String((e.tuning && e.tuning.context) || ''))
        setKvCustom(String((e.tuning && e.tuning.kv) || ''))
        setShowCtxCustom(false); setShowKvCustom(false)
      }
      const l = await rest('/library', { timeoutMs: 20000 })
      if (l && l.http_status === 200 && Array.isArray(l.models)) setLib(l)
    } catch (err) { if (!quiet) setError(String((err && err.message) || err)) }
  }, [lang])

  useEffect(() => { load() }, [load])

  // Adding the picture reader of the active model from here: download it, then turn
  // image reading on and let the engine restart.
  const readerId = readerOp && readerOp.id ? readerOp.id : ''
  useEffect(() => {
    if (!readerId) return
    let closed = false
    let timer = null
    const poll = async () => {
      try {
        const res = await rest('/operations/' + encodeURIComponent(readerId), { timeoutMs: 15000 })
        if (closed) return
        if (res && res.http_status === 200 && res.id) {
          if (res.state === 'done') {
            setReaderOp(null)
            setNote(tOf(lang, 'readerAdded'))
            try {
              const tuned = await rest('/model', { method: 'POST', body: { vision: 'yes' }, timeoutMs: 60000 })
              if (!tuned || tuned.error || tuned.http_status >= 400 || tuned.http_status === 0) {
                setError(errorOf(tuned, lang) || 'refused')
              }
            } catch (err) { setError(String((err && err.message) || err)) }
            await load(true)
            if (onChanged) onChanged()
            return
          }
          if (res.state === 'failed') {
            setReaderOp(null)
            setError(tOf(lang, 'readerFailed') + (res.message ? ' ' + text(res.message) : ''))
            await load(true)
            return
          }
          setReaderOp((prev) => (prev && prev.id === readerId ? { ...prev, ...res } : prev))
        } else if (res && res.http_status === 404) {
          setReaderOp(null)
          setError(tOf(lang, 'readerFailed'))
          await load(true)
          return
        }
      } catch (err) { /* transient: retry */ }
      if (!closed) timer = setTimeout(poll, 1200)
    }
    timer = setTimeout(poll, 1000)
    return () => { closed = true; if (timer) clearTimeout(timer) }
  }, [readerId, lang, load, onChanged])

  const installReader = useCallback(async (entry) => {
    if (!entry || !entry.ref || readerOp) return
    setError(null); setNote(null)
    setReaderOp({ id: '', ref: entry.ref, bytes_done: 0,
      bytes_total: entry.vision && entry.vision.bytes ? entry.vision.bytes : null })
    try {
      const res = await rest('/library/download', { method: 'POST', timeoutMs: 30000,
        body: { ref: entry.ref, vision: true } })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0 || !res.operation_id) {
        setReaderOp(null)
        setError(errorOf(res, lang) || t('readerFailed'))
      } else {
        const operation = res.operation || {}
        setReaderOp({ id: res.operation_id, ref: entry.ref,
          bytes_done: operation.bytes_done || 0,
          bytes_total: operation.bytes_total || (entry.vision && entry.vision.bytes) || null,
          message: operation.message || '' })
      }
    } catch (err) { setReaderOp(null); setError(String((err && err.message) || err)) }
  }, [lang, readerOp])

  const saveSetting = useCallback(async (body, message) => {
    setBusy('setting-' + Object.keys(body).join('-')); setError(null); setNote(null)
    try {
      const res = await rest('/settings', { method: 'POST', body, timeoutMs: 30000 })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setSettings((prev) => ({ ...(prev || {}), ...('idle_timeout' in res ? { idle_timeout: res.idle_timeout } : {}),
          ...('engine_auto_update' in res ? { engine_auto_update: res.engine_auto_update } : {}),
          ...('cadger_auto_update' in res ? { cadger_auto_update: res.cadger_auto_update } : {}) }))
        setShowIdleCustom(false)
        setNote(message)
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, onChanged])

  const applyTuning = useCallback(async (body) => {
    setBusy('tuning'); setError(null); setNote(null)
    try {
      const res = await rest('/model', { method: 'POST', body, timeoutMs: 60000 })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setEngine((prev) => prev ? {
          ...prev,
          tuning: {
            context: 'context' in (res || {}) && res.context !== undefined ? res.context : prev.tuning.context,
            kv: 'kv' in (res || {}) && res.kv !== undefined ? res.kv : prev.tuning.kv,
            vision: 'vision' in (res || {}) && res.vision !== undefined ? res.vision : prev.tuning.vision,
          },
        } : prev)
        setShowCtxCustom(false); setShowKvCustom(false)
        setNote(t('savedRestart'))
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, onChanged])

  const applyEnv = useCallback(async (set, unset) => {
    setBusy('env'); setError(null); setNote(null)
    try {
      const body = {}
      if (set && Object.keys(set).length) body.set = set
      if (unset && unset.length) body.unset = unset
      const res = await rest('/engine/env', { method: 'POST', body, timeoutMs: 30000 })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setEngine((prev) => prev ? { ...prev, env: res.env || {} } : prev)
        setVram((res.env && res.env.VRAM_RESERVE) || '')
        setNote(t('savedRestart'))
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, onChanged])

  const checkUpdates = useCallback(async () => {
    setBusy('updates'); setError(null); setNote(null)
    try {
      const res = await rest('/updates/check', { method: 'POST', body: { target: 'all' }, timeoutMs: 30000 })
      if (!res || res.error || res.http_status >= 400 || res.http_status === 0) {
        setError(errorOf(res, lang) || 'refused')
      } else {
        setNote(t('updatesCheckStarted'))
        if (onChanged) onChanged()
      }
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, onChanged])

  const rows = []
  rows.push(jsx('div', { key: 'bar', className: 'cd-backbar', children: [
    jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', onClick: onBack, children: '← ' + t('back') }),
  ] }))
  rows.push(jsx('h2', { key: 'title', className: 'cd-h2', children: t('settingsTitle') }))
  rows.push(jsx('p', { key: 'intro', className: 'cd-hint', children: t('settingsIntro') }))
  if (error) rows.push(jsx('div', { key: 'err', className: 'cd-err', children: error }))
  if (note) rows.push(jsx('div', { key: 'note', className: 'cd-ok', children: note }))

  if (!settings || !engine) {
    if (!error) rows.push(jsx('div', { key: 'loading', className: 'cd-ok', children: t('checking') }))
    return jsx('div', { className: 'cd', children: rows })
  }

  const disabled = Boolean(busy)
  const idleValue = Number(settings.idle_timeout) || 0
  const idlePresets = [300, 600, 900, 1800, 3600, 0]
  const idlePreset = idlePresets.includes(idleValue)
  const powerOptions = [[300, 'powerOffMinutes', 5], [600, 'powerOffMinutes', 10], [900, 'powerOffMinutes', 15],
    [1800, 'powerOffMinutes', 30], [3600, 'powerOffHour', 0], [0, 'powerOffNever', 0]]

  // General + updates box
  const general = []
  general.push(jsx('span', { key: 'gh', className: 'cd-subh', children: t('generalSec') }))
  general.push(jsx('label', { key: 'idle', className: 'cd-row2', children: [
    jsx('span', { key: 'l', className: 'cd-row2-label', children: t('powerOffLabel') }),
    jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
      jsx('select', { className: 'cd-select', value: showIdleCustom ? 'custom' : (idlePreset ? String(idleValue) : 'custom'), disabled,
        onChange: (ev) => {
          const value = ev.target.value
          if (value === 'custom') { setShowIdleCustom(true); setIdleCustom(String(idleValue || 300)); return }
          setShowIdleCustom(false)
          saveSetting({ idle_timeout: Number(value) }, t('savedNote'))
        },
        children: powerOptions.map(([value, key, n]) =>
          jsx('option', { key: String(value), value: String(value),
            children: n ? t(key).replace('{n}', String(n)) : t(key) }))
          .concat(jsx('option', { key: 'custom', value: 'custom', children: t('powerOffCustom') })),
      }) }),
  ] }))
  if (showIdleCustom) {
    general.push(jsx('div', { key: 'idlecustom', className: 'cd-item-actions', children: [
      jsx('input', { key: 'i', className: 'cd-input', style: { maxWidth: '110px' }, type: 'number', min: 0,
        value: idleCustom, onChange: (ev) => setIdleCustom(ev.target.value), 'aria-label': t('secondsLabel') }),
      jsx('span', { key: 's', className: 'cd-meta', children: t('secondsLabel') }),
      jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', disabled,
        onClick: () => {
          const digits = String(idleCustom).trim()
          if (!/^\d+$/.test(digits)) { setError(t('secondsLabel')); return }
          saveSetting({ idle_timeout: Number(digits) }, t('savedNote'))
        },
        children: t('apply') }),
    ] }))
  }
  general.push(jsx('p', { key: 'idleh', className: 'cd-hint', children: t('idleHint') }))

  // Updates box
  const updates = []
  updates.push(jsx('span', { key: 'uh', className: 'cd-subh', children: t('updatesSec') }))
  const switches = [['engine_auto_update', 'autoEngine'], ['cadger_auto_update', 'autoCadger']]
  switches.forEach(([field, key]) => {
    updates.push(jsx('label', { key: field, className: 'cd-switch', 'data-disabled': disabled ? 'true' : 'false', children: [
      jsx('span', { key: 's', children: t(key) }),
      jsx('input', { key: 'i', type: 'checkbox', checked: Boolean(settings[field]), disabled,
        onChange: (ev) => saveSetting({ [field]: Boolean(ev.target.checked) }, t('savedNote')) }),
    ] }))
  })
  const eu = (snap && snap.engine_update) || {}
  const cu = (snap && snap.cadger_update) || {}
  const eview = updateView(eu, lang)
  const cview = updateView(cu, lang)
  updates.push(jsx(ValueRow, { key: 'eu', k: t('engineUpdate'), v: eview.state + (eview.detail ? ' · ' + eview.detail : '') }))
  updates.push(jsx(ValueRow, { key: 'cu', k: t('cadgerUpdate'), v: cview.state + (cview.detail ? ' · ' + cview.detail : '') }))
  updates.push(jsx('div', { key: 'ua', className: 'cd-item-actions', children: [
    jsx('button', { key: 'b', type: 'button', className: 'cd-primary', style: { marginTop: '0' }, disabled,
      onClick: checkUpdates, children: busy === 'updates' ? t('updatesChecking') : t('updatesCheckBtn') }),
  ] }))
  updates.push(jsx('p', { key: 'ur', className: 'cd-hint', children: t('updatesRule') }))

  // Engine box
  const eng = []
  const engineName = text(engine.engine || 'polystrata')
  const descTitle = engine.descriptor && engine.descriptor.TITLE ? text(engine.descriptor.TITLE) : engineName
  eng.push(jsx('span', { key: 'eh', className: 'cd-subh', children: descTitle }))
  eng.push(jsx('p', { key: 'ph', className: 'cd-hint', children: t('polyHint').replace('{engine}', descTitle) }))

  const forward = engine.tuning_forwarded || { context: true, kv: true, vision: true }
  const tuning = engine.tuning || {}
  const env = engine.env || {}

  // Context
  const rawCtx = text(tuning.context)
  const normCtx = /^\d+$/.test(rawCtx) ? String(Number(rawCtx)) : rawCtx
  const ctxPresets = ['', '32768', '65536', '131072', '262144']
  const ctxIsPreset = ctxPresets.includes(normCtx)
  if (forward.context !== false) {
    eng.push(jsx('label', { key: 'ctx', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('contextLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('select', { className: 'cd-select', value: showCtxCustom ? 'custom' : (ctxIsPreset ? normCtx : 'custom'), disabled,
          onChange: (ev) => {
            const value = ev.target.value
            if (value === 'custom') { setShowCtxCustom(true); setCtxCustom(rawCtx || '65536'); return }
            if (!value) return
            applyTuning({ context: value })
          },
          children: [
            !rawCtx ? jsx('option', { key: 'd', value: '', children: t('contextDefault') }) : null,
            jsx('option', { key: '32', value: '32768', children: '32k' }),
            jsx('option', { key: '64', value: '65536', children: '64k' }),
            jsx('option', { key: '128', value: '131072', children: '128k' }),
            jsx('option', { key: '256', value: '262144', children: '256k' }),
            jsx('option', { key: 'c', value: 'custom', children: t('contextCustom') }),
          ].filter(Boolean) }) }),
    ] }))
    if (!ctxIsPreset || showCtxCustom) {
      eng.push(jsx('div', { key: 'ctxc', className: 'cd-item-actions', children: [
        jsx('input', { key: 'i', className: 'cd-input', style: { maxWidth: '120px' }, value: ctxCustom,
          placeholder: '65536 ou 64k', disabled, onChange: (ev) => setCtxCustom(ev.target.value),
          'aria-label': t('contextLabel') }),
        jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', disabled,
          onClick: () => { if (ctxCustom.trim()) applyTuning({ context: ctxCustom.trim() }) },
          children: t('apply') }),
      ] }))
    }
    eng.push(jsx('p', { key: 'ctxh', className: 'cd-hint', children: t('contextHint') }))
  }

  // Vision
  const activeModel = lib && Array.isArray(lib.models)
    ? lib.models.find((m) => m.active || m.ref === lib.active) : null
  const visionPresent = !activeModel ? true : Boolean(activeModel.vision && activeModel.vision.present)
  const visionOffered = Boolean(activeModel && activeModel.offered && activeModel.vision)
  if (forward.vision !== false) {
    const visionValue = text(tuning.vision) || 'no'
    eng.push(jsx('label', { key: 'vis', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('visionLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('select', { className: 'cd-select', value: visionValue, disabled: disabled || !visionPresent || Boolean(readerOp),
          onChange: (ev) => applyTuning({ vision: ev.target.value }),
          children: [
            jsx('option', { key: 'no', value: 'no', children: t('visionNoOpt') }),
            jsx('option', { key: 'yes', value: 'yes', children: t('visionYesOpt') }),
            jsx('option', { key: 'gpu', value: 'gpu', children: t('visionGpuOpt') }),
            jsx('option', { key: 'cpu', value: 'cpu', children: t('visionCpuOpt') }),
          ] }) }),
    ] }))
    if (!visionPresent) {
      if (visionOffered) {
        const pct = readerOp ? percentOf(readerOp.bytes_done, readerOp.bytes_total) : 0
        const readerBytes = (readerOp && readerOp.bytes_total) || activeModel.vision.bytes
        eng.push(jsx('p', { key: 'vish', className: 'cd-hint',
          children: readerOp ? join([t('readerInstalling'), pct + ' %']) : t('visionHintMissing') }))
        eng.push(jsx('div', { key: 'visa', className: 'cd-item-actions', children: [
          jsx('button', { key: 'b', type: 'button', className: 'cd-primary', style: { marginTop: '0' },
            disabled: disabled || Boolean(readerOp), onClick: () => installReader(activeModel),
            children: readerOp ? t('readerInstalling') : t('readerInstallBtn').replace('{size}', fmtBytes(readerBytes, lang)) }),
        ] }))
        if (readerOp) eng.push(jsx('p', { key: 'visn', className: 'cd-hint', children: t('downloadsNote') }))
      } else {
        eng.push(jsx('p', { key: 'vish', className: 'cd-hint',
          children: activeModel ? t('visionHintNone') : t('visionHintMissing') }))
      }
    }
  }

  // KV cache
  const kvRaw = text(tuning.kv)
  const kvPresets = ['', 'q8_0', 'bf16']
  const kvIsPreset = kvPresets.includes(kvRaw)
  if (forward.kv !== false) {
    eng.push(jsx('label', { key: 'kv', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('kvLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('select', { className: 'cd-select', value: showKvCustom ? 'custom' : (kvIsPreset ? kvRaw : 'custom'), disabled,
          onChange: (ev) => {
            const value = ev.target.value
            if (value === 'custom') { setShowKvCustom(true); setKvCustom(kvRaw || 'q8_0'); return }
            applyTuning({ kv: value === '' ? null : value })
          },
          children: [
            jsx('option', { key: 'a', value: '', children: t('kvAuto') }),
            jsx('option', { key: 'q', value: 'q8_0', children: t('kvQ8') }),
            jsx('option', { key: 'b', value: 'bf16', children: 'bf16' }),
            jsx('option', { key: 'c', value: 'custom', children: t('kvCustom') }),
          ] }) }),
    ] }))
    if (!kvIsPreset || showKvCustom) {
      eng.push(jsx('div', { key: 'kvc', className: 'cd-item-actions', children: [
        jsx('input', { key: 'i', className: 'cd-input', style: { maxWidth: '120px' }, value: kvCustom,
          placeholder: 'q8_0', disabled, onChange: (ev) => setKvCustom(ev.target.value),
          'aria-label': t('kvLabel') }),
        jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', disabled,
          onClick: () => { if (kvCustom.trim()) applyTuning({ kv: kvCustom.trim() }) },
          children: t('apply') }),
      ] }))
    }
    eng.push(jsx('p', { key: 'kvh', className: 'cd-hint', children: t('kvHint') }))
  }

  if (engineName === 'polystrata') {
    eng.push(jsx('div', { key: 'div1', className: 'cd-divider' }))
    // MTP
    const mtpValue = text(env.MTP).toLowerCase() === 'on' || text(env.MTP).toLowerCase() === 'yes' ? 'on'
      : (text(env.MTP).toLowerCase() === 'off' || text(env.MTP).toLowerCase() === 'no' ? 'off' : '')
    eng.push(jsx('label', { key: 'mtp', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('mtpLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('select', { className: 'cd-select', value: mtpValue, disabled,
          onChange: (ev) => {
            const value = ev.target.value
            if (value === '') applyEnv(null, ['MTP'])
            else applyEnv({ MTP: value }, null)
          },
          children: [
            jsx('option', { key: 'a', value: '', children: t('autoOpt') }),
            jsx('option', { key: 'o', value: 'on', children: t('onOpt') }),
            jsx('option', { key: 'f', value: 'off', children: t('offOpt') }),
          ] }) }),
    ] }))
    // DRAFTER
    const drafterValue = ['mtp', 'dflash2', 'dfly2'].includes(text(env.DRAFTER).toLowerCase())
      ? text(env.DRAFTER).toLowerCase() : ''
    eng.push(jsx('label', { key: 'dr', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('drafterLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('select', { className: 'cd-select', value: drafterValue, disabled,
          onChange: (ev) => {
            const value = ev.target.value
            if (value === '') applyEnv(null, ['DRAFTER'])
            else applyEnv({ DRAFTER: value }, null)
          },
          children: [
            jsx('option', { key: 'a', value: '', children: t('autoOpt') }),
            jsx('option', { key: 'm', value: 'mtp', children: 'mtp' }),
            jsx('option', { key: 'd', value: 'dflash2', children: 'dflash2' }),
            jsx('option', { key: 'f', value: 'dfly2', children: 'dfly2' }),
          ] }) }),
    ] }))
    // VRAM reserve
    eng.push(jsx('label', { key: 'vram', className: 'cd-row2', children: [
      jsx('span', { key: 'l', className: 'cd-row2-label', children: t('vramLabel') }),
      jsx('span', { key: 'c', className: 'cd-row2-ctl', children:
        jsx('input', { className: 'cd-input', style: { width: '110px' }, inputMode: 'numeric',
          value: vram, placeholder: t('vramPlaceholder'), disabled,
          onChange: (ev) => setVram(ev.target.value.replace(/[^0-9]/g, '')),
          onBlur: () => {
            const current = text(env.VRAM_RESERVE)
            const want = vram.trim()
            if (want === current) return
            if (want === '') applyEnv(null, ['VRAM_RESERVE'])
            else if (/^\d+$/.test(want)) applyEnv({ VRAM_RESERVE: want }, null)
          } }) }),
    ] }))
    eng.push(jsx('p', { key: 'vramh', className: 'cd-hint', children: t('vramHint') }))
  }

  rows.push(jsx('div', { key: 'gen', className: 'cd-box', children: general }))
  rows.push(jsx('div', { key: 'upd', className: 'cd-box', children: updates }))
  rows.push(jsx('div', { key: 'eng', className: 'cd-box', children: eng }))
  return jsx('div', { className: 'cd', children: rows })
}

// ── main pane -------------------------------------------------------------------
function CadgerBody() {
  // The agent this page is shown for: ctx.rest targets it, and so must our SSE URL.
  const activeProfile = useValue(host.state.profile)
  const [snap, setSnap] = useState(null)
  const [models, setModels] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const [logs, setLogs] = useState(null)
  const [journal, setJournal] = useState(null)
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
  const refreshAll = useCallback(() => {
    loadState(); loadModels(); loadStatus()
  }, [loadState, loadModels, loadStatus])

  // Reload when the focused agent changes (ctx.rest follows it).
  useEffect(() => { refresh() }, [activeProfile, refresh])

  // Poll the state: 3 s while visible, 15 s while hidden, immediate when shown again.
  useEffect(() => {
    let closed = false
    let timer = null
    const hidden = () => (typeof document !== 'undefined' && document.visibilityState === 'hidden')
    const schedule = () => {
      if (closed) return
      timer = setTimeout(async () => {
        if (closed) return
        if (!hidden()) await loadState()
        schedule()
      }, hidden() ? HIDDEN_POLL_MS : POLL_MS)
    }
    schedule()
    const onVisible = () => { if (!hidden()) loadState() }
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisible)
    return () => {
      closed = true
      if (timer) clearTimeout(timer)
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisible)
    }
  }, [activeProfile, loadState])

  const sectionOn = useCallback((name) => sections.length === 0 || sections.indexOf(name) >= 0, [sections])
  const wantUpdates = mode === 'expert' && panel === 'main' && sectionOn('updates')
  useEffect(() => { if (wantUpdates) loadPcSettings() }, [wantUpdates, loadPcSettings])

  const checkUpdates = useCallback(async () => {
    setBusy('updates'); setNote(null); setError(null)
    try {
      const res = await rest('/updates/check', { method: 'POST', body: { target: 'all' }, timeoutMs: 30000 })
      if (res && (res.http_status === 200 || res.http_status === 202) && !res.error) {
        setNote(tOf(lang, 'updatesCheckStarted'))
        loadState()
        if (wantUpdates) loadPcSettings()
      } else setError(errorOf(res, lang) || 'refused')
    } catch (err) { setError(String((err && err.message) || err)) }
    finally { setBusy('') }
  }, [lang, loadState, wantUpdates, loadPcSettings])

  const act = useCallback(async (name, path, body, okNote) => {
    setBusy(name); setNote(null); setError(null)
    try {
      const res = await rest(path, { method: 'POST', body, timeoutMs: 60000 })
      const bad = !res || res.error || res.http_status >= 400 || res.http_status === 0
      if (bad) setError(errorOf(res, lang) || 'refused')
      else if (typeof okNote === 'function') setNote(okNote(res) || null)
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

  const toggleJournal = useCallback(async () => {
    if (journal) { setJournal(null); return }
    setBusy('journal')
    try {
      const res = await rest('/journal?limit=50', { timeoutMs: 10000 })
      setJournal(Array.isArray(res && res.events) ? res.events : [])
    } catch (err) { setJournal([]) }
    finally { setBusy('') }
  }, [journal])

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

  const backToMain = () => { setPanel('main'); refreshAll() }
  if (panel === 'backup') {
    return jsx('div', { className: 'cd', children: jsx(BackupPanel, {
      lang, pcConfigured: Boolean(prefs && prefs.configured), onBack: backToMain,
    }) })
  }
  if (panel === 'models') {
    return jsx('div', { className: 'cd', children: jsx(ModelsPanel, {
      lang, tuning: { context: model.context || '', kv: model.kv || '', vision: model.vision || '' },
      onBack: backToMain, onChanged: refreshAll,
    }) })
  }
  if (panel === 'settings') {
    return jsx('div', { className: 'cd', children: jsx(SettingsPanel, {
      lang, snap, onBack: backToMain, onChanged: refreshAll,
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
    jsx('span', { key: 'n', className: 'cd-name', children: 'Cadger' }),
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

  // Beginner guard: Hermes refuses a model served with less than 64 000 tokens.
  if (snap && modelSelected && (phase === 'serving' || phase === 'idle')
      && (Number(model.context) || 0) < 64000) {
    children.push(jsx('div', { key: 'ctxwarn', className: 'cd-alert', children: [
      jsx('span', { key: 't', className: 'cd-alert-text', children: t('ctxTooSmall') }),
      jsx('button', { key: 'b', type: 'button', className: 'cd-linkbtn', disabled: Boolean(busy),
        onClick: () => { setNote(null); setMenuOpen(false); setPanel('settings') },
        children: t('openSettings') }),
    ] }))
  }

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
        onClick: () => act('wake', '/wake', undefined, (res) => (res && res.sent ? t('wakeSent') : t('wakeAlreadyOn'))),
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

  // Shortcuts to the two everyday panels (kept visible in simple and expert mode).
  children.push(jsx('div', { key: 'shortcuts', className: 'cd-acts', style: { marginTop: '0' }, children: [
    jsx(Button, { key: 'm', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
      onClick: () => { setMenuOpen(false); setNote(null); setPanel('models') }, children: t('modelsTitle') }),
    jsx(Button, { key: 's', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
      onClick: () => { setMenuOpen(false); setNote(null); setPanel('settings') }, children: t('settingsTitle') }),
  ] }))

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
        body.push(jsx('div', { key: 'check', className: 'cd-acts', style: { marginTop: '2px' }, children: [
          jsx(Button, { key: 'b', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
            onClick: checkUpdates, children: busy === 'updates' ? t('updatesChecking') : t('updatesCheckBtn') }),
        ] }))
      } else {
        body.push(jsx('span', { key: 'unavail', className: 'cd-hint', children: t('updatesUnavailable') }))
      }
      children.push(jsx('details', { key: 'sec-updates', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('updates') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: body }),
      ] }))
    }

    // Wake journal (debug): last events written by the provider transport.
    if (sectionOn('engine')) {
      const jbody = [
        jsx('span', { key: 'h', className: 'cd-hint', children: t('journalHint') }),
        jsx('div', { key: 'a', className: 'cd-acts', style: { marginTop: '0' }, children: [
          jsx(Button, { key: 'j', size: 'micro', variant: 'ghost', disabled: Boolean(busy),
            onClick: toggleJournal, children: journal ? t('journalHide') : t('journalLoad') }),
        ] }),
      ]
      if (journal) {
        const lines = journal.slice().reverse().map((ev) => {
          const at = String(ev.at || '').replace('T', ' ').replace('Z', '')
          const rest = ['code', 'phase', 'model', 'outcome', 'waited_s', 'sent', 'duration_ms', 'message']
            .filter((k) => ev[k] !== undefined && ev[k] !== null && ev[k] !== '')
            .map((k) => k + '=' + text(ev[k])).join(' · ')
          return join([at, text(ev.kind), rest])
        })
        jbody.push(jsx('pre', { key: 'j', className: 'cd-pre', children: lines.length ? lines.join('\n') : t('journalEmpty') }))
      }
      children.push(jsx('details', { key: 'sec-journal', className: 'cd-sect', children: [
        jsx('summary', { key: 's', children: t('journalTitle') }),
        jsx('div', { key: 'b', className: 'cd-sect-body', children: jbody }),
      ] }))
    }
  }

  const footParts = ['Cadger', text(snap && snap.version)]
  if (mode === 'expert' && phase) footParts.push(phase)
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
  name: 'Cadger',
  description: 'PC gaming state, models, benchmark and Wake for Cadger, with backup and restore.',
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
