import { useEffect, useMemo, useState } from 'react'
import { apiFetch } from './lib/api'
import { supabase } from './lib/supabase'

const KIND_OPTIONS = [
  { id: 'brand', label: 'Brand' },
  { id: 'competitor', label: 'Competitor' },
  { id: 'product', label: 'Product' },
  { id: 'location', label: 'Location' },
  { id: 'source', label: 'Source' },
  { id: 'date_range', label: 'Date range' },
]

const TABS = [
  { id: 'competitive', label: 'Competitive', hint: 'Brand and competitor tags' },
  { id: 'consumer', label: 'Consumer', hint: 'Conversation sources' },
  { id: 'product', label: 'Product', hint: 'Product tags' },
  { id: 'location', label: 'Location', hint: 'Location tags' },
  { id: 'custom', label: 'Custom', hint: 'Mix any cohort kinds' },
]

const SOURCE_LABELS = {
  youtube: 'YouTube',
  hackernews: 'Hacker News',
  stackexchange: 'Stack Exchange',
  rss: 'RSS',
  web: 'Web',
  reddit: 'Reddit',
  csv: 'CSV',
}

function emptyCohort(kind = 'brand') {
  return { kind, tag_id: '', source: '', from: '', to: '' }
}

function formatShare(value) {
  return `${Math.round(Number(value || 0) * 1000) / 10}%`
}

function tabCohorts(tab, options) {
  if (tab === 'competitive') {
    const brand = ((options.tags || {}).brand || [])[0]
    const competitor = ((options.tags || {}).competitor || [])[0]
    return [
      { ...emptyCohort('brand'), tag_id: brand ? String(brand.id) : '' },
      { ...emptyCohort('competitor'), tag_id: competitor ? String(competitor.id) : '' },
    ]
  }
  if (tab === 'consumer') {
    const sources = options.sources || []
    return [
      { ...emptyCohort('source'), source: sources[0] || '' },
      { ...emptyCohort('source'), source: sources[1] || sources[0] || '' },
    ]
  }
  if (tab === 'product') {
    const products = (options.tags || {}).product || []
    return [
      { ...emptyCohort('product'), tag_id: products[0] ? String(products[0].id) : '' },
      { ...emptyCohort('product'), tag_id: products[1] ? String(products[1].id) : '' },
    ]
  }
  if (tab === 'location') {
    const locations = (options.tags || {}).location || []
    return [
      { ...emptyCohort('location'), tag_id: locations[0] ? String(locations[0].id) : '' },
      { ...emptyCohort('location'), tag_id: locations[1] ? String(locations[1].id) : '' },
    ]
  }
  return [emptyCohort('brand'), emptyCohort('competitor')]
}

function allowedKinds(tab) {
  if (tab === 'competitive') {
    return KIND_OPTIONS.filter((option) => option.id === 'brand' || option.id === 'competitor')
  }
  if (tab === 'consumer') {
    return KIND_OPTIONS.filter((option) => option.id === 'source')
  }
  if (tab === 'product') {
    return KIND_OPTIONS.filter((option) => option.id === 'product')
  }
  if (tab === 'location') {
    return KIND_OPTIONS.filter((option) => option.id === 'location')
  }
  return KIND_OPTIONS
}

