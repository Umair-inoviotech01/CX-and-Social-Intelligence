import { useEffect, useState } from 'react'
import EvidenceViewer from './EvidenceViewer'
import { apiFetch, apiUpload } from './lib/api'

const TYPE_LIMITS = {
  image: 'JPEG, PNG, WEBP, or GIF up to 10 MB',
  video: 'MP4, WEBM, or MOV up to 50 MB',
  audio: 'MP3, WAV, M4A, OGG, or WEBM up to 20 MB',
}

function MediaPage({ orgId, role }) {
  const [assets, setAssets] = useState([])
  const [logos, setLogos] = useState([])
  const [selected, setSelected] = useState(null)
  const [mediaType, setMediaType] = useState('image')
  const [file, setFile] = useState(null)
  const [mentionId, setMentionId] = useState('')
  const [logoName, setLogoName] = useState('')
  const [logoFile, setLogoFile] = useState(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [savingLogo, setSavingLogo] = useState(false)
  const [reviewingId, setReviewingId] = useState(null)
  const [error, setError] = useState('')
  const canUpload = role === 'admin' || role === 'manager' || role === 'agent'
  const canReview = canUpload

  async function loadAssets({ quiet = false } = {}) {
    if (!orgId) {
      return []
    }
    if (!quiet) {
      setLoading(true)
    }
    setError('')
    try {
      const payload = await apiFetch('/media', { orgId })
      const rows = payload.assets || []
      setAssets(rows)
      return rows
    } catch (err) {
      setAssets([])
      setError(err.message)
      return []
    } finally {
      if (!quiet) {
        setLoading(false)
      }
    }
  }

  async function loadLogos() {
    if (!orgId) {
      return
    }
    try {
      const payload = await apiFetch('/media/logos', { orgId })
      setLogos(payload.logos || [])
    } catch (err) {
      setLogos([])
      setError(err.message)
    }
  }

  async function refreshUntilSettled() {
    for (let attempt = 0; attempt < 90; attempt += 1) {
      const rows = await loadAssets({ quiet: attempt > 0 })
      const pending = rows.some((asset) => asset.status === 'queued' || asset.status === 'processing')
      if (!pending) {
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 1000))
    }
  }

  async function loadDetail(assetId) {
    setError('')
    try {
      const payload = await apiFetch(`/media/${assetId}`, { orgId })
      setSelected(payload)
    } catch (err) {
      setSelected(null)
      setError(err.message)
    }
  }

  useEffect(() => {
    refreshUntilSettled()
    loadLogos()
    setSelected(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId])

  async function handleUpload(event) {
    event.preventDefault()
    if (!file) {
      setError('Choose a file to upload')
      return
    }
    const body = new FormData()
    body.append('type', mediaType)
    body.append('file', file)
    if (mentionId.trim()) {
      body.append('mention_id', mentionId.trim())
    }
    setSaving(true)
    setError('')
    try {
      const payload = await apiUpload('/media', { orgId, body })
      setFile(null)
      setMentionId('')
      event.target.reset()
      await refreshUntilSettled()
      await loadDetail(payload.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleReview(findingId, reviewStatus) {
    if (!selected) {
      return
    }
    setReviewingId(findingId)
    setError('')
    try {
      await apiFetch(`/media/${selected.id}/findings/${findingId}/review`, {
        orgId,
        method: 'POST',
        body: JSON.stringify({ review_status: reviewStatus }),
      })
      await loadDetail(selected.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setReviewingId(null)
    }
  }

  async function handleLogoUpload(event) {
    event.preventDefault()
    if (!logoFile) {
      setError('Choose a logo image to upload')
      return
    }
    if (!logoName.trim()) {
      setError('Logo name is required')
      return
    }
    const body = new FormData()
    body.append('name', logoName.trim())
    body.append('file', logoFile)
    setSavingLogo(true)
    setError('')
    try {
      await apiUpload('/media/logos', { orgId, body })
      setLogoName('')
      setLogoFile(null)
      event.target.reset()
      await loadLogos()
    } catch (err) {
      setError(err.message)
    } finally {
      setSavingLogo(false)
    }
  }

  return (
    <section className="card">
      <h2>Media assets</h2>
      <p className="meta">Uploads stay in a private bucket. Preview links expire after 60 seconds.</p>

      {canUpload ? (
        <form className="media-form" onSubmit={handleUpload}>
          <label>
            Type
            <select value={mediaType} onChange={(event) => setMediaType(event.target.value)}>
              <option value="image">image</option>
              <option value="video">video</option>
              <option value="audio">audio</option>
            </select>
          </label>
          <label>
            File
            <input
              type="file"
              onChange={(event) => setFile(event.target.files?.[0] || null)}
            />
          </label>
          <label>
            Mention ID (optional)
            <input
              value={mentionId}
              onChange={(event) => setMentionId(event.target.value)}
              placeholder="Link to a mention"
            />
          </label>
          <button type="submit" disabled={saving}>
            {saving ? 'Uploading…' : 'Upload'}
          </button>
          <p className="meta">{TYPE_LIMITS[mediaType]}</p>
        </form>
      ) : null}

      <h3>Reference logos</h3>
      <p className="meta">OpenCV matches these uploaded logos. Google Cloud Vision can replace that detector later.</p>
      {canUpload ? (
        <form className="media-form" onSubmit={handleLogoUpload}>
          <label>
            Name
            <input
              value={logoName}
              onChange={(event) => setLogoName(event.target.value)}
              placeholder="Brand logo"
            />
          </label>
          <label>
            Logo image
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp,image/gif"
              onChange={(event) => setLogoFile(event.target.files?.[0] || null)}
            />
          </label>
          <button type="submit" disabled={savingLogo}>
            {savingLogo ? 'Uploading…' : 'Upload logo'}
          </button>
        </form>
      ) : null}
      {logos.length === 0 ? <p>No reference logos uploaded yet.</p> : null}
      {logos.length > 0 ? (
        <ul className="health-list">
          {logos.map((logo) => (
            <li key={logo.id}>
              <div>
                <strong>{logo.name}</strong>
                <p className="meta">Logo #{logo.id}</p>
              </div>
              {logo.signed_url ? (
                <img className="logo-thumb" src={logo.signed_url} alt={logo.name} />
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {loading ? <p>Loading media…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && assets.length === 0 ? <p>No media uploaded yet.</p> : null}

      {!loading && assets.length > 0 ? (
        <ul className="health-list">
          {assets.map((asset) => (
            <li key={asset.id}>
              <div>
                <strong>
                  #{asset.id} · {asset.type}
                </strong>
                <p className="meta">
                  Status: {asset.status}
                  {asset.error ? ` — ${asset.error}` : ''}
                  {asset.mention_id ? ` · mention ${asset.mention_id}` : ''}
                </p>
              </div>
              <button type="button" onClick={() => loadDetail(asset.id)}>
                Open
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {selected ? (
        <div className="media-detail">
          <h3>
            Asset #{selected.id} · {selected.type}
          </h3>
          <p className="meta">
            Status: {selected.status}
            {selected.error ? ` — ${selected.error}` : ''}
          </p>
          <EvidenceViewer
            asset={selected}
            canReview={canReview}
            reviewingId={reviewingId}
            onReview={handleReview}
          />
        </div>
      ) : null}
    </section>
  )
}

export default MediaPage
