import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function ThemesPage({ orgId, role }) {
  const canEdit = role === 'admin' || role === 'manager' || role === 'agent'
  const [themes, setThemes] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [renameId, setRenameId] = useState(null)
  const [renameValue, setRenameValue] = useState('')

  async function loadPage() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/themes', { orgId })
      setThemes(payload.themes || [])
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

  async function extractThemes() {
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/themes/extract', { orgId, method: 'POST' })
      for (let attempt = 0; attempt < 8; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1500))
        const payload = await apiFetch('/themes', { orgId })
        if ((payload.themes || []).length > 0) {
          break
        }
      }
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function approveTheme(themeId) {
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch(`/themes/${themeId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ status: 'approved' }),
      })
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function saveRename(event) {
    event.preventDefault()
    if (!canEdit || !renameId) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch(`/themes/${renameId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ name: renameValue }),
      })
      setRenameId(null)
      setRenameValue('')
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="card">
      <h2>Themes</h2>
      <p className="meta">
        Themes are extracted from mention text. Similar names are merged. Approve or rename
        a theme, then review the real example mentions assigned to it.
      </p>
      {canEdit ? (
        <button type="button" onClick={extractThemes} disabled={!orgId || saving}>
          Extract themes
        </button>
      ) : null}
      {error ? <p className="error">{error}</p> : null}
      {loading ? <p>Loading themes…</p> : null}
      {!loading && themes.length === 0 ? <p>No themes yet.</p> : null}
      <ul className="mention-list">
        {themes.map((theme) => (
          <li key={theme.id}>
            <strong>{theme.name}</strong>
            <p className="meta">
              {theme.status} · {theme.provider} · {theme.mention_count || 0} mentions
              {theme.renamed ? ' · renamed' : ''}
            </p>
            {canEdit ? (
              <div className="evidence-actions">
                {theme.status !== 'approved' ? (
                  <button
                    type="button"
                    onClick={() => approveTheme(theme.id)}
                    disabled={saving}
                  >
                    Approve {theme.name}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => {
                    setRenameId(theme.id)
                    setRenameValue(theme.name)
                  }}
                  disabled={saving}
                >
                  Rename {theme.name}
                </button>
              </div>
            ) : null}
            {renameId === theme.id ? (
              <form className="search-form" onSubmit={saveRename}>
                <label>
                  New name
                  <input
                    value={renameValue}
                    onChange={(event) => setRenameValue(event.target.value)}
                  />
                </label>
                <button type="submit" disabled={saving || !renameValue.trim()}>
                  Save name
                </button>
              </form>
            ) : null}
            <p className="meta">Example mentions</p>
            {(theme.example_mentions || []).length === 0 ? (
              <p className="meta">No example mentions yet.</p>
            ) : (
              <ul className="mention-list">
                {theme.example_mentions.map((mention) => (
                  <li key={mention.id}>
                    <p>{mention.body || 'No text'}</p>
                    <p className="meta">
                      {mention.author || 'unknown'} · {mention.source || 'source'}
                      {mention.published_at ? ` · ${mention.published_at}` : ''}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

export default ThemesPage
