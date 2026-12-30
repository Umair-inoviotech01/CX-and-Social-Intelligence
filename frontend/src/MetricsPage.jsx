import { useEffect, useMemo, useState } from 'react'
import { apiFetch } from './lib/api'

function MetricsPage({ orgId, refreshKey }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [metricName, setMetricName] = useState('impressions')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [metrics, setMetrics] = useState([])

  async function loadMetrics() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (from) params.set('from', from)
    if (to) params.set('to', to)
    try {
      const payload = await apiFetch(`/metrics?${params.toString()}`, { orgId })
      setMetrics(payload.metrics || [])
    } catch (err) {
      setMetrics([])
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadMetrics()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  const chartRows = useMemo(() => {
    const totals = new Map()
    for (const row of metrics) {
      if (row.metric !== metricName) {
        continue
      }
      const key = String(row.date)
      totals.set(key, (totals.get(key) || 0) + Number(row.value || 0))
    }
    return [...totals.entries()]
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([date, value]) => ({ date, value }))
  }, [metrics, metricName])

  const maxValue = Math.max(1, ...chartRows.map((row) => row.value))

  return (
    <section className="card">
      <h2>Metrics</h2>
      <p className="sample-label">Sample data</p>
      <form
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault()
          loadMetrics()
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
          Metric
          <select value={metricName} onChange={(event) => setMetricName(event.target.value)}>
            <option value="impressions">impressions</option>
            <option value="calls">calls</option>
            <option value="website_clicks">website_clicks</option>
          </select>
        </label>
        <button type="submit" disabled={loading}>
          Apply
        </button>
      </form>

      {loading ? <p>Loading metrics…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && chartRows.length === 0 ? (
        <p>No metrics in this date range.</p>
      ) : null}

      {!loading && chartRows.length > 0 ? (
        <div className="chart" role="img" aria-label={`${metricName} by date`}>
          {chartRows.map((row) => (
            <div key={row.date} className="chart-row">
              <span className="chart-label">{row.date}</span>
              <span className="chart-bar-wrap">
                <span
                  className="chart-bar"
                  style={{ width: `${(row.value / maxValue) * 100}%` }}
                />
              </span>
              <span className="chart-value">{row.value}</span>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  )
}

export default MetricsPage