function ComparePage({ orgId, onOpenMentions }) {
  const [tab, setTab] = useState('competitive')
  const [options, setOptions] = useState({ tags: {}, sources: [] })
  const [cohorts, setCohorts] = useState([emptyCohort('brand'), emptyCohort('competitor')])
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')

  const kinds = useMemo(() => allowedKinds(tab), [tab])

  async function loadOptions() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/cohorts/options', { orgId })
      setOptions(payload)
      setCohorts(tabCohorts(tab, payload))
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadOptions()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  function changeTab(nextTab) {
    setTab(nextTab)
    setResult(null)
    setError('')
    setCohorts(tabCohorts(nextTab, options))
  }

  function updateCohort(index, patch) {
    setCohorts((current) =>
      current.map((cohort, cohortIndex) =>
        cohortIndex === index ? { ...cohort, ...patch } : cohort,
      ),
    )
  }

  function cohortPayload(cohort) {
    const dates = { from: from || cohort.from || null, to: to || cohort.to || null }
    if (cohort.kind === 'source') {
      return {
        kind: 'source',
        source: cohort.source,
        label: SOURCE_LABELS[cohort.source] || cohort.source,
        ...dates,
      }
    }
    if (cohort.kind === 'date_range') {
      return { kind: 'date_range', from: cohort.from || from || null, to: cohort.to || to || null }
    }
    return { kind: cohort.kind, tag_id: Number(cohort.tag_id), ...dates }
  }

  function compareBody() {
    return { cohorts: cohorts.map(cohortPayload) }
  }

  async function runCompare(event) {
    event.preventDefault()
    if (!orgId) {
      return
    }
    if (cohorts.some((cohort) => cohort.kind === 'date_range' && !cohort.from && !cohort.to && !from && !to)) {
      setError('Each date range cohort needs a from date, a to date, or both.')
      return
    }
    setSaving(true)
    setError('')
    try {
      const payload = await apiFetch('/cohorts/compare', {
        orgId,
        method: 'POST',
        body: JSON.stringify(compareBody()),
      })
      setResult(payload)
    } catch (err) {
      setResult(null)
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function exportCsv() {
    if (!orgId || !result) {
      return
    }
    setExporting(true)
    setError('')
    try {
      const { data } = await supabase.auth.getSession()
      const token = data.session?.access_token
      if (!token) {
        throw new Error('You must be signed in')
      }
      const response = await fetch('/cohorts/compare.csv', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
          'X-Org-Id': String(orgId),
        },
        body: JSON.stringify(compareBody()),
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(payload.detail || `Request failed (${response.status})`)
      }
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'cohort-compare.csv'
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message)
    } finally {
      setExporting(false)
    }
  }

  const sampleOnScreen =
    Boolean(options.sample) ||
    Boolean(result?.sample) ||
    cohorts.some((cohort) => {
      const tags = (options.tags || {})[cohort.kind] || []
      const tag = tags.find((item) => String(item.id) === String(cohort.tag_id))
      return Boolean(tag && String(tag.name).startsWith('Sample '))
    })

  return (
    <section className="card">
      <h2>Compare cohorts</h2>
      {sampleOnScreen ? <p className="sample-label">Sample data</p> : null}
      {options.mock_sentiment || result?.mock_sentiment ? (
        <p className="sample-label">Mock sentiment</p>
      ) : null}
      <p className="meta">
        Compare 2 to 4 cohorts by brand, competitor, product, location, source, or date range.
        Share of voice is cohort volume divided by the combined volume of the selected cohorts.
        Sample size is the mention count. Results below 30 mentions are flagged.
      </p>
      <div className="compare-tabs" role="tablist" aria-label="Comparison tabs">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className={tab === item.id ? 'compare-tab active' : 'compare-tab'}
            onClick={() => changeTab(item.id)}
          >
            {item.label}
            <small>{item.hint}</small>
          </button>
        ))}
      </div>
      {loading ? <p>Loading cohort options…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      <form onSubmit={runCompare}>
        <div className="search-form">
          <label>
            From
            <input type="date" value={from} onChange={(event) => setFrom(event.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} onChange={(event) => setTo(event.target.value)} />
          </label>
        </div>
        <div className="compare-grid">
          {cohorts.map((cohort, index) => (
            <fieldset key={`cohort-${index}`} className="compare-slot">
              <legend>Cohort {index + 1}</legend>
              <label>
                Type
                <select
                  value={cohort.kind}
                  onChange={(event) =>
                    updateCohort(index, { ...emptyCohort(event.target.value), kind: event.target.value })
                  }
                >
                  {kinds.map((option) => (
                    <option key={option.id} value={option.id}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              {cohort.kind === 'source' ? (
                <label>
                  Source
                  <select
                    value={cohort.source}
                    onChange={(event) => updateCohort(index, { source: event.target.value })}
                    required
                  >
                    <option value="">Choose a source</option>
                    {(options.sources || []).map((source) => (
                      <option key={source} value={source}>
                        {SOURCE_LABELS[source] || source}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {cohort.kind === 'date_range' ? (
                <>
                  <label>
                    From
                    <input
                      type="date"
                      value={cohort.from}
                      onChange={(event) => updateCohort(index, { from: event.target.value })}
                    />
                  </label>
                  <label>
                    To
                    <input
                      type="date"
                      value={cohort.to}
                      onChange={(event) => updateCohort(index, { to: event.target.value })}
                    />
                  </label>
                </>
              ) : null}
              {cohort.kind !== 'source' && cohort.kind !== 'date_range' ? (
                <label>
                  Tag
                  <select
                    value={cohort.tag_id}
                    onChange={(event) => updateCohort(index, { tag_id: event.target.value })}
                    required
                  >
                    <option value="">Choose a tag</option>
                    {(
                      tab === 'competitive'
                        ? [
                            ...((options.tags || {}).brand || []),
                            ...((options.tags || {}).competitor || []),
                          ].filter((tag) => tag.type === cohort.kind)
                        : ((options.tags || {})[cohort.kind] || [])
                    ).map((tag) => (
                      <option key={tag.id} value={tag.id}>
                        {tag.name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              {cohorts.length > 2 ? (
                <button
                  type="button"
                  onClick={() =>
                    setCohorts((current) => current.filter((_, cohortIndex) => cohortIndex !== index))
                  }
                >
                  Remove cohort {index + 1}
                </button>
              ) : null}
            </fieldset>
          ))}
        </div>
        <div className="evidence-actions">
          {cohorts.length < 4 ? (
            <button
              type="button"
              onClick={() =>
                setCohorts((current) => [
                  ...current,
                  emptyCohort(kinds[0]?.id || 'source'),
                ])
              }
            >
              Add cohort
            </button>
          ) : null}
          <button type="submit" disabled={!orgId || saving}>
            Compare
          </button>
          <button type="button" onClick={exportCsv} disabled={!result || exporting}>
            {exporting ? 'Exporting…' : 'Export CSV'}
          </button>
        </div>
      </form>
      {result ? (
        <div className="compare-results">
          {result.sample ? <p className="sample-label">Sample data</p> : null}
          {result.mock_sentiment ? <p className="sample-label">Mock sentiment</p> : null}
          {(result.warnings || []).map((warning) => (
            <p key={warning} className="status-warn">
              {warning}
            </p>
          ))}
          <p className="meta">
            Combined volume {result.compared_volume || 0}. {result.share_of_voice_formula}.
          </p>
          <div className="compare-grid">
            {(result.cohorts || []).map((cohort) => (
              <article key={`${cohort.kind}-${cohort.label}`} className="compare-slot">
                <h3>{cohort.label}</h3>
                <p className="meta">
                  {cohort.kind} · sample size {cohort.sample_size}
                </p>
                {cohort.sample ? <p className="sample-label">Sample data</p> : null}
                {(cohort.warnings || []).map((warning) => (
                  <p key={warning} className="status-warn">
                    {warning}
                  </p>
                ))}
                <p>Volume {cohort.volume}</p>
                <p>Share of voice {formatShare(cohort.share_of_voice)}</p>
                <p className="meta">
                  positive {cohort.positive || 0} ({formatShare(cohort.positive_share)}) · neutral{' '}
                  {cohort.neutral || 0} ({formatShare(cohort.neutral_share)}) · negative{' '}
                  {cohort.negative || 0} ({formatShare(cohort.negative_share)})
                </p>
                <div className="sentiment-stack" aria-hidden="true">
                  <span className="sentiment-positive" style={{ flex: Number(cohort.positive || 0) }} />
                  <span className="sentiment-neutral" style={{ flex: Number(cohort.neutral || 0) }} />
                  <span className="sentiment-negative" style={{ flex: Number(cohort.negative || 0) }} />
                </div>
                <p className="meta">Top themes</p>
                {(cohort.top_themes || []).length === 0 ? (
                  <p className="meta">No themes in this cohort.</p>
                ) : (
                  <ul className="mention-list">
                    {cohort.top_themes.map((theme) => (
                      <li key={theme.id}>
                        {theme.name} · {theme.mention_count}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="meta">Source mentions</p>
                {(cohort.source_mentions || []).length === 0 ? (
                  <p className="meta">No source mentions in this cohort.</p>
                ) : (
                  <ul className="mention-list">
                    {cohort.source_mentions.map((mention) => (
                      <li key={mention.id}>
                        <p>{mention.body}</p>
                        <p className="meta">
                          {mention.source || 'source'}
                          {mention.url ? (
                            <>
                              {' · '}
                              <a href={mention.url} target="_blank" rel="noreferrer">
                                Source mention
                              </a>
                            </>
                          ) : null}
                          {mention.sentiment_provider === 'mock' ? ' · Mock sentiment' : ''}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
                {onOpenMentions ? (
                  <button
                    type="button"
                    onClick={() => onOpenMentions(cohort.mentions_filter || {})}
                  >
                    View mentions
                  </button>
                ) : null}
              </article>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  )
}

export default ComparePage
