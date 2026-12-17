// Theta Edge Node page for Hermes Desktop (Hermes v1+ page + sidebar nav).
// The content is deliberately Theta-skinned (dark navy + cyan/green gradient);
// the app's own page chrome and sidebar stay native.

import {
  useQuery,
  useMutation,
  useQueryClient,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  PALETTE_AREA,
  host
} from '@hermes/plugin-sdk'
import React, { useEffect, useRef, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

let ctxRef = null
const api = (path, options) => {
  if (!ctxRef) return Promise.reject(new Error('plugin not ready'))
  return ctxRef.rest(path, options)
}

const ROUTE = '/theta-edge-node'
const TEC_DASHBOARD = 'https://thetaedgecloud.com/dashboard'

const T = {
  bg: '#131722',
  panel: '#1B2436',
  panel2: '#222C42',
  stroke: '#2C3852',
  text: '#F4F7FF',
  dim: '#A7B3C9',
  faint: '#7C8AA3',
  cyan: '#2CB5F5',
  green: '#2AF598',
  danger: '#FF5C7A',
  warning: '#F5B84B',
  onGradient: '#071018'
}

const S = {
  root: {
    display: 'flex',
    flexDirection: 'column',
    height: '100%',
    minHeight: 0,
    background: T.bg,
    color: T.text,
    fontSize: '12px',
    overflow: 'auto'
  },
  inner: { width: '100%', maxWidth: '880px', boxSizing: 'border-box', padding: '18px 22px 40px' },
  header: { paddingBottom: '2px' },
  wordmarkRow: { display: 'flex', alignItems: 'baseline', gap: '8px' },
  wordmark: { fontSize: '16px', fontWeight: 800, letterSpacing: '0.16em', color: T.text },
  wordmarkDim: { fontSize: '10px', letterSpacing: '0.14em', color: T.faint, textTransform: 'uppercase' },
  gradient: {
    height: '2px',
    marginTop: '9px',
    borderRadius: '1px',
    background: 'linear-gradient(90deg, ' + T.cyan + ', ' + T.green + ')'
  },
  tabs: { display: 'flex', gap: '6px', marginTop: '12px' },
  tab: active => ({
    padding: '6px 12px',
    border: 'none',
    borderRadius: '6px',
    cursor: 'pointer',
    fontSize: '11px',
    fontWeight: active ? 700 : 500,
    background: active ? T.panel2 : 'transparent',
    color: active ? T.text : T.dim
  }),
  body: { marginTop: '12px' },
  card: {
    background: T.panel,
    border: '1px solid ' + T.stroke,
    borderRadius: '10px',
    padding: '12px 14px',
    marginBottom: '10px'
  },
  cardFlat: {
    border: '1px solid ' + T.stroke,
    borderRadius: '10px',
    padding: '12px 14px',
    marginBottom: '10px'
  },
  label: {
    fontSize: '9px',
    textTransform: 'uppercase',
    letterSpacing: '0.09em',
    color: T.faint,
    marginBottom: '4px'
  },
  value: { fontSize: '21px', fontWeight: 700, fontVariantNumeric: 'tabular-nums' },
  small: { fontSize: '11px', color: T.dim, lineHeight: 1.5 },
  row: { display: 'flex', justifyContent: 'space-between', gap: '10px', padding: '3px 0', alignItems: 'baseline' },
  mono: {
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
    fontSize: '10px',
    wordBreak: 'break-all',
    color: T.text
  },
  btn: {
    padding: '7px 10px',
    borderRadius: '7px',
    border: '1px solid ' + T.stroke,
    background: T.panel2,
    color: T.text,
    cursor: 'pointer',
    fontSize: '11px'
  },
  primary: {
    padding: '8px 12px',
    borderRadius: '7px',
    border: 'none',
    background: 'linear-gradient(90deg, ' + T.cyan + ', ' + T.green + ')',
    color: T.onGradient,
    cursor: 'pointer',
    fontSize: '11px',
    fontWeight: 800
  },
  danger: {
    padding: '7px 10px',
    borderRadius: '7px',
    border: '1px solid ' + T.danger,
    background: 'transparent',
    color: T.danger,
    cursor: 'pointer',
    fontSize: '11px'
  },
  input: {
    width: '100%',
    padding: '7px 9px',
    borderRadius: '7px',
    border: '1px solid ' + T.stroke,
    background: T.panel2,
    color: T.text,
    fontSize: '11px',
    boxSizing: 'border-box',
    marginBottom: '6px'
  },
  error: { color: T.danger, fontSize: '11px', lineHeight: 1.45, marginTop: '6px' },
  ok: { color: T.green, fontSize: '11px', marginTop: '6px' },
  warning: { color: T.warning, fontSize: '11px', lineHeight: 1.45, marginTop: '6px' },
  bar: { height: '6px', borderRadius: '3px', background: T.stroke, overflow: 'hidden', margin: '7px 0' },
  barFill: pct => ({
    height: '100%',
    width: Math.max(0, Math.min(100, pct)) + '%',
    background: 'linear-gradient(90deg, ' + T.cyan + ', ' + T.green + ')',
    transition: 'width 0.2s'
  }),
  pill: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '5px',
    padding: '3px 7px',
    borderRadius: '999px',
    background: T.panel2,
    color: T.dim,
    fontSize: '10px'
  },
  pre: {
    margin: 0,
    padding: '8px',
    borderRadius: '8px',
    background: T.panel2,
    color: T.dim,
    maxHeight: '260px',
    overflow: 'auto',
    fontSize: '10px',
    lineHeight: 1.45,
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word'
  },
  actions: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center' },
  divider: { borderTop: '1px solid ' + T.stroke, marginTop: '12px', paddingTop: '12px' }
}

const usd = value =>
  Number(value || 0).toLocaleString(undefined, {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 2
  })

const num = (value, digits = 4) =>
  Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: digits })

const bytes = value => {
  const n = Number(value || 0)
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + ' MB'
  if (n >= 1024) return (n / 1024).toFixed(0) + ' KB'
  return n + ' B'
}

