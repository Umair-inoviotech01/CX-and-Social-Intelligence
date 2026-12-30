import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'
import { supabase } from './lib/supabase'

function formatNumber(value) {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  return String(value)
}

function ReportsPage({ orgId, refreshKey }) {
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [reports, setReports] = useState([])
  const [sample, setSample] = useState(false)
  const [loading, setLoading] = useState(true)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')

  function queryString() {
    const params = new URLSearchParams()
    if (from) params.set('from', from)
    if (to) params.set('to', to)
    const text = params.toString()
    return text ? `?${text}` : ''
  }

  async function loadReports() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch(`/reports${queryString()}`, { orgId })
      setReports(payload.reports || [])
      setSample(Boolean(payload.sample))
    } catch (err) {
      setReports([])
      setSample(false)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadReports()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  async function handleExport() {
    setExporting(true)
    setError('')
    try {
      const { data } = await supabase.auth.getSession()
      const token = data.session?.access_token
      if (!token) {
        throw new Error('You must be signed in')
      }
      const response = await fetch(`/reports.csv${queryString()}`, {
        headers: {
          Authorization: `Bearer ${token}`,
          'X-Org-Id': String(orgId),
        },
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(payload.detail || `Request failed (${response.status})`)
      }
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'location-reports.csv'
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.message)
    } finally {
      setExporting(false)
    }
  }

  return (
    <section className="card">
      <h2>Location reports</h2>
      {sample ? <p className="sample-label">Sample data</p> : null}
      <form
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault()
          loadReports()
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
        <button type="submit" disabled={loading}>
          Apply
        </button>
      </form>
      <button type="button" onClick={handleExport} disabled={exporting || loading}>
        {exporting ? 'Exporting…' : 'Export CSV'}
      </button>

      {loading ? <p>Loading reports…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && reports.length === 0 ? (
        <p>No report rows yet. Run GBP sync to import locations.</p>
      ) : null}

      {!loading && reports.length > 0 ? (
        <div className="compare-table-wrap">
          <table className="compare-table">
            <thead>
              <tr>
                <th>Location</th>
                <th>Level</th>
                <th>Rating</th>
                <th>Reviews</th>
                <th>Reply rate</th>
                <th>Impressions</th>
                <th>Calls</th>
                <th>Clicks</th>
                <th>Avg rank</th>
              </tr>
            </thead>
            <tbody>
              {reports.map((row) => (
                <tr key={row.location_id}>
                  <td>{row.title}</td>
                  <td>{row.level}</td>
                  <td>{formatNumber(row.rating)}</td>
                  <td>{row.review_count}</td>
                  <td>{formatNumber(row.reply_rate)}</td>
                  <td>{formatNumber(row.impressions)}</td>
                  <td>{formatNumber(row.calls)}</td>
                  <td>{formatNumber(row.website_clicks)}</td>
                  <td>{formatNumber(row.average_rank)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  )
}

export default ReportsPage
