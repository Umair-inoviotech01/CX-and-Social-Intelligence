import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function ListeningPage({ orgId, role }) {
  const [name, setName] = useState('')
  const [queryText, setQueryText] = useState('')
  const [preview, setPreview] = useState(null)
  const [queries, setQueries] = useState([])
  const [matches, setMatches] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const canSave = role === 'admin' || role === 'manager' || role === 'agent'

  async function loadQueries() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/listening-queries', { orgId })
      setQueries(payload.queries || [])
    } catch (err) {
      setQueries([])
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadQueries()
    setPreview(null)
    setMatches([])
    setSelectedId(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  async function handlePreview(event) {
    event.preventDefault()
    setError('')
    try {
      const payload = await apiFetch('/listening-queries/preview', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ query_text: queryText }),
      })
      setPreview(payload)
    } catch (err) {
      setPreview(null)
      setError(err.message)
    }
  }

  async function handleSave(event) {
    event.preventDefault()
    if (!canSave) {
      return
    }
    setSaving(true)
    setError('')
    try {
      const payload = await apiFetch('/listening-queries', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ name, query_text: queryText }),
      })
      setName('')
      await loadQueries()
      setSelectedId(payload.id)
      const matchPayload = await apiFetch(`/listening-queries/${payload.id}/matches`, { orgId })
      setMatches(matchPayload.matches || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function openMatches(queryId) {
    setError('')
    setSelectedId(queryId)
    try {
      const payload = await apiFetch(`/listening-queries/${queryId}/matches`, { orgId })
      setMatches(payload.matches || [])
    } catch (err) {
      setMatches([])
      setError(err.message)
    }
  }

  return (
    <section className="card">
      <h2>Listening queries</h2>
      <p className="meta">
        Use AND, OR, NOT, parentheses, and quoted phrases. Search covers mention text, OCR, and transcripts.
      </p>
      <form className="query-builder" onSubmit={handlePreview}>
        <label>
          Name
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Coffee complaints"
          />
        </label>
        <label>
          Query
          <input
            value={queryText}
            onChange={(event) => setQueryText(event.target.value)}
            placeholder='"table for two" OR coffee NOT decaf'
          />
        </label>
        <div className="evidence-actions">
          <button type="submit">Preview</button>
          {canSave ? (
            <button type="button" onClick={handleSave} disabled={saving || !name.trim()}>
              {saving ? 'Saving…' : 'Save'}
            </button>
          ) : null}
        </div>
      </form>

      {error ? <p className="error">{error}</p> : null}

      {preview ? (
        <div className="query-preview">
          <h3>Preview</h3>
          <p className="meta">Compiled tsquery: {preview.tsquery}</p>
          <p>
            {preview.total} {preview.total === 1 ? 'match' : 'matches'}
          </p>
          <ul className="mention-list">
            {(preview.matches || []).slice(0, 20).map((match, index) => (
              <li key={`${match.matched_in}-${match.mention_id}-${match.asset_id}-${index}`}>
                <strong>{match.matched_in}</strong>
                <p>{match.text || 'No text'}</p>
                <p className="meta">
                  {match.mention_id ? `mention ${match.mention_id}` : 'unlinked media'}
                  {match.asset_id ? ` · asset ${match.asset_id}` : ''}
                  {match.source_type ? ` · ${match.source_type}` : ''}
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <h3>Saved queries</h3>
      {loading ? <p>Loading queries…</p> : null}
      {!loading && queries.length === 0 ? <p>No listening queries saved yet.</p> : null}
      {queries.length > 0 ? (
        <ul className="health-list">
          {queries.map((query) => (
            <li key={query.id}>
              <div>
                <strong>{query.name}</strong>
                <p className="meta">{query.query_text}</p>
              </div>
              <button type="button" onClick={() => openMatches(query.id)}>
                Matches
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {selectedId ? (
        <div>
          <h3>Saved matches</h3>
          {matches.length === 0 ? <p>No matches stored for this query.</p> : null}
          {matches.length > 0 ? (
            <ul className="mention-list">
              {matches.map((match) => (
                <li key={match.id}>
                  <strong>{match.matched_in}</strong>
                  <p className="meta">
                    {match.mention_id ? `mention ${match.mention_id}` : 'unlinked media'}
                    {match.asset_id ? ` · asset ${match.asset_id}` : ''}
                  </p>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  )
}

export default ListeningPage