const shortHash = value => (value ? String(value).slice(0, 10) + '…' + String(value).slice(-8) : '—')

function Dot({ ok, warn }) {
  return jsx('span', {
    style: {
      display: 'inline-block',
      width: '8px',
      height: '8px',
      borderRadius: '50%',
      background: ok ? T.green : warn ? T.warning : T.danger,
      flex: '0 0 auto'
    }
  })
}

function Row({ label, value, mono }) {
  return jsxs('div', {
    style: S.row,
    children: [
      jsx('span', { style: S.small, children: label }),
      jsx('span', {
        style: mono ? S.mono : { fontSize: '11px', fontVariantNumeric: 'tabular-nums' },
        children: value
      })
    ]
  })
}

function ToggleRow({ title, description, on, busy, onToggle, disabled }) {
  return jsxs('div', {
    style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', padding: '6px 0' },
    children: [
      jsxs('div', { children: [
        jsx('div', { style: { fontSize: '11px', fontWeight: 600 }, children: title }),
        description ? jsx('div', { style: S.small, children: description }) : null
      ] }),
      jsx('button', {
        type: 'button',
        disabled: Boolean(disabled) || Boolean(busy),
        style: on ? S.primary : S.btn,
        onClick: () => onToggle(!on),
        children: on ? 'On' : 'Off'
      })
    ]
  })
}

function Sparkline({ data }) {
  const points = Array.isArray(data) ? data : []
  const values = points.map(point => Number(point.tfuel || 0))
  const max = Math.max(...values, 0.000001)
  if (!values.length || values.every(value => value === 0)) {
    return jsx('div', { style: { ...S.small, padding: '10px 0' }, children: 'No jobs recorded yet.' })
  }
  const width = 300
  const height = 64
  const step = values.length > 1 ? width / (values.length - 1) : width
  const coords = values.map((value, index) => [index * step, height - 5 - (value / max) * (height - 14)])
  const line = coords.map(([x, y]) => x.toFixed(1) + ',' + y.toFixed(1)).join(' ')
  const area = '0,' + height + ' ' + line + ' ' + width + ',' + height
  return jsxs('svg', {
    viewBox: '0 0 ' + width + ' ' + height,
    style: { width: '100%', height: '64px', display: 'block' },
    children: [
      jsx('defs', {
        children: jsxs('linearGradient', {
          id: 'theta-spark',
          x1: '0',
          y1: '0',
          x2: '0',
          y2: '1',
          children: [
            jsx('stop', { offset: '0%', stopColor: T.cyan, stopOpacity: '0.34' }),
            jsx('stop', { offset: '100%', stopColor: T.cyan, stopOpacity: '0' })
          ]
        })
      }),
      jsx('polygon', { points: area, fill: 'url(#theta-spark)' }),
      jsx('polyline', {
        points: line,
        fill: 'none',
        stroke: T.green,
        strokeWidth: '2',
        strokeLinejoin: 'round',
        strokeLinecap: 'round'
      })
    ]
  })
}

function StatusChip() {
  const status = useQuery({
    queryKey: ['theta', 'status'],
    queryFn: () => api('/node/status'),
    refetchInterval: 30000
  })
  const running = Boolean(status.data && status.data.running)
  return jsxs('button', {
    type: 'button',
    title: running ? 'Theta Edge Node running' : 'Theta Edge Node offline',
    onClick: () => {
      if (host && typeof host.navigate === 'function') host.navigate(ROUTE)
    },
    style: {
      display: 'flex',
      alignItems: 'center',
      gap: '5px',
      padding: '0 6px',
      border: 'none',
      background: 'transparent',
      color: 'var(--ui-text-secondary)',
      cursor: 'pointer',
      fontSize: '11px'
    },
    children: [jsx(Dot, { ok: running }), jsx('span', { children: 'Theta' })]
  })
}

