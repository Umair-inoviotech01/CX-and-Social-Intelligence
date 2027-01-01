import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function MentionsPage({ orgId, role }) {
  const canCorrect = role === 'admin' || role === 'manager' || role === 'agent'
  const [q, setQ] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)

  async function loadMentions(nextPage = page) {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (q.trim()) params.set('q', q.trim())
    if (from) params.set('from', from)
    if (to) params.set('to', to)
    params.set('page', String(nextPage))

    try {
      const payload = await apiFetch(`/mentions?${params.toString()}`, { orgId })
      setResult(payload)
      setPage(payload.page)
    } catch (err) {
      setResult(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadMentions(1)
    // Reload when the active organization changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  function handleSubmit(event) {
    event.preventDefault()
    loadMentions(1)
  }

  async function correctLabel(mentionId, label) {
    setError('')
    try {
      await apiFetch(`/mentions/${mentionId}/sentiment`, {
        orgId,
        method: 'POST',
        body: JSON.stringify({ label }),
      })
      await loadMentions(page)
    } catch (err) {
      setError(err.message)
    }
  }

  const mentions = result?.mentions || []
  const totalPages = result ? Math.max(1, Math.ceil(result.total / result.page_size)) : 1

  return (
    <section className="card">
      <h2>Mentions search</h2>
      <form className="search-form" onSubmit={handleSubmit}>
        <label>
          Query
          <input
            type="search"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            placeholder="dashboard"
          />
        </label>
        <label>
          From
          <input type="date" value={from} onChange={(event) => setFrom(event.target.value)} />
        </label>
        <label>
          To
          <input type="date" value={to} onChange={(event) => setTo(event.target.value)} />
        </label>
        <button type="submit" disabled={!orgId || loading}>
          Search
        </button>
      </form>

      {loading ? <p>Loading mentions…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && mentions.length === 0 ? (
        <p>No mentions found.</p>
      ) : null}
      {!loading && mentions.length > 0 ? (
        <ul className="mention-list">
          {mentions.map((mention) => (
            <li key={mention.id}>
              <strong>{mention.author || 'Unknown author'}</strong>
              <p>{mention.body}</p>
              <p className="meta">
                {mention.published_at || 'No date'}
                {mention.url ? (
                  <>
                    {' · '}
                    <a href={mention.url} target="_blank" rel="noreferrer">
                      Source
                    </a>
                  </>
                ) : null}
              </p>
              <p className="meta">
                Sentiment: {mention.sentiment_label || 'unscored'}
                {mention.sentiment_score != null ? ` · ${mention.sentiment_score}` : ''}
                {mention.sentiment_topic ? ` · ${mention.sentiment_topic}` : ''}
                {mention.sentiment_provider ? ` · ${mention.sentiment_provider}` : ''}
                {mention.sentiment_corrected ? ' · corrected' : ''}
              </p>
              {canCorrect ? (
                <div className="evidence-actions">
                  <button type="button" onClick={() => correctLabel(mention.id, 'positive')}>
                    Positive
                  </button>
                  <button type="button" onClick={() => correctLabel(mention.id, 'neutral')}>
                    Neutral
                  </button>
                  <button type="button" onClick={() => correctLabel(mention.id, 'negative')}>
                    Negative
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {result && result.total > 0 ? (
        <div className="pager">
          <button
            type="button"
            disabled={loading || page <= 1}
            onClick={() => loadMentions(page - 1)}
          >
            Previous
          </button>
          <span>
            Page {page} of {totalPages}
          </span>
          <button
            type="button"
            disabled={loading || page >= totalPages}
            onClick={() => loadMentions(page + 1)}
          >
            Next
          </button>
        </div>
      ) : null}
    </section>
  )
}

export default MentionsPage
