import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'
import { flattenTree, locationOptionLabel } from './lib/hierarchy'

function RanksPage({ orgId, role, refreshKey }) {
  const [locations, setLocations] = useState([])
  const [locationId, setLocationId] = useState('')
  const [keyword, setKeyword] = useState('')
  const [csvText, setCsvText] = useState('keyword,lat,lng,rank,date\n')
  const [keywords, setKeywords] = useState([])
  const [results, setResults] = useState([])
  const [sample, setSample] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [checking, setChecking] = useState(false)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')
  const canEdit = role === 'admin' || role === 'manager' || role === 'agent'

  async function loadLocations() {
    const payload = await apiFetch('/locations/tree', { orgId })
    const rows = flattenTree(payload.tree || [])
    setLocations(rows)
    return rows
  }

  async function loadRanks(nextLocationId = locationId) {
    const params = nextLocationId ? `?location=${encodeURIComponent(nextLocationId)}` : ''
    const [keywordPayload, rankPayload] = await Promise.all([
      apiFetch(`/rank-keywords${params}`, { orgId }),
      apiFetch(`/ranks${params}`, { orgId }),
    ])
    setKeywords(keywordPayload.keywords || [])
    setResults(rankPayload.results || [])
    setSample(Boolean(rankPayload.sample))
  }

  async function loadAll() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const rows = await loadLocations()
      const nextLocationId = locationId || (rows[0] ? String(rows[0].id) : '')
      if (!locationId && nextLocationId) {
        setLocationId(nextLocationId)
      }
      await loadRanks(nextLocationId)
    } catch (err) {
      setKeywords([])
      setResults([])
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  async function handleLocationChange(nextLocationId) {
    setLocationId(nextLocationId)
    setLoading(true)
    setError('')
    try {
      await loadRanks(nextLocationId)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function handleAddKeyword(event) {
    event.preventDefault()
    if (!locationId) {
      setError('Select a location')
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/rank-keywords', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ location_id: Number(locationId), keyword }),
      })
      setKeyword('')
      await loadRanks(locationId)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleCheck() {
    if (!locationId) {
      setError('Select a location')
      return
    }
    setChecking(true)
    setError('')
    try {
      const payload = await apiFetch('/ranks/check', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ location_id: Number(locationId) }),
      })
      setResults(payload.results || [])
      setSample(Boolean(payload.sample))
      await loadRanks(locationId)
    } catch (err) {
      setError(err.message)
    } finally {
      setChecking(false)
    }
  }

  async function handleImport(event) {
    event.preventDefault()
    if (!locationId) {
      setError('Select a location')
      return
    }
    setImporting(true)
    setError('')
    try {
      await apiFetch('/ranks/import', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ location_id: Number(locationId), csv: csvText }),
      })
      await loadRanks(locationId)
    } catch (err) {
      setError(err.message)
    } finally {
      setImporting(false)
    }
  }

  async function handleFile(event) {
    const file = event.target.files?.[0]
    if (!file) {
      return
    }
    const text = await file.text()
    setCsvText(text)
  }

  return (
    <section className="card">
      <h2>Geo rank tracking</h2>
      {sample ? <p className="sample-label">Sample data</p> : null}
      <label>
        Location
        <select
          value={locationId}
          onChange={(event) => handleLocationChange(event.target.value)}
        >
          <option value="">All locations</option>
          {locations.map((location) => (
            <option key={location.id} value={location.id}>
              {locationOptionLabel(location)}
            </option>
          ))}
        </select>
      </label>

      {canEdit ? (
        <>
          <form className="rank-form" onSubmit={handleAddKeyword}>
            <label>
              Keyword
              <input
                value={keyword}
                onChange={(event) => setKeyword(event.target.value)}
                placeholder="coffee near me"
              />
            </label>
            <button type="submit" disabled={saving}>
              {saving ? 'Saving…' : 'Add keyword'}
            </button>
          </form>
          <button type="button" onClick={handleCheck} disabled={checking || !locationId}>
            {checking ? 'Checking…' : 'Run sample rank check'}
          </button>
          <form className="rank-import" onSubmit={handleImport}>
            <label>
              CSV import (keyword, lat, lng, rank, date)
              <input type="file" accept=".csv,text/csv" onChange={handleFile} />
            </label>
            <textarea
              rows={5}
              value={csvText}
              onChange={(event) => setCsvText(event.target.value)}
            />
            <button type="submit" disabled={importing || !locationId}>
              {importing ? 'Importing…' : 'Import CSV'}
            </button>
          </form>
        </>
      ) : null}

      {loading ? <p>Loading ranks…</p> : null}
      {error ? <p className="error">{error}</p> : null}

      <h3>Keywords</h3>
      {!loading && keywords.length === 0 ? <p>No keywords yet.</p> : null}
      {keywords.length > 0 ? (
        <ul className="mention-list">
          {keywords.map((item) => (
            <li key={item.id}>
              <strong>{item.keyword}</strong>
              <p className="meta">
                {item.location_title} · {item.level}
              </p>
            </li>
          ))}
        </ul>
      ) : null}

      <h3>Rank results</h3>
      {!loading && !error && results.length === 0 ? <p>No rank results yet.</p> : null}
      {results.length > 0 ? (
        <div className="compare-table-wrap">
          <table className="compare-table">
            <thead>
              <tr>
                <th>Location</th>
                <th>Keyword</th>
                <th>Lat</th>
                <th>Lng</th>
                <th>Rank</th>
                <th>Date</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {results.map((row) => (
                <tr key={row.id}>
                  <td>{row.location_title}</td>
                  <td>{row.keyword}</td>
                  <td>{row.lat}</td>
                  <td>{row.lng}</td>
                  <td>{row.rank}</td>
                  <td>{row.checked_at}</td>
                  <td>{row.source === 'mock' ? 'sample' : row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  )
}

export default RanksPage
