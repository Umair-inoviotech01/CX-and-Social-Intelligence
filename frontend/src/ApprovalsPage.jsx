import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function formatValue(value) {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  if (typeof value === 'object') {
    return JSON.stringify(value)
  }
  return String(value)
}

function ApprovalsPage({ orgId, role, refreshKey }) {
  const [status, setStatus] = useState('pending')
  const [changes, setChanges] = useState([])
  const [preview, setPreview] = useState(null)
  const [loading, setLoading] = useState(true)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [acting, setActing] = useState('')
  const [error, setError] = useState('')
  const canSubmit = role === 'admin' || role === 'manager' || role === 'agent'
  const canApprove = role === 'admin' || role === 'manager'

  async function loadChanges(nextStatus = status) {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const params = nextStatus ? `?status=${encodeURIComponent(nextStatus)}` : ''
      const payload = await apiFetch(`/listing-changes${params}`, { orgId })
      const rows = payload.changes || []
      setChanges(rows)
    } catch (err) {
      setChanges([])
      setPreview(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function loadPreview(changeId) {
    setPreviewLoading(true)
    setError('')
    try {
      const payload = await apiFetch(`/listing-changes/${changeId}/preview`, { orgId })
      setPreview(payload)
    } catch (err) {
      setPreview(null)
      setError(err.message)
    } finally {
      setPreviewLoading(false)
    }
  }

  useEffect(() => {
    loadChanges(status)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, status, refreshKey])

  async function runAction(changeId, action) {
    setActing(action)
    setError('')
    try {
      await apiFetch(`/listing-changes/${changeId}/${action}`, {
        orgId,
        method: 'POST',
      })
      if (action === 'approve') {
        for (let attempt = 0; attempt < 15; attempt += 1) {
          const payload = await apiFetch(`/listing-changes/${changeId}/preview`, { orgId })
          setPreview(payload)
          const nextStatus = payload.change?.status
          if (nextStatus === 'published' || nextStatus === 'failed') {
            break
          }
          await new Promise((resolve) => setTimeout(resolve, 1000))
        }
      }
      await loadChanges(status)
      if (action !== 'approve') {
        await loadPreview(changeId)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setActing('')
    }
  }

  const current = preview?.change
  const validation = preview?.validation

  return (
    <section className="card">
      <h2>Approval queue</h2>
      <label>
        Status
        <select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">All statuses</option>
          <option value="draft">draft</option>
          <option value="pending">pending</option>
          <option value="approved">approved</option>
          <option value="rejected">rejected</option>
          <option value="published">published</option>
          <option value="failed">failed</option>
        </select>
      </label>

      {loading ? <p>Loading approval queue…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && changes.length === 0 ? (
        <p>No listing changes in this queue.</p>
      ) : null}

      {!loading && changes.length > 0 ? (
        <ul className="mention-list">
          {changes.map((change) => (
            <li key={change.id}>
              <strong>
                #{change.id} · {change.location_title} · {change.status}
              </strong>
              <p className="meta">Mask: {change.mask}</p>
              <button type="button" onClick={() => loadPreview(change.id)}>
                Preview
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {previewLoading ? <p>Loading preview…</p> : null}
      {preview && current ? (
        <div className="preview-panel">
          <h3>
            Preview #{current.id} · {current.status}
          </h3>
          <p className={validation?.valid ? 'meta' : 'error'}>
            {validation?.valid
              ? 'Google values still match the stored old values.'
              : `Google values changed for: ${(validation?.conflicts || []).join(', ')}`}
          </p>
          <div className="compare-table-wrap">
            <table className="compare-table">
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Old</th>
                  <th>New</th>
                  <th>Google now</th>
                </tr>
              </thead>
              <tbody>
                {(validation?.fields || []).map((row) => (
                  <tr key={row.field} className={row.matches_old ? '' : 'mismatch'}>
                    <td>{row.field}</td>
                    <td>{formatValue(row.old)}</td>
                    <td>{formatValue(row.new)}</td>
                    <td>{formatValue(row.google)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="approval-actions">
            {canSubmit && current.status === 'draft' ? (
              <button
                type="button"
                disabled={Boolean(acting)}
                onClick={() => runAction(current.id, 'submit')}
              >
                {acting === 'submit' ? 'Submitting…' : 'Submit for approval'}
              </button>
            ) : null}
            {canApprove && current.status === 'pending' ? (
              <>
                <button
                  type="button"
                  disabled={Boolean(acting) || !validation?.valid}
                  onClick={() => runAction(current.id, 'approve')}
                >
                  {acting === 'approve' ? 'Approving…' : 'Approve'}
                </button>
                <button
                  type="button"
                  disabled={Boolean(acting)}
                  onClick={() => runAction(current.id, 'reject')}
                >
                  {acting === 'reject' ? 'Rejecting…' : 'Reject'}
                </button>
              </>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  )
}

export default ApprovalsPage
