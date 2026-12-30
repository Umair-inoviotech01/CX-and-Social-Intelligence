import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function GbpSyncBar({ orgId, role, onSynced }) {
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [lastRun, setLastRun] = useState(null)
  const [connecting, setConnecting] = useState(false)
  const [oauthNote, setOauthNote] = useState('')
  const canSync = role === 'admin' || role === 'manager'

  async function loadStatus() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/gbp/status', { orgId })
      setLastRun(payload.last_run)
    } catch (err) {
      setLastRun(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadStatus()
    const params = new URLSearchParams(window.location.search)
    if (params.get('gbp') === 'connected') {
      setOauthNote('Google account connected.')
    } else if (params.get('gbp') === 'denied') {
      setOauthNote('Google connection was cancelled.')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  async function handleConnect() {
    setConnecting(true)
    setError('')
    try {
      const payload = await apiFetch('/oauth/google/start', { orgId, method: 'POST' })
      window.location.assign(payload.authorization_url)
    } catch (err) {
      setError(err.message)
      setConnecting(false)
    }
  }

  async function handleSync() {
    setSyncing(true)
    setError('')
    try {
      await apiFetch('/gbp/sync', { orgId, method: 'POST' })
      for (let attempt = 0; attempt < 20; attempt += 1) {
        const payload = await apiFetch('/gbp/status', { orgId })
        setLastRun(payload.last_run)
        const status = payload.last_run?.status
        if (status === 'succeeded' || status === 'failed') {
          break
        }
        await new Promise((resolve) => setTimeout(resolve, 1500))
      }
      if (onSynced) {
        onSynced()
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setSyncing(false)
    }
  }

  return (
    <section className="card">
      <h2>GBP sync</h2>
      {loading ? <p>Loading last sync status…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !lastRun ? <p>No GBP sync has run yet.</p> : null}
      {lastRun ? (
        <p className="meta">
          Last status: {lastRun.status}
          {lastRun.error ? ` — ${lastRun.error}` : ''}
          {lastRun.finished_at ? ` · ${lastRun.finished_at}` : ''}
        </p>
      ) : null}
      {oauthNote ? <p className="meta">{oauthNote}</p> : null}
      {canSync ? (
        <>
          <button type="button" onClick={handleConnect} disabled={connecting}>
            {connecting ? 'Connecting…' : 'Connect Google'}
          </button>
          <button type="button" onClick={handleSync} disabled={syncing}>
            {syncing ? 'Syncing…' : 'Sync'}
          </button>
        </>
      ) : null}
    </section>
  )
}

export default GbpSyncBar