function InstallCard({ install, installStart, recheck }) {
  const [consent, setConsent] = useState(false)
  const progress = install.data || {}
  const phase = progress.phase || 'idle'
  const busy = phase === 'downloading' || phase === 'verifying' || phase === 'installing'
  const pct = progress.total ? (progress.downloaded / progress.total) * 100 : 0

  if (phase === 'manual' || phase === 'failed') {
    return jsxs('div', {
      style: S.card,
      children: [
        jsx('div', { style: S.label, children: 'Install' }),
        jsx('div', { style: S.warning, children: progress.error || 'The installer needs attention.' }),
        jsx('div', {
          style: S.small,
          children: 'Already finished the installer window? Press Recheck install and the plugin rescans the install folders and the registry. If it is still not found, restart Hermes: the plugin rescans at startup.'
        }),
        jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
          jsx('button', {
            type: 'button',
            style: S.primary,
            disabled: recheck.isLoading || recheck.isPending,
            onClick: () => recheck.mutate(),
            children: recheck.isLoading || recheck.isPending ? 'Checking…' : 'Recheck install'
          }),
          jsx('button', { type: 'button', style: S.btn, onClick: () => installStart.mutate(), children: 'Retry download' })
        ] }),
        recheck.data && recheck.data.installed
          ? jsx('div', { style: S.ok, children: 'Found at ' + recheck.data.exe_path })
          : null,
        recheck.error ? jsx('div', { style: S.error, children: recheck.error.message }) : null
      ]
    })
  }

  if (busy || phase === 'verifying' || phase === 'done') {
    const errorText = progress.error || ''
    return jsxs('div', {
      style: S.card,
      children: [
        jsx('div', { style: S.label, children: phase === 'done' ? 'Installed' : 'Installing' }),
        jsx(Row, { label: 'Phase', value: phase }),
        progress.total ? jsx('div', { style: S.bar, children: jsx('div', { style: S.barFill(pct) }) }) : null,
        progress.total
          ? jsx('div', { style: S.small, children: bytes(progress.downloaded) + ' of ' + bytes(progress.total) })
          : null,
        progress.signature && progress.signature.status
          ? jsx(Row, { label: 'Signature', value: progress.signature.status + (progress.signature.subject ? ' · ' + progress.signature.subject : '') })
          : null,
        progress.sha256 ? jsx(Row, { label: 'SHA-256', value: progress.sha256, mono: true }) : null,
        errorText ? jsx('div', { style: S.warning, children: errorText }) : null,
        phase === 'done' ? jsx('div', { style: S.ok, children: 'Installed: ' + (progress.installed_path || '') }) : null
      ]
    })
  }

  const notInstalled = !consent
  if (notInstalled) {
    return jsxs('div', {
      style: S.card,
      children: [
        jsx('div', { style: S.label, children: 'First run' }),
        jsx('div', { style: { ...S.value, fontSize: '16px', marginBottom: '4px' }, children: 'Theta Edge Node is not installed' }),
        jsx('div', { style: S.small, children: 'Hermes can download the official Theta installer, verify its signature, and install it. The node then runs on this machine and earns TFUEL to its own node wallet.' }),
        jsxs('div', { style: { ...S.actions, marginTop: '10px' }, children: [
          jsx('button', { type: 'button', style: S.primary, onClick: () => setConsent(true), children: 'Set up Edge Node' }),
          jsx('button', {
            type: 'button',
            style: S.btn,
            disabled: recheck.isLoading || recheck.isPending,
            onClick: () => recheck.mutate(),
            children: recheck.isLoading || recheck.isPending ? 'Checking…' : 'Already installed? Recheck'
          })
        ] }),
        recheck.data && !recheck.data.installed && recheck.data.error
          ? jsx('div', { style: S.warning, children: recheck.data.error })
          : null
      ]
    })
  }

  return jsxs('div', {
    style: S.card,
    children: [
      jsx('div', { style: S.label, children: 'Confirm install' }),
      jsx('div', { style: S.small, children: 'Hermes will download the official Theta Edge Node installer (about 230 MB) from theta-mkt-api.thetatoken.org, verify the Authenticode signature, and run it. Nothing is installed until you confirm.' }),
      jsxs('div', { style: { ...S.actions, marginTop: '10px' }, children: [
        jsx('button', { type: 'button', style: S.primary, onClick: () => installStart.mutate(), children: 'Download and install' }),
        jsx('button', { type: 'button', style: S.btn, onClick: () => setConsent(false), children: 'Cancel' })
      ] }),
      installStart.error ? jsx('div', { style: S.error, children: installStart.error.message }) : null
    ]
  })
}

