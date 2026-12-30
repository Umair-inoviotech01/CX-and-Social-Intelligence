import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

const EMPTY_MASTER = {
  title: '',
  address: '',
  phone: '',
  website: '',
  hours: '{}',
  category: '',
  description: '',
  lat: '',
  lng: '',
}

function formatValue(value) {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  if (typeof value === 'object') {
    return JSON.stringify(value)
  }
  return String(value)
}

function masterToForm(master) {
  return {
    title: master?.title || '',
    address: master?.address || '',
    phone: master?.phone || '',
    website: master?.website || '',
    hours: JSON.stringify(master?.hours || {}, null, 2),
    category: master?.category || '',
    description: master?.description || '',
    lat: master?.lat ?? '',
    lng: master?.lng ?? '',
  }
}

function ListingsPage({ orgId, role, refreshKey }) {
  const [listings, setListings] = useState([])
  const [locationId, setLocationId] = useState('')
  const [comparison, setComparison] = useState(null)
  const [form, setForm] = useState(EMPTY_MASTER)
  const [selected, setSelected] = useState({})
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [creating, setCreating] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [draft, setDraft] = useState(null)
  const canEdit = role === 'admin' || role === 'manager' || role === 'agent'

  async function loadListings() {
    const payload = await apiFetch('/listings', { orgId })
    const rows = payload.listings || []
    setListings(rows)
    return rows
  }

  async function loadComparison(nextLocationId) {
    if (!nextLocationId) {
      setComparison(null)
      return
    }
    const payload = await apiFetch(`/listings/${nextLocationId}`, { orgId })
    setComparison(payload)
    setForm(masterToForm(payload.master))
    setSelected({})
    setDraft(null)
  }

  async function loadAll(preferredLocationId) {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const rows = await loadListings()
      const nextId = preferredLocationId || locationId || (rows[0] ? String(rows[0].location_id) : '')
      setLocationId(nextId)
      await loadComparison(nextId)
    } catch (err) {
      setListings([])
      setComparison(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  function updateField(name, value) {
    setForm((current) => ({ ...current, [name]: value }))
  }

  async function handleSave(event) {
    event.preventDefault()
    if (!locationId) {
      return
    }
    let hours
    try {
      hours = JSON.parse(form.hours || '{}')
    } catch {
      setError('Hours must be valid JSON')
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch(`/listings/${locationId}/master`, {
        orgId,
        method: 'PUT',
        body: JSON.stringify({
          title: form.title,
          address: form.address || null,
          phone: form.phone || null,
          website: form.website || null,
          hours,
          category: form.category || null,
          description: form.description || null,
          lat: form.lat === '' ? null : Number(form.lat),
          lng: form.lng === '' ? null : Number(form.lng),
        }),
      })
      await loadAll(locationId)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleSubmitDraft() {
    if (!draft?.id) {
      return
    }
    setSubmitting(true)
    setError('')
    try {
      const payload = await apiFetch(`/listing-changes/${draft.id}/submit`, {
        orgId,
        method: 'POST',
      })
      setDraft(payload)
    } catch (err) {
      setError(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function handleCreateDraft() {
    const fields = Object.entries(selected)
      .filter(([, checked]) => checked)
      .map(([field]) => field)
    if (fields.length === 0) {
      setError('Select at least one field')
      return
    }
    setCreating(true)
    setError('')
    try {
      const payload = await apiFetch(`/listings/${locationId}/changes`, {
        orgId,
        method: 'POST',
        body: JSON.stringify({ fields }),
      })
      setDraft(payload)
    } catch (err) {
      setError(err.message)
    } finally {
      setCreating(false)
    }
  }

  const fields = comparison?.fields || []
  const recommendations = comparison?.recommendations || []

  return (
    <section className="card">
      <h2>Listing comparison</h2>
      {loading ? <p>Loading listings…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && listings.length === 0 ? (
        <p>No listings yet. Run GBP sync to import Google locations.</p>
      ) : null}

      {!loading && listings.length > 0 ? (
        <>
          <label>
            Location
            <select
              value={locationId}
              onChange={(event) => {
                const nextId = event.target.value
                setLocationId(nextId)
                setLoading(true)
                setError('')
                loadComparison(nextId)
                  .catch((err) => {
                    setComparison(null)
                    setError(err.message)
                  })
                  .finally(() => setLoading(false))
              }}
            >
              {listings.map((listing) => (
                <option key={listing.location_id} value={listing.location_id}>
                  {listing.title} ({listing.recommendation_count} recommendations)
                </option>
              ))}
            </select>
          </label>

          {canEdit ? (
            <form className="listing-editor" onSubmit={handleSave}>
              <h3>Master listing editor</h3>
              <label>
                Title
                <input
                  value={form.title}
                  onChange={(event) => updateField('title', event.target.value)}
                  required
                />
              </label>
              <label>
                Address
                <input
                  value={form.address}
                  onChange={(event) => updateField('address', event.target.value)}
                />
              </label>
              <label>
                Phone
                <input
                  value={form.phone}
                  onChange={(event) => updateField('phone', event.target.value)}
                />
              </label>
              <label>
                Website
                <input
                  value={form.website}
                  onChange={(event) => updateField('website', event.target.value)}
                />
              </label>
              <label>
                Category
                <input
                  value={form.category}
                  onChange={(event) => updateField('category', event.target.value)}
                />
              </label>
              <label>
                Description
                <textarea
                  rows={3}
                  value={form.description}
                  onChange={(event) => updateField('description', event.target.value)}
                />
              </label>
              <label>
                Hours JSON
                <textarea
                  rows={4}
                  value={form.hours}
                  onChange={(event) => updateField('hours', event.target.value)}
                />
              </label>
              <div className="listing-coords">
                <label>
                  Latitude
                  <input
                    value={form.lat}
                    onChange={(event) => updateField('lat', event.target.value)}
                  />
                </label>
                <label>
                  Longitude
                  <input
                    value={form.lng}
                    onChange={(event) => updateField('lng', event.target.value)}
                  />
                </label>
              </div>
              <button type="submit" disabled={saving}>
                {saving ? 'Saving…' : 'Save master listing'}
              </button>
            </form>
          ) : null}

          {comparison ? (
            <>
              <h3>Master vs Google</h3>
              <div className="compare-table-wrap">
                <table className="compare-table">
                  <thead>
                    <tr>
                      <th>Use</th>
                      <th>Field</th>
                      <th>Master</th>
                      <th>Google</th>
                      <th>Match</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fields.map((row) => (
                      <tr key={row.field} className={row.match ? '' : 'mismatch'}>
                        <td>
                          <input
                            type="checkbox"
                            checked={Boolean(selected[row.field])}
                            disabled={!canEdit}
                            onChange={(event) =>
                              setSelected((current) => ({
                                ...current,
                                [row.field]: event.target.checked,
                              }))
                            }
                          />
                        </td>
                        <td>{row.field}</td>
                        <td>{formatValue(row.master)}</td>
                        <td>{formatValue(row.google)}</td>
                        <td>{row.match ? 'Yes' : 'No'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <h3>Recommendations</h3>
              {recommendations.length === 0 ? (
                <p>No recommendations for this listing.</p>
              ) : (
                <ul className="mention-list">
                  {recommendations.map((item) => (
                    <li key={`${item.field}-${item.code}`}>
                      <strong>
                        {item.code} · {item.field}
                      </strong>
                      <p>{item.message}</p>
                    </li>
                  ))}
                </ul>
              )}

              {canEdit ? (
                <button type="button" onClick={handleCreateDraft} disabled={creating}>
                  {creating ? 'Creating draft…' : 'Create draft change'}
                </button>
              ) : null}
              {draft ? (
                <p className="meta">
                  Change #{draft.id} is {draft.status}
                  {draft.mask ? ` for ${draft.mask}` : ''}.
                </p>
              ) : null}
              {canEdit && draft?.status === 'draft' ? (
                <button type="button" onClick={handleSubmitDraft} disabled={submitting}>
                  {submitting ? 'Submitting…' : 'Submit for approval'}
                </button>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
    </section>
  )
}

export default ListingsPage
