import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

const TARGETS = {
  keyword: {
    label: 'YouTube keyword',
    placeholder: 'coffee shop reviews',
    empty: 'Enter a YouTube keyword',
  },
  channel: {
    label: 'YouTube channel',
    placeholder: '@handle or channel URL',
    empty: 'Enter a YouTube channel',
  },
  video: {
    label: 'YouTube video URL',
    placeholder: 'https://www.youtube.com/watch?v=...',
    empty: 'Enter a YouTube video URL',
  },
}

function sourceQuery(target, value) {
  const text = value.trim()
  if (target !== 'channel' || !text) {
    return text
  }
  if (
    text.startsWith('@') ||
    text.startsWith('UC') ||
    /^https?:\/\//i.test(text) ||
    text.includes('youtube.com/')
  ) {
    return text
  }
  return `@${text}`
}

function SyncHealthPage({ orgId, role }) {
  const [loading, setLoading] = useState(false)
  const [syncingId, setSyncingId] = useState(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [health, setHealth] = useState(null)
  const [youtubeReady, setYoutubeReady] = useState(null)
  const [target, setTarget] = useState('keyword')
  const [query, setQuery] = useState('')
  const canSync = role === 'admin' || role === 'manager'
  const targetMeta = TARGETS[target]

  async function loadHealth() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const [payload, healthPayload] = await Promise.all([
        apiFetch('/sync/health', { orgId }),
        fetch('/health').then((response) => response.json()),
      ])
      setHealth(payload)
      setYoutubeReady(Boolean(healthPayload?.config?.youtube_api_key_configured))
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

  async function handleCreateSource(event) {
    event.preventDefault()
    const nextQuery = sourceQuery(target, query)
    if (!nextQuery) {
      setError(targetMeta.empty)
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/sources', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ type: 'youtube', query: nextQuery }),
      })
      setQuery('')
      await loadHealth()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const sources = health?.sources || []

  return (
    <section className="card">
      <h2>Sync health</h2>
      <p className={youtubeReady ? 'status-ok' : 'status-warn'}>
        YouTube API: {youtubeReady === null ? 'checking…' : youtubeReady ? 'connected' : 'key missing'}
      </p>
      <button type="button" onClick={loadHealth} disabled={!orgId || loading}>
        Refresh
      </button>

      {canSync ? (
        <form className="source-form" onSubmit={handleCreateSource}>
          <label>
            Target
            <select
              value={target}
              onChange={(event) => {
                setTarget(event.target.value)
                setQuery('')
              }}
            >
              <option value="keyword">Keyword</option>
              <option value="channel">Channel</option>
              <option value="video">Video URL</option>
            </select>
          </label>
          <label>
            {targetMeta.label}
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={targetMeta.placeholder}
            />
          </label>
          <button type="submit" disabled={saving}>
            {saving ? 'Adding…' : 'Add YouTube source'}
          </button>
        </form>
      ) : null}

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
