import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function formatShare(value) {
  return `${Math.round(Number(value || 0) * 1000) / 10}%`
}

function AlertsPage({ orgId, role }) {
  const canManage = role === 'admin' || role === 'manager' || role === 'agent'
  const [alerts, setAlerts] = useState([])
  const [rules, setRules] = useState([])
  const [queries, setQueries] = useState([])
  const [reputation, setReputation] = useState(null)
  const [unread, setUnread] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [name, setName] = useState('')
  const [kind, setKind] = useState('new_matches')
  const [queryId, setQueryId] = useState('')
  const [threshold, setThreshold] = useState('')
  const [minCount, setMinCount] = useState('5')
  const [saving, setSaving] = useState(false)
  const [evaluating, setEvaluating] = useState(false)

  async function loadPage() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const [alertPayload, rulePayload, reputationPayload, queryPayload] = await Promise.all([
        apiFetch('/alerts', { orgId }),
        apiFetch('/alert-rules', { orgId }),
        apiFetch('/sentiment/reputation', { orgId }),
        apiFetch('/listening-queries', { orgId }),
      ])
      setAlerts(alertPayload.alerts || [])
      setUnread(alertPayload.unread || 0)
      setRules(rulePayload.rules || [])
      setReputation(reputationPayload)
      setQueries(queryPayload.queries || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadPage()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  async function handleCreate(event) {
    event.preventDefault()
    if (!canManage) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/alert-rules', {
        orgId,
        method: 'POST',
        body: JSON.stringify({
          name,
          kind,
          query_id: queryId ? Number(queryId) : null,
          threshold: threshold === '' ? null : Number(threshold),
          min_count: Number(minCount || 1),
        }),
      })
      setName('')
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleEvaluate() {
    setEvaluating(true)
    setError('')
    try {
      await apiFetch('/alerts/evaluate', { orgId, method: 'POST' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setEvaluating(false)
    }
  }

  async function markRead(alertId) {
    setError('')
    try {
      await apiFetch(`/alerts/${alertId}/read`, { orgId, method: 'POST' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    }
  }

  const formula = reputation?.formula || {}

  return (
    <>
      <section className="card">
        <h2>Reputation summary</h2>
        {loading ? <p>Loading reputation…</p> : null}
        {reputation ? (
          <>
            <div className="reputation-shares">
              <p>
                Positive {reputation.positive} · {formatShare(reputation.positive_share)}
              </p>
              <p>
                Neutral {reputation.neutral} · {formatShare(reputation.neutral_share)}
              </p>
              <p>
                Negative {reputation.negative} · {formatShare(reputation.negative_share)}
              </p>
            </div>
            <div className="sentiment-stack" aria-hidden="true">
              <span className="sentiment-positive" style={{ flex: reputation.positive || 0 }} />
              <span className="sentiment-neutral" style={{ flex: reputation.neutral || 0 }} />
              <span className="sentiment-negative" style={{ flex: reputation.negative || 0 }} />
            </div>
            <p className="meta">Scored mentions: {reputation.scored}</p>
            <p className="formula">positive share = {formula.positive_share}</p>
            <p className="formula">neutral share = {formula.neutral_share}</p>
            <p className="formula">negative share = {formula.negative_share}</p>
          </>
        ) : null}
      </section>

      <section className="card">
        <h2>In-app alerts</h2>
        <p className="meta">{unread} unread</p>
        {canManage ? (
          <button type="button" onClick={handleEvaluate} disabled={evaluating || loading}>
            {evaluating ? 'Evaluating…' : 'Evaluate rules'}
          </button>
        ) : null}
        {error ? <p className="error">{error}</p> : null}
        {loading ? <p>Loading alerts…</p> : null}
        {!loading && alerts.length === 0 ? <p>No alerts yet.</p> : null}
        {alerts.length > 0 ? (
          <ul className="mention-list">
            {alerts.map((alert) => (
              <li key={alert.id}>
                <strong>{alert.title}</strong>
                <p>{alert.body}</p>
                <p className="meta">
                  {alert.rule_name} · {alert.kind} · {alert.created_at}
                  {alert.read_at ? ' · read' : ' · unread'}
                </p>
                {!alert.read_at ? (
                  <button type="button" onClick={() => markRead(alert.id)}>
                    Mark read
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <section className="card">
        <h2>Alert rules</h2>
        {canManage ? (
          <form className="query-builder" onSubmit={handleCreate}>
            <label>
              Name
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="Coffee volume spike"
              />
            </label>
            <label>
              Kind
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                <option value="new_matches">New matches</option>
                <option value="volume_spike">Volume spike</option>
                <option value="negative_share">Negative share</option>
              </select>
            </label>
            <label>
              Query
              <select value={queryId} onChange={(event) => setQueryId(event.target.value)}>
                <option value="">All mentions</option>
                {queries.map((query) => (
                  <option key={query.id} value={query.id}>
                    {query.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Threshold
              <input
                type="number"
                step="0.01"
                min="0"
                value={threshold}
                onChange={(event) => setThreshold(event.target.value)}
                placeholder={kind === 'negative_share' ? '0.3' : '1'}
              />
            </label>
            <label>
              Minimum count
              <input
                type="number"
                min="1"
                value={minCount}
                onChange={(event) => setMinCount(event.target.value)}
              />
            </label>
            <button type="submit" disabled={saving || !name.trim()}>
              {saving ? 'Saving…' : 'Save rule'}
            </button>
          </form>
        ) : null}
        {rules.length === 0 && !loading ? <p>No alert rules yet.</p> : null}
        {rules.length > 0 ? (
          <ul className="health-list">
            {rules.map((rule) => (
              <li key={rule.id}>
                <div>
                  <strong>{rule.name}</strong>
                  <p className="meta">
                    {rule.kind}
                    {rule.query_name ? ` · ${rule.query_name}` : ''}
                    {rule.threshold != null ? ` · threshold ${rule.threshold}` : ''}
                    {` · min ${rule.min_count}`}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </>
  )
}

export default AlertsPage
