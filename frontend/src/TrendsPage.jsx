import { useEffect, useMemo, useState } from 'react'
import { apiFetch } from './lib/api'

function BarChart({ rows, labelKey, valueKey, ariaLabel }) {
  const maxValue = Math.max(1, ...rows.map((row) => Number(row[valueKey] || 0)))
  if (rows.length === 0) {
    return <p>No rows in this view.</p>
  }
  return (
    <div className="chart" role="img" aria-label={ariaLabel}>
      {rows.map((row) => (
        <div key={String(row[labelKey])} className="chart-row">
          <span className="chart-label">{row[labelKey]}</span>
          <span className="chart-bar-wrap">
            <span
              className="chart-bar"
              style={{ width: `${(Number(row[valueKey] || 0) / maxValue) * 100}%` }}
            />
          </span>
          <span className="chart-value">{row[valueKey]}</span>
        </div>
      ))}
    </div>
  )
}

function SentimentChart({ rows, labelKey }) {
  if (rows.length === 0) {
    return <p>No sentiment rows in this view.</p>
  }
  return (
    <ul className="mention-list">
      {rows.map((row) => (
        <li key={String(row[labelKey])}>
          <strong>{row[labelKey]}</strong>
          <p className="meta">
            positive {row.positive || 0} · neutral {row.neutral || 0} · negative {row.negative || 0}
          </p>
          <div className="sentiment-stack" aria-hidden="true">
            <span className="sentiment-positive" style={{ flex: Number(row.positive || 0) }} />
            <span className="sentiment-neutral" style={{ flex: Number(row.neutral || 0) }} />
            <span className="sentiment-negative" style={{ flex: Number(row.negative || 0) }} />
          </div>
        </li>
      ))}
    </ul>
  )
}

function TrendsPage({ orgId }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [sourceId, setSourceId] = useState('')
  const [queryId, setQueryId] = useState('')
  const [itemType, setItemType] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  async function loadTrends() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (from) params.set('from', from)
    if (to) params.set('to', to)
    if (sourceId) params.set('source_id', sourceId)
    if (queryId) params.set('query_id', queryId)
    if (itemType) params.set('type', itemType)
    try {
      const payload = await apiFetch(`/sentiment/trends?${params.toString()}`, { orgId })
      setData(payload)
    } catch (err) {
      setData(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadTrends()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  const dayRows = useMemo(
    () =>
      (data?.by_day || []).map((row) => ({
        ...row,
        day: String(row.day).slice(0, 10),
      })),
    [data],
  )

  return (
    <section className="card">
      <h2>Volume and sentiment trends</h2>
      <form
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault()
          loadTrends()
        }}
      >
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
          <select value={sourceId} onChange={(event) => setSourceId(event.target.value)}>
            <option value="">All sources</option>
            {(data?.sources || []).map((source) => (
              <option key={source.id} value={source.id}>
                {source.type} · {source.query}
              </option>
            ))}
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
        <label>
          Query
          <select value={queryId} onChange={(event) => setQueryId(event.target.value)}>
            <option value="">All queries</option>
            {(data?.queries || []).map((query) => (
              <option key={query.id} value={query.id}>
                {query.name}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={loading}>
          Apply
        </button>
      </form>

      {loading ? <p>Loading trends…</p> : null}
      {error ? <p className="error">{error}</p> : null}

      {!loading && data ? (
        <>
          <h3>Volume by day</h3>
          <BarChart rows={dayRows} labelKey="day" valueKey="volume" ariaLabel="Mention volume by day" />
          <h3>Sentiment by day</h3>
          <SentimentChart rows={dayRows} labelKey="day" />
          <h3>By source</h3>
          <BarChart
            rows={(data.by_source || []).map((row) => ({
              ...row,
              label: `${row.source_type} · ${row.source_query}`,
            }))}
            labelKey="label"
            valueKey="volume"
            ariaLabel="Mention volume by source"
          />
          <SentimentChart
            rows={(data.by_source || []).map((row) => ({
              ...row,
              label: `${row.source_type} · ${row.source_query}`,
            }))}
            labelKey="label"
          />
          <h3>By query</h3>
          <BarChart rows={data.by_query || []} labelKey="name" valueKey="volume" ariaLabel="Match volume by query" />
          <SentimentChart rows={data.by_query || []} labelKey="name" />
        </>
      ) : null}
    </section>
  )
}

export default TrendsPage