function NodeTab({ settings, status, patchSettings, service }) {
  const queryClient = useQueryClient()
  const install = useQuery({
    queryKey: ['theta', 'install'],
    queryFn: () => api('/node/install/status'),
    refetchInterval: 2000
  })
  const [openLogs, setOpenLogs] = useState(false)
  const [confirmReinstall, setConfirmReinstall] = useState(false)
  const [diagMessage, setDiagMessage] = useState('')
  const [walletPassword, setWalletPassword] = useState('')
  const unlockWallet = useMutation({
    mutationFn: () => api('/wallet/unlock', { method: 'POST', body: { password: walletPassword } }),
    onSuccess: () => {
      setWalletPassword('')
      queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
    }
  })
  const logs = useQuery({
    queryKey: ['theta', 'logs'],
    queryFn: () => api('/node/logs?lines=200'),
    enabled: openLogs,
    refetchInterval: openLogs ? 5000 : false
  })
  const launch = useMutation({
    mutationFn: () => api('/node/launch', { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
  })
  const stop = useMutation({
    mutationFn: () => api('/node/stop', { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
  })
  const installStart = useMutation({
    mutationFn: () => api('/node/install', { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['theta', 'install'] })
  })
  const recheck = useMutation({
    mutationFn: () => api('/node/recheck', { method: 'POST' }),
    onSuccess: data => {
      queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'install'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'service'] })
      return data
    }
  })
  const updateStart = useMutation({
    mutationFn: () => api('/node/update', { method: 'POST' }),
    onSuccess: () => {
      setConfirmReinstall(false)
      queryClient.invalidateQueries({ queryKey: ['theta', 'install'] })
    }
  })
  const previousRunning = useRef(false)

  useEffect(() => {
    const running = Boolean(status.data && status.data.running)
    if (previousRunning.current && !running) {
      if (ctxRef && ctxRef.os && ctxRef.os.notify) {
        ctxRef.os.notify({
          title: 'Theta Edge Node offline',
          body: 'The local node stopped responding. Hermes will try to bring it back when Keep running is on.'
        })
      }
    }
    previousRunning.current = running
  }, [status.data])

  const data = status.data || {}
  const rewards = data.rewards || {}
  const runtime = data.runtime || {}
  const busy = launch.isLoading || launch.isPending || stop.isLoading || stop.isPending
  const keepAlive = Boolean(settings && settings.keep_alive)
  const startupValue = data.startup_value || ''
  const startOnLogin = Boolean(startupValue) || Boolean(settings && settings.start_on_login)
  const autoLaunch = Boolean(settings && settings.auto_launch)
  const syncedText =
    data.synced === null || data.synced === undefined
      ? '—'
      : data.synced
        ? 'yes' + (data.sync_lag_blocks === null || data.sync_lag_blocks === undefined ? '' : ' · lag ' + data.sync_lag_blocks + ' blocks')
        : 'no' + (data.sync_lag_blocks === null || data.sync_lag_blocks === undefined ? '' : ' · lag ' + data.sync_lag_blocks + ' blocks')

  return jsxs('div', {
    children: [
      !data.installed ? jsx(InstallCard, { install, installStart, recheck }) : null,
      data.installed
        ? jsxs('div', {
            style: S.card,
            children: [
              jsxs('div', {
                style: { display: 'flex', alignItems: 'center', gap: '7px', marginBottom: '7px' },
                children: [
                  jsx(Dot, { ok: Boolean(data.running), warn: Boolean(data.process_running) && !data.running }),
                  jsx('span', { style: { fontWeight: 700 }, children: data.running ? 'Node running' : data.process_running ? 'Process up, RPC offline' : 'Node offline' }),
                  data.version ? jsx('span', { style: S.pill, children: 'v' + (data.app_version || data.version) }) : null
                ]
              }),
              jsx(Row, { label: 'Holder', value: data.holder_address || '—', mono: true }),
              jsx(Row, { label: 'Synced', value: syncedText }),
              jsx(Row, { label: 'Peers', value: data.peers === null || data.peers === undefined ? '—' : data.peers }),
              data.block_height
                ? jsx(Row, { label: 'Block height', value: String(data.block_height) + (data.chain_height ? ' / ' + data.chain_height : '') })
                : null,
              jsx(Row, { label: 'Executable', value: data.exe_path || '—', mono: true }),
              jsx(Row, { label: 'Keystore', value: data.keystore_path || 'not found', mono: true }),
              data.core_version ? jsx(Row, { label: 'Core build', value: data.core_version }) : null,
              data.error ? jsx('div', { style: S.error, children: data.error }) : null
            ]
          })
        : null,
      data.installed && data.wallet_address && !data.wallet_unlocked
        ? jsxs('div', {
            style: S.card,
            children: [
              jsx('div', { style: S.label, children: 'Node wallet locked' }),
              jsx('div', { style: S.mono, children: data.wallet_address }),
              jsx('div', { style: { ...S.small, marginTop: '4px' }, children: 'The keystore is found and backed up to plugin data. Enter the node wallet password once so Hermes can store it encrypted in the credential vault and unlock balance, sweeps and agent tools.' }),
              jsx('input', {
                style: { ...S.input, marginTop: '8px' },
                type: 'password',
                placeholder: 'Node wallet password',
                value: walletPassword,
                onChange: event => setWalletPassword(event.target.value)
              }),
              jsx('button', {
                type: 'button',
                style: S.primary,
                disabled: !walletPassword || unlockWallet.isLoading || unlockWallet.isPending,
                onClick: () => unlockWallet.mutate(),
                children: unlockWallet.isLoading || unlockWallet.isPending ? 'Verifying…' : 'Unlock & save in Hermes vault'
              }),
              unlockWallet.error ? jsx('div', { style: S.error, children: unlockWallet.error.message }) : null
            ]
          })
        : null,
      data.installed
        ? jsxs('div', {
            style: S.card,
            children: [
              jsx('div', { style: S.label, children: 'Rewards' }),
              jsxs('div', { style: { display: 'flex', gap: '16px', marginTop: '2px' }, children: [
                jsxs('div', { children: [
                  jsx('div', { style: S.label, children: 'Pending balance' }),
                  jsx('div', { style: S.value, children: num(rewards.pending_tfuel, 4) }),
                  jsx('div', { style: S.small, children: 'TFUEL' })
                ] }),
                jsxs('div', { children: [
                  jsx('div', { style: S.label, children: 'Recent jobs' }),
                  jsx('div', { style: S.value, children: num(rewards.recent_tfuel, 4) }),
                  jsx('div', { style: S.small, children: 'TFUEL' })
                ] })
              ] }),
              jsx('div', { style: { marginTop: '6px' }, children: jsx(Sparkline, { data: rewards.daily }) }),
              jsx(Row, { label: 'Encoder pending', value: num(rewards.encoder_pending_tfuel, 4) + ' TFUEL' }),
              jsx(Row, { label: 'Paid', value: num(rewards.paid_tfuel, 4) + ' TFUEL' }),
              jsx(Row, { label: 'Jobs seen', value: rewards.jobs === undefined ? '—' : rewards.jobs }),
              data.rewards_error
                ? jsx('div', { style: S.warning, children: 'Rewards RPC unavailable: ' + data.rewards_error })
                : null,
              jsx('div', { style: S.small, children: 'Rewards are distributed during the first week of each month.' })
            ]
          })
        : null,
      data.installed
        ? jsxs('div', {
            style: S.cardFlat,
            children: [
              jsxs('div', { style: S.actions, children: [
                jsx('button', { type: 'button', style: S.primary, disabled: busy, onClick: () => launch.mutate(), children: 'Launch node' }),
                jsx('button', { type: 'button', style: S.danger, disabled: busy, onClick: () => stop.mutate(), children: 'Stop node' }),
                jsx('button', { type: 'button', style: S.btn, onClick: () => setConfirmReinstall(true), children: 'Reinstall / update' }),
                jsx('button', {
                  type: 'button',
                  style: S.btn,
                  disabled: recheck.isLoading || recheck.isPending,
                  onClick: () => recheck.mutate(),
                  children: 'Recheck install'
                }),
                jsx('button', { type: 'button', style: S.btn, onClick: () => setOpenLogs(value => !value), children: openLogs ? 'Hide logs' : 'Logs' }),
                jsx('button', {
                  type: 'button',
                  style: S.btn,
                  onClick: async () => {
                    setDiagMessage('')
                    try {
                      const report = await api('/diagnostics')
                      await ctxRef.os.writeClipboard(JSON.stringify(report, null, 2))
                      setDiagMessage('Diagnostics copied.')
                    } catch (error) {
                      setDiagMessage('Could not copy diagnostics: ' + error.message)
                    }
                  },
                  children: 'Copy diagnostics'
                })
              ] }),
              confirmReinstall
                ? jsxs('div', { style: { marginTop: '8px' }, children: [
                    jsx('div', { style: S.warning, children: 'Reinstall downloads the latest official installer and runs it over the current install. The node wallet is preserved.' }),
                    jsxs('div', { style: { ...S.actions, marginTop: '6px' }, children: [
                      jsx('button', { type: 'button', style: S.primary, onClick: () => updateStart.mutate(), children: 'Confirm reinstall' }),
                      jsx('button', { type: 'button', style: S.btn, onClick: () => setConfirmReinstall(false), children: 'Cancel' })
                    ] })
                  ] })
                : null,
              diagMessage ? jsx('div', { style: S.small, children: diagMessage }) : null,
              recheck.data && recheck.data.installed
                ? jsx('div', { style: S.ok, children: 'Install found: ' + recheck.data.exe_path })
                : null,
              launch.error ? jsx('div', { style: S.error, children: launch.error.message }) : null,
              stop.error ? jsx('div', { style: S.error, children: stop.error.message }) : null,
              updateStart.error ? jsx('div', { style: S.error, children: updateStart.error.message }) : null
            ]
          })
        : null,
      jsxs('div', {
        style: S.card,
        children: [
          jsx('div', { style: S.label, children: 'Uptime' }),
          jsx(ToggleRow, {
            title: 'Keep node running',
            description: 'Hermes checks the node every 45 seconds and restarts it if it stopped while Hermes is running.',
            on: keepAlive,
            busy: patchSettings.isPending,
            onToggle: value => patchSettings.mutate({ keep_alive: value })
          }),
          jsx(ToggleRow, {
            title: 'Start at Windows login',
            description: 'Adds Theta Edge Node to your Windows startup apps so the node launches when you sign in.',
            on: startOnLogin,
            busy: patchSettings.isPending,
            disabled: !data.installed,
            onToggle: value => patchSettings.mutate({ start_on_login: value })
          }),
          jsx(ToggleRow, {
            title: 'Resume on Hermes launch',
            description: 'Starts the node when Hermes opens if it was running when Hermes last exited.',
            on: autoLaunch,
            busy: patchSettings.isPending,
            onToggle: value => patchSettings.mutate({ auto_launch: value })
          }),
          patchSettings.error ? jsx('div', { style: S.error, children: patchSettings.error.message }) : null,
          startupValue ? jsx(Row, { label: 'Windows startup entry', value: startupValue, mono: true }) : null,
          data.paused ? jsx('div', { style: S.warning, children: 'Node stopped by you. Uptime and resume are paused until you launch it again or restart Hermes.' }) : null,
          runtime.supervisor
            ? jsx(Row, { label: 'Supervisor last check', value: runtime.supervisor.at || '' })
            : null,
          runtime.last_service
            ? jsx(Row, {
                label: 'Last service event',
                value: (runtime.last_service.event || '') + (runtime.last_service.reason ? ' (' + runtime.last_service.reason + ')' : '') + ' · ' + (runtime.last_service.at || '')
              })
            : null,
          service && service.data
            ? jsx(Row, { label: 'Supervisor', value: service.data.running ? 'node responding' : 'node not responding' })
            : null
        ]
      }),
      data.installed && openLogs
        ? jsxs('div', {
            style: S.card,
            children: [
              jsx('div', { style: S.label, children: 'Node logs' }),
              jsx('div', { style: { ...S.mono, marginBottom: '6px' }, children: logs.data && logs.data.path ? logs.data.path : 'No log file found.' }),
              jsx('pre', { style: S.pre, children: logs.data && logs.data.lines && logs.data.lines.length ? logs.data.lines.join('\n') : 'No lines yet.' })
            ]
          })
        : null
    ]
  })
}

function WalletTab({ wallet, balances, settings, patchSettings }) {
  const queryClient = useQueryClient()
  const [exportPassword, setExportPassword] = useState('')
  const [exportWord, setExportWord] = useState('')
  const [keyVisible, setKeyVisible] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  const [loginPassword, setLoginPassword] = useState('')
  const [tecAddress, setTecAddress] = useState('')
  const [tecTouched, setTecTouched] = useState(false)
  const [minInput, setMinInput] = useState('')
  const [reserveInput, setReserveInput] = useState('')
  const [maxInput, setMaxInput] = useState('')
  const [message, setMessage] = useState('')

  const data = wallet.data || {}
  const balance = balances.data || {}
  const sweep = data.sweep || {}
  const agent = data.agent || {}
  const lastSweep = data.last_sweep || null

  useEffect(() => {
    if (!tecTouched) setTecAddress(sweep.tec_receive_address || '')
  }, [sweep.tec_receive_address, tecTouched])

  useEffect(() => {
    if (minInput === '' && sweep.min_tfuel !== undefined) setMinInput(String(sweep.min_tfuel))
  }, [sweep.min_tfuel, minInput])

  useEffect(() => {
    if (reserveInput === '' && sweep.reserve_tfuel !== undefined) setReserveInput(String(sweep.reserve_tfuel))
  }, [sweep.reserve_tfuel, reserveInput])

  useEffect(() => {
    if (maxInput === '' && agent.max_tfuel !== undefined) setMaxInput(String(agent.max_tfuel))
  }, [agent.max_tfuel, maxInput])

  const verify = useMutation({ mutationFn: () => api('/wallet/verify-export', { method: 'POST' }) })
  const exportKey = useMutation({
    mutationFn: () => api('/wallet/export', { method: 'POST', body: { password: exportPassword } }),
    onSuccess: () => setKeyVisible(true)
  })
  const unlock = useMutation({
    mutationFn: () => api('/wallet/unlock', { method: 'POST', body: { password: loginPassword } }),
    onSuccess: () => {
      setLoginPassword('')
      queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
    }
  })
  const forget = useMutation({
    mutationFn: () => api('/wallet/forget-password', { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
  })
  const backup = useMutation({
    mutationFn: () => api('/wallet/import-keystore', { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
  })
  const sweepNow = useMutation({
    mutationFn: () => api('/wallet/sweep-now', { method: 'POST' }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'balances'] })
    }
  })

  if (!wallet.isLoading && !data.exists) {
    return jsxs('div', {
      style: S.card,
      children: [
        jsx('div', { style: S.label, children: 'Node wallet' }),
        jsx('div', { style: { ...S.value, fontSize: '16px' }, children: 'No node wallet found yet' }),
        jsx('div', { style: S.small, children: 'The Edge Node creates its internal wallet on first launch. Install and launch the node, then reopen this page.' }),
        data.keystore_dir ? jsx('div', { style: { ...S.mono, marginTop: '8px' }, children: data.keystore_dir }) : null
      ]
    })
  }

  const unlocked = Boolean(data.unlocked)
  const canSweep = Boolean(sweep.tec_receive_address)

  return jsxs('div', {
    children: [
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Node wallet' }),
        jsx('div', { style: S.mono, children: data.address || '—' }),
        jsx('div', { style: { ...S.small, marginTop: '4px' }, children: data.keystore_source === 'stored' ? 'Using the plugin backup of the node keystore.' : 'Using the keystore written by the Edge Node app.' }),
        jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
          jsx('button', { type: 'button', style: S.btn, onClick: () => ctxRef.os.writeClipboard(data.address), children: 'Copy address' }),
          jsx('button', { type: 'button', style: S.btn, onClick: () => ctxRef.os.openExternal('https://explorer.thetatoken.org/account/' + data.address), children: 'Explorer' }),
          jsx('button', {
            type: 'button',
            style: S.btn,
            disabled: backup.isLoading || backup.isPending,
            onClick: () => { setMessage(''); backup.mutate() },
            children: data.stored_path ? 'Refresh keystore backup' : 'Back up keystore to plugin data'
          })
        ] }),
        data.stored_path ? jsx(Row, { label: 'Backup', value: data.stored_path, mono: true }) : null,
        backup.data && backup.data.stored ? jsx('div', { style: S.ok, children: 'Keystore backed up to ' + backup.data.path }) : null,
        backup.error ? jsx('div', { style: S.error, children: backup.error.message }) : null
      ] }),
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Wallet login' }),
        unlocked
          ? jsxs('div', { children: [
              jsx('div', { style: S.ok, children: 'Signed in. The wallet password is saved in the Hermes credential vault (encrypted at rest).' }),
              jsx('div', { style: S.small, children: 'Automatic sweeps and the agent spending tool can now unlock the wallet without writing the password to plugin data.' }),
              jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
                jsx('button', {
                  type: 'button',
                  style: S.danger,
                  disabled: forget.isLoading || forget.isPending,
                  onClick: () => forget.mutate(),
                  children: 'Forget saved password'
                })
              ] }),
              forget.data && forget.data.removed ? jsx('div', { style: S.small, children: 'Saved password removed from the Hermes vault.' }) : null,
              forget.error ? jsx('div', { style: S.error, children: forget.error.message }) : null
            ] })
          : jsxs('div', { children: [
              jsx('div', { style: S.small, children: 'Sign in with the node wallet password once. Hermes verifies it against the keystore and saves the login in the Hermes credential vault, so sweeps and agent tools can use the wallet without storing the password in plugin data.' }),
              jsx('input', {
                style: { ...S.input, marginTop: '8px' },
                type: 'password',
                placeholder: 'Node wallet password',
                value: loginPassword,
                onChange: event => setLoginPassword(event.target.value)
              }),
              jsx('button', {
                type: 'button',
                style: S.primary,
                disabled: !loginPassword || unlock.isLoading || unlock.isPending,
                onClick: () => unlock.mutate(),
                children: unlock.isLoading || unlock.isPending ? 'Verifying…' : 'Unlock & save in Hermes vault'
              }),
              unlock.error ? jsx('div', { style: S.error, children: unlock.error.message }) : null
            ] })
      ] }),
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Value' }),
        jsx('div', { style: S.value, children: usd(balance.total_usd) }),
        jsx(Row, { label: 'Liquid TFUEL', value: num(balance.tfuel, 4) + (balance.tfuel_usd ? ' @ ' + usd(balance.tfuel_usd) : '') }),
        jsx(Row, { label: 'Pending rewards', value: num(balance.pending_tfuel, 4) + ' TFUEL' }),
        jsx(Row, { label: 'Total TFUEL', value: num(balance.total_tfuel, 4) + ' TFUEL' }),
        jsx(Row, { label: 'Price source', value: balance.price_source || '—' }),
        balance.price_error ? jsx('div', { style: S.warning, children: 'USD price unavailable: ' + balance.price_error }) : null,
        jsx('div', { style: { ...S.small, marginTop: '4px' }, children: 'Liquid TFUEL plus pending worker rewards; staked TFUEL is shown in the Edge Node app and the explorer.' })
      ] }),
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Auto-send TFUEL to Theta EdgeCloud' }),
        jsx('div', { style: S.small, children: 'No Theta EdgeCloud account yet? Create one, open Billing, copy the TFUEL deposit address, and paste it below. Received rewards then sweep to your EdgeCloud credit balance automatically.' }),
        jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
          jsx('button', {
            type: 'button',
            style: S.btn,
            onClick: () => ctxRef.os.openExternal(TEC_DASHBOARD),
            children: 'Open Theta EdgeCloud dashboard → Billing'
          })
        ] }),
        jsx('div', { style: { ...S.label, marginTop: '10px' }, children: 'Your Theta EdgeCloud billing TFUEL deposit address' }),
        jsx('input', {
          style: S.input,
          type: 'text',
          placeholder: '0x… paste the receive address from EdgeCloud Billing',
          value: tecAddress,
          onChange: event => { setTecTouched(true); setTecAddress(event.target.value) }
        }),
        jsxs('div', { style: S.actions, children: [
          jsx('button', {
            type: 'button',
            style: S.primary,
            disabled: patchSettings.isPending || !tecAddress || tecAddress.trim() === (sweep.tec_receive_address || ''),
            onClick: () => patchSettings.mutate({ tec_receive_address: tecAddress.trim() }, { onSuccess: () => setTecTouched(false) }),
            children: 'Save address'
          }),
          canSweep
            ? jsx('button', {
                type: 'button',
                style: S.btn,
                onClick: () => ctxRef.os.writeClipboard(sweep.tec_receive_address),
                children: 'Copy saved address'
              })
            : null
        ] }),
        jsx('div', { style: { marginTop: '6px' } }),
        jsx(ToggleRow, {
          title: 'Auto-send received TFUEL to Theta EdgeCloud',
          description: canSweep
            ? 'When the wallet balance reaches the minimum, the plugin sends balance minus the fee reserve to your EdgeCloud deposit address: ' + sweep.tec_receive_address
            : 'Save your EdgeCloud billing deposit address above first.',
          on: Boolean(sweep.enabled),
          busy: patchSettings.isPending,
          disabled: !canSweep,
          onToggle: value => patchSettings.mutate({ sweep_enabled: value })
        }),
        jsxs('div', { style: { display: 'flex', gap: '8px', marginTop: '6px', flexWrap: 'wrap' }, children: [
          jsxs('div', { style: { flex: '1 1 150px' }, children: [
            jsx('div', { style: S.label, children: 'Minimum balance to sweep (TFUEL)' }),
            jsx('input', { style: S.input, type: 'number', min: '0', step: '0.1', value: minInput, onChange: event => setMinInput(event.target.value) })
          ] }),
          jsxs('div', { style: { flex: '1 1 150px' }, children: [
            jsx('div', { style: S.label, children: 'Reserve kept for fees (TFUEL)' }),
            jsx('input', { style: S.input, type: 'number', min: '0', step: '0.01', value: reserveInput, onChange: event => setReserveInput(event.target.value) })
          ] })
        ] }),
        jsxs('div', { style: S.actions, children: [
          jsx('button', {
            type: 'button',
            style: S.btn,
            disabled: patchSettings.isPending,
            onClick: () => patchSettings.mutate({
              sweep_min_tfuel: Number(minInput || 0),
              sweep_reserve_tfuel: Number(reserveInput || 0)
            }),
            children: 'Save thresholds'
          }),
          jsx('button', {
            type: 'button',
            style: S.primary,
            disabled: !canSweep || !unlocked || sweepNow.isLoading || sweepNow.isPending,
            onClick: () => { setMessage(''); sweepNow.mutate() },
            children: sweepNow.isLoading || sweepNow.isPending ? 'Sending…' : 'Send now'
          })
        ] }),
        !unlocked ? jsx('div', { style: S.warning, children: 'Sign in above to enable sweeps.' }) : null,
        patchSettings.error ? jsx('div', { style: S.error, children: patchSettings.error.message }) : null,
        sweepNow.error ? jsx('div', { style: S.error, children: sweepNow.error.message }) : null,
        sweepNow.data
          ? jsx('div', { style: sweepNow.data.status === 'sent' ? S.ok : S.warning, children: sweepNow.data.status === 'sent' ? 'Sent ' + num(sweepNow.data.amount_tfuel, 4) + ' TFUEL · tx ' + shortHash(sweepNow.data.tx_hash) : 'Nothing sent: ' + sweepNow.data.status + ' (balance ' + num(sweepNow.data.balance_tfuel || 0, 4) + ' TFUEL)' })
          : null,
        lastSweep
          ? jsx(Row, {
              label: 'Last sweep',
              value: lastSweep.status === 'sent'
                ? num(lastSweep.amount_tfuel, 4) + ' TFUEL → ' + shortHash(lastSweep.to) + ' · ' + shortHash(lastSweep.tx_hash)
                : (lastSweep.status || '') + (lastSweep.error ? ': ' + lastSweep.error : lastSweep.at ? ' · ' + lastSweep.at : '')
            })
          : null
      ] }),
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Agent wallet access' }),
        jsx(ToggleRow, {
          title: 'Allow the agent to spend from this wallet',
          description: 'Enables the theta_wallet_send tool. Each transfer is capped at the ceiling below; the wallet must be signed in above.',
          on: Boolean(agent.enabled),
          busy: patchSettings.isPending,
          onToggle: value => patchSettings.mutate({ agent_spend_enabled: value })
        }),
        jsxs('div', { style: { display: 'flex', gap: '8px', alignItems: 'flex-end', flexWrap: 'wrap' }, children: [
          jsxs('div', { style: { flex: '1 1 180px' }, children: [
            jsx('div', { style: S.label, children: 'Per-transfer ceiling (TFUEL)' }),
            jsx('input', { style: S.input, type: 'number', min: '0', step: '0.1', value: maxInput, onChange: event => setMaxInput(event.target.value) })
          ] }),
          jsx('button', {
            type: 'button',
            style: S.btn,
            disabled: patchSettings.isPending || !Number(maxInput),
            onClick: () => patchSettings.mutate({ agent_spend_max_tfuel: Number(maxInput) }),
            children: 'Save ceiling'
          })
        ] })
      ] }),
      jsxs('div', { style: S.card, children: [
        jsx('div', { style: S.label, children: 'Export wallet' }),
        jsx('div', { style: S.small, children: 'Recommended: use the Edge Node app. Open the node, choose Info → Export Wallet as Keystore, and save the file. It works even if you later forget the node password.' }),
        jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
          jsx('button', { type: 'button', style: S.btn, onClick: () => data.downloads_dir && ctxRef.os.revealPath(data.downloads_dir), children: 'Open Downloads' }),
          jsx('button', { type: 'button', style: S.primary, disabled: verify.isLoading || verify.isPending, onClick: () => { setMessage(''); verify.mutate() }, children: 'Verify exported keystore' })
        ] }),
        verify.data
          ? jsxs('div', { style: { marginTop: '8px' }, children: [
              verify.data.found
                ? jsxs('div', { children: [
                    jsx(Row, { label: 'Exported address', value: verify.data.address, mono: true }),
                    jsx('div', { style: verify.data.matches_node_wallet ? S.ok : S.warning, children: verify.data.matches_node_wallet ? 'Matches the node wallet.' : 'Does not match the node wallet.' })
                  ] })
                : jsx('div', { style: S.warning, children: 'No keystore-looking file found in Downloads in the last 7 days.' })
            ] })
          : null,
        verify.error ? jsx('div', { style: S.error, children: verify.error.message }) : null,
        jsxs('div', { style: S.divider, children: [
          jsxs('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }, children: [
            jsxs('div', { children: [
              jsx('div', { style: { fontSize: '11px', fontWeight: 600 }, children: 'Advanced: decrypt in Hermes' }),
              jsx('div', { style: S.small, children: 'Requires the password you set when you installed the node. No recovery if it is forgotten.' })
            ] }),
            jsx('button', { type: 'button', style: S.btn, onClick: () => setAdvanced(value => !value), children: advanced ? 'Hide' : 'Show' })
          ] }),
          advanced
            ? jsxs('div', { style: { marginTop: '8px' }, children: [
                jsx('input', { style: S.input, type: 'password', placeholder: 'Node password', value: exportPassword, onChange: event => setExportPassword(event.target.value) }),
                jsx('input', { style: S.input, type: 'text', placeholder: 'Type EXPORT to confirm', value: exportWord, onChange: event => setExportWord(event.target.value) }),
                jsx('button', {
                  type: 'button',
                  style: S.danger,
                  disabled: exportWord !== 'EXPORT' || !exportPassword || exportKey.isLoading || exportKey.isPending,
                  onClick: () => { setMessage(''); setKeyVisible(false); exportKey.reset(); exportKey.mutate() },
                  children: 'Reveal private key'
                }),
                keyVisible && exportKey.data && exportKey.data.private_key
                  ? jsxs('div', { style: { marginTop: '8px' }, children: [
                      jsx('div', { style: S.mono, children: exportKey.data.private_key }),
                      jsxs('div', { style: { ...S.actions, marginTop: '8px' }, children: [
                        jsx('button', { type: 'button', style: S.btn, onClick: () => ctxRef.os.writeClipboard(exportKey.data.private_key), children: 'Copy key' }),
                        jsx('button', { type: 'button', style: S.btn, onClick: () => { setKeyVisible(false); exportKey.reset() }, children: 'Hide' })
                      ] })
                    ] })
                  : null,
                exportKey.error ? jsx('div', { style: S.error, children: exportKey.error.message }) : null,
                jsx('div', { style: S.warning, children: 'Anyone with this key controls the node wallet. Copy it once, store it offline, then close this panel. The plugin never logs it.' })
              ] })
            : null
        ] }),
        message ? jsx('div', { style: S.small, children: message }) : null
      ] })
    ]
  })
}

