import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function SyncHealthPage({ orgId, role }) {
  const [loading, setLoading] = useState(false)
  const [syncingId, setSyncingId] = useState(null)
  const [error, setError] = useState('')
  const [health, setHealth] = useState(null)
  const canSync = role === 'admin' || role === 'manager'

  async function loadHealth() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/sync/health', { orgId })
      setHealth(payload)
    } catch (err) {
      setHealth(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadHealth()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  async function handleSync(sourceId) {
    setSyncingId(sourceId)
    setError('')
    try {
      await apiFetch(`/sources/${sourceId}/sync`, { orgId, method: 'POST' })
      for (let attempt = 0; attempt < 20; attempt += 1) {
        const payload = await apiFetch('/sync/health', { orgId })
        setHealth(payload)
        const source = payload.sources.find((item) => item.id === sourceId)
        const status = source?.last_run?.status
        if (status === 'succeeded' || status === 'failed') {
          break
        }
        await new Promise((resolve) => setTimeout(resolve, 2000))
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setSyncingId(null)
    }
  }

  const sources = health?.sources || []

  return (
    <section className="card">
      <h2>Sync health</h2>
      <button type="button" onClick={loadHealth} disabled={!orgId || loading}>
        Refresh
      </button>

      {loading ? <p>Loading sync health…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && sources.length === 0 ? (
        <p>No sources yet.</p>
      ) : null}

      {!loading && health ? (
        <p className="meta">
          Status: {health.status}. Queued {health.counts.queued}, running{' '}
          {health.counts.running}, succeeded {health.counts.succeeded}, failed{' '}
          {health.counts.failed}.
        </p>
      ) : null}

      {!loading && sources.length > 0 ? (
        <ul className="health-list">
          {sources.map((source) => {
            const lastRun = source.last_run
            return (
              <li key={source.id}>
                <div>
                  <strong>
                    {source.type} · {source.query}
                  </strong>
                  <p className="meta">
                    Last run: {lastRun ? lastRun.status : 'never'}
                    {lastRun?.error ? ` — ${lastRun.error}` : ''}
                  </p>
                </div>
                {canSync ? (
                  <button
                    type="button"
                    onClick={() => handleSync(source.id)}
                    disabled={syncingId === source.id}
                  >
                    {syncingId === source.id ? 'Syncing…' : 'Sync'}
                  </button>
                ) : null}
              </li>
            )
          })}
        </ul>
      ) : null}
    </section>
  )
}

export default SyncHealthPage
