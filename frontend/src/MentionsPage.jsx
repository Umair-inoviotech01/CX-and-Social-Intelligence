import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function MentionsPage({ orgId, role, initialFilters }) {
  const canCorrect = role === 'admin' || role === 'manager' || role === 'agent'
  const [q, setQ] = useState('')
  const [from, setFrom] = useState(initialFilters?.from || '')
  const [to, setTo] = useState(initialFilters?.to || '')
  const [source, setSource] = useState(initialFilters?.source || '')
  const [tagId, setTagId] = useState(initialFilters?.tag_id ? String(initialFilters.tag_id) : '')
  const [itemType, setItemType] = useState('')
  const [logoId, setLogoId] = useState('')
  const [logos, setLogos] = useState([])
  const [logoMatches, setLogoMatches] = useState(null)
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [tags, setTags] = useState([])
  const [mentionTags, setMentionTags] = useState([])
  const [assignTagId, setAssignTagId] = useState({})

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
    if (source) params.set('source', source)
    if (itemType) params.set('type', itemType)
    if (tagId) params.set('tag_id', tagId)
    params.set('page', String(nextPage))

    try {
      const [payload, tagPayload, mentionTagPayload] = await Promise.all([
        apiFetch(`/mentions?${params.toString()}`, { orgId }),
        apiFetch('/tags', { orgId }),
        apiFetch('/mention-tags?include_removed=true', { orgId }),
      ])
      setResult(payload)
      setPage(payload.page)
      setTags(tagPayload.tags || [])
      setMentionTags(mentionTagPayload.mention_tags || [])
    } catch (err) {
      setResult(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function loadLogos() {
    if (!orgId) {
      return
    }
    try {
      const payload = await apiFetch('/media/logos', { orgId })
      setLogos(payload.logos || [])
    } catch {
      setLogos([])
    }
  }

  async function searchLogos() {
    if (!orgId) {
      return
    }
    setError('')
    const params = new URLSearchParams()
    if (logoId) params.set('logo_id', logoId)
    try {
      const payload = await apiFetch(`/media/logo-matches?${params.toString()}`, { orgId })
      setLogoMatches(payload.matches || [])
    } catch (err) {
      setLogoMatches([])
      setError(err.message)
    }
  }

  useEffect(() => {
    setFrom(initialFilters?.from || '')
    setTo(initialFilters?.to || '')
    setSource(initialFilters?.source || '')
    setTagId(initialFilters?.tag_id ? String(initialFilters.tag_id) : '')
    loadMentions(1)
    loadLogos()
    // Reload when the active organization changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, initialFilters])

  function handleSubmit(event) {
    event.preventDefault()
    loadMentions(1)
  }

  function tagsForMention(mentionId) {
    return mentionTags.filter(
      (row) => Number(row.mention_id) === Number(mentionId) && !row.removed,
    )
  }

  async function addMentionTag(mentionId) {
    const tagId = assignTagId[mentionId]
    if (!canCorrect || !tagId) {
      return
    }
    setError('')
    try {
      await apiFetch('/mention-tags', {
        orgId,
        method: 'POST',
        body: JSON.stringify({
          mention_id: Number(mentionId),
          tag_id: Number(tagId),
          source: 'manual',
        }),
      })
      setAssignTagId((current) => ({ ...current, [mentionId]: '' }))
      await loadMentions(page)
    } catch (err) {
      setError(err.message)
    }
  }

  async function removeMentionTag(mentionTagId) {
    if (!canCorrect) {
      return
    }
    setError('')
    try {
      await apiFetch(`/mention-tags/${mentionTagId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ removed: true }),
      })
      await loadMentions(page)
    } catch (err) {
      setError(err.message)
    }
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
      {mentions.some((mention) => mention.sentiment_provider === 'mock') ? (
        <p className="sample-label">Mock sentiment</p>
      ) : null}
      {tagId ? <p className="meta">Filtered by tag {tagId}.</p> : null}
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
        <label>
          Source
          <select value={source} onChange={(event) => setSource(event.target.value)}>
            <option value="">All sources</option>
            <option value="youtube">YouTube</option>
            <option value="hackernews">Hacker News</option>
            <option value="stackexchange">Stack Exchange</option>
            <option value="rss">RSS</option>
            <option value="web">Web</option>
            <option value="reddit">Reddit</option>
            <option value="csv">CSV</option>
          </select>
        </label>
        <label>
          Type
          <select value={itemType} onChange={(event) => setItemType(event.target.value)}>
            <option value="">All types</option>
            <option value="post">Post</option>
            <option value="comment">Comment</option>
            <option value="feedback">Feedback</option>
            <option value="blog">Blog</option>
          </select>
        </label>
        <button type="submit" disabled={!orgId || loading}>
          Search
        </button>
      </form>
      <p className="meta">
        Search covers mention text, image text, and transcripts. Stack Exchange items keep the
        original post link and author name under CC BY-SA.
      </p>
      <form
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault()
          searchLogos()
        }}
      >
        <label>
          Logo
          <select value={logoId} onChange={(event) => setLogoId(event.target.value)}>
            <option value="">All uploaded logos</option>
            {logos.map((logo) => (
              <option key={logo.id} value={logo.id}>
                {logo.name}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={!orgId}>
          Logo search
        </button>
      </form>
      {logoMatches ? (
        logoMatches.length === 0 ? (
          <p>No logo matches in collected media.</p>
        ) : (
          <ul className="mention-list">
            {logoMatches.map((match) => (
              <li key={match.id}>
                <strong>{match.logo_name || 'Logo match'}</strong>
                <p>{match.body || 'Linked media'}</p>
                <p className="meta">
                  {match.source || 'media'}
                  {match.mention_id ? ` · mention ${match.mention_id}` : ''}
                  {match.url ? (
                    <>
                      {' · '}
                      <a href={match.url} target="_blank" rel="noreferrer">
                        Source
                      </a>
                    </>
                  ) : null}
                </p>
              </li>
            ))}
          </ul>
        )
      ) : null}

      {loading ? <p>Loading mentions…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && mentions.length === 0 ? (
        <p>No mentions found.</p>
      ) : null}
      {!loading && mentions.length > 0 ? (
        <ul className="mention-list">
          {mentions.map((mention) => (
            <li key={mention.id}>
              <strong>
                {mention.author_url ? (
                  <a href={mention.author_url} target="_blank" rel="noreferrer">
                    {mention.author || 'Unknown author'}
                  </a>
                ) : (
                  mention.author || 'Unknown author'
                )}
              </strong>
              <p>{mention.body}</p>
              <p className="meta">
                {mention.source || 'source'}
                {mention.item_type ? ` · ${mention.item_type}` : ''}
                {' · '}
                {mention.published_at || 'No date'}
                {mention.url ? (
                  <>
                    {' · '}
                    <a href={mention.url} target="_blank" rel="noreferrer">
                      {mention.source === 'stackexchange' ? 'Stack Exchange post' : 'Source'}
                    </a>
                  </>
                ) : null}
              </p>
              {mention.source === 'stackexchange' ? (
                <p className="meta">
                  Content from Stack Exchange, licensed under CC BY-SA. Author:{' '}
                  {mention.author_url ? (
                    <a href={mention.author_url} target="_blank" rel="noreferrer">
                      {mention.author || 'unknown'}
                    </a>
                  ) : (
                    mention.author || 'unknown'
                  )}
                  .
                </p>
              ) : null}
              <p className="meta">
                Sentiment: {mention.sentiment_label || 'unscored'}
                {mention.sentiment_score != null ? ` · ${mention.sentiment_score}` : ''}
                {mention.sentiment_topic ? ` · ${mention.sentiment_topic}` : ''}
                {mention.sentiment_provider ? ` · ${mention.sentiment_provider}` : ''}
                {mention.sentiment_corrected ? ' · corrected' : ''}
              </p>
              <p className="meta">
                Tags:{' '}
                {tagsForMention(mention.id).length === 0
                  ? 'none'
                  : tagsForMention(mention.id)
                      .map((row) => row.tag_name)
                      .join(', ')}
              </p>
              {tagsForMention(mention.id).length > 0 ? (
                <div className="evidence-actions">
                  {tagsForMention(mention.id).map((row) =>
                    canCorrect ? (
                      <button
                        key={row.id}
                        type="button"
                        onClick={() => removeMentionTag(row.id)}
                      >
                        Remove {row.tag_name}
                      </button>
                    ) : (
                      <span key={row.id}>{row.tag_name}</span>
                    ),
                  )}
                </div>
              ) : null}
              {canCorrect ? (
                <div className="evidence-actions">
                  <select
                    value={assignTagId[mention.id] || ''}
                    onChange={(event) =>
                      setAssignTagId((current) => ({
                        ...current,
                        [mention.id]: event.target.value,
                      }))
                    }
                  >
                    <option value="">Add a tag</option>
                    {tags.map((tag) => (
                      <option key={tag.id} value={tag.id}>
                        {tag.name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => addMentionTag(mention.id)}
                    disabled={!assignTagId[mention.id]}
                  >
                    Add tag
                  </button>
                </div>
              ) : null}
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