function ThetaPage() {
  const [tab, setTab] = useState('node')
  const queryClient = useQueryClient()
  const settings = useQuery({ queryKey: ['theta', 'settings'], queryFn: () => api('/settings') })
  const status = useQuery({ queryKey: ['theta', 'status'], queryFn: () => api('/node/status'), refetchInterval: 15000 })
  const service = useQuery({ queryKey: ['theta', 'service'], queryFn: () => api('/service/status'), refetchInterval: 20000 })
  const wallet = useQuery({
    queryKey: ['theta', 'wallet'],
    queryFn: () => api('/wallet'),
    refetchInterval: 20000
  })
  const balances = useQuery({
    queryKey: ['theta', 'balances'],
    queryFn: () => api('/wallet/balances'),
    enabled: Boolean(wallet.data && wallet.data.exists),
    refetchInterval: 30000
  })
  const patchSettings = useMutation({
    mutationFn: body => api('/settings', { method: 'POST', body }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['theta', 'settings'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'status'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'service'] })
      queryClient.invalidateQueries({ queryKey: ['theta', 'wallet'] })
    }
  })
  const resumed = useRef(false)

  useEffect(() => {
    if (resumed.current) return
    const current = settings.data
    const node = status.data
    if (!current || !node) return
    if (current.auto_launch && current.last_running && node.installed && !node.process_running && !node.running) {
      resumed.current = true
      api('/node/launch', { method: 'POST' })
        .then(() => queryClient.invalidateQueries({ queryKey: ['theta', 'status'] }))
        .catch(() => {})
    }
  }, [settings.data, status.data, queryClient])

  const tabs = [
    ['node', 'Node'],
    ['wallet', 'Wallet']
  ]

  return jsxs('div', {
    style: S.root,
    children: [
      jsxs('div', {
        style: S.inner,
        children: [
          jsxs('div', { style: S.header, children: [
            jsxs('div', { style: S.wordmarkRow, children: [
              jsx('span', { style: S.wordmark, children: 'THETA' }),
              jsx('span', { style: S.wordmarkDim, children: 'Edge Node' })
            ] }),
            jsx('div', { style: S.gradient })
          ] }),
          jsx('div', {
            style: S.tabs,
            children: tabs.map(([id, label]) =>
              jsx('button', {
                key: id,
                type: 'button',
                style: S.tab(tab === id),
                onClick: () => setTab(id),
                children: label
              })
            )
          }),
          jsx('div', {
            style: S.body,
            children:
              tab === 'node'
                ? jsx(NodeTab, { settings: settings.data, status, patchSettings, service })
                : jsx(WalletTab, { wallet, balances, settings: settings.data, patchSettings })
          })
        ]
      })
    ]
  })
}

export default {
  id: 'theta-edge-node',
  name: 'Theta Edge Node',
  description: 'Theta Edge Node control room: install, uptime, wallet vault login, TEC sweep and agent tools.',
  register(ctx) {
    ctxRef = ctx
    ctx.register({
      id: 'theta-page',
      area: ROUTES_AREA,
      data: { path: ROUTE },
      render: () => jsx(ThetaPage, {})
    })
    ctx.register({
      id: 'theta-nav',
      area: SIDEBAR_NAV_AREA,
      data: { path: ROUTE, label: 'Theta Edge Node', codicon: 'server' }
    })
    ctx.register({
      id: 'theta-palette',
      area: PALETTE_AREA,
      data: {
        id: 'theta-edge-node.open',
        title: 'Open Theta Edge Node',
        run: () => {
          if (host && typeof host.navigate === 'function') host.navigate(ROUTE)
        }
      }
    })
    ctx.register({
      id: 'chip',
      area: 'statusBar.right',
      order: 140,
      render: () => jsx(StatusChip, {})
    })
  }
}
