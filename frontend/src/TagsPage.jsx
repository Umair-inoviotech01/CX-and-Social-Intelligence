import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

const TAG_TYPES = ['brand', 'competitor', 'product', 'location', 'theme', 'cohort']

function TagsPage({ orgId, role }) {
  const canEdit = role === 'admin' || role === 'manager' || role === 'agent'
  const canDelete = role === 'admin' || role === 'manager'
  const [tags, setTags] = useState([])
  const [mentionTags, setMentionTags] = useState([])
  const [sample, setSample] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [name, setName] = useState('')
  const [tagType, setTagType] = useState('brand')
  const [ruleTagId, setRuleTagId] = useState('')
  const [keywords, setKeywords] = useState('')
  const [mentionId, setMentionId] = useState('')
  const [assignTagId, setAssignTagId] = useState('')
  const [saving, setSaving] = useState(false)
  const [editingTagId, setEditingTagId] = useState(null)
  const [editName, setEditName] = useState('')
  const [editType, setEditType] = useState('brand')
  const [editingRuleId, setEditingRuleId] = useState(null)
  const [editKeywords, setEditKeywords] = useState('')

  async function loadPage() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const [tagPayload, mentionPayload] = await Promise.all([
        apiFetch('/tags', { orgId }),
        apiFetch('/mention-tags', { orgId }),
      ])
      setTags(tagPayload.tags || [])
      setSample(Boolean(tagPayload.sample))
      setMentionTags(mentionPayload.mention_tags || [])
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

  async function handleCreateTag(event) {
    event.preventDefault()
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/tags', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ name, type: tagType }),
      })
      setName('')
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleCreateRule(event) {
    event.preventDefault()
    if (!canEdit || !ruleTagId) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/tag-rules', {
        orgId,
        method: 'POST',
        body: JSON.stringify({ tag_id: Number(ruleTagId), keywords }),
      })
      setKeywords('')
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function handleAssign(event) {
    event.preventDefault()
    if (!canEdit || !mentionId || !assignTagId) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/mention-tags', {
        orgId,
        method: 'POST',
        body: JSON.stringify({
          mention_id: Number(mentionId),
          tag_id: Number(assignTagId),
          source: 'manual',
        }),
      })
      setMentionId('')
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function applyRules() {
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/tags/apply-rules', { orgId, method: 'POST' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function seedSamples() {
    if (!canDelete) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch('/tags/seed-samples', { orgId, method: 'POST' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  function startEditTag(tag) {
    setEditingTagId(tag.id)
    setEditName(tag.name)
    setEditType(tag.type)
  }

  async function saveTag(tagId) {
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch(`/tags/${tagId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ name: editName, type: editType }),
      })
      setEditingTagId(null)
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  function startEditRule(rule) {
    setEditingRuleId(rule.id)
    setEditKeywords(rule.keywords)
  }

  async function saveRule(ruleId) {
    if (!canEdit) {
      return
    }
    setSaving(true)
    setError('')
    try {
      await apiFetch(`/tag-rules/${ruleId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ keywords: editKeywords }),
      })
      setEditingRuleId(null)
      await loadPage()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  async function deleteTag(tagId) {
    if (!canDelete) {
      return
    }
    setError('')
    try {
      await apiFetch(`/tags/${tagId}`, { orgId, method: 'DELETE' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    }
  }

  async function deleteRule(ruleId) {
    if (!canDelete) {
      return
    }
    setError('')
    try {
      await apiFetch(`/tag-rules/${ruleId}`, { orgId, method: 'DELETE' })
      await loadPage()
    } catch (err) {
      setError(err.message)
    }
  }

  async function setRemoved(mentionTagId, removed) {
    if (!canEdit) {
      return
    }
    setError('')
    try {
      await apiFetch(`/mention-tags/${mentionTagId}`, {
        orgId,
        method: 'PATCH',
        body: JSON.stringify({ removed }),
      })
      await loadPage()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <section className="card">
      <h2>Tag manager</h2>
      <p className="meta">
        Tags group mentions by brand, competitor, product, location, theme, or cohort.
        Sample tags are labelled Sample and are not live brand data.
      </p>
      {sample ? <p className="sample-label">Sample tags</p> : null}
      {canDelete ? (
        <button type="button" onClick={seedSamples} disabled={!orgId || saving}>
          Load sample tags
        </button>
      ) : null}
      {canEdit ? (
        <button type="button" onClick={applyRules} disabled={!orgId || saving}>
          Apply tag rules
        </button>
      ) : null}

      {canEdit ? (
        <form className="search-form" onSubmit={handleCreateTag}>
          <label>
            Name
            <input value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <label>
            Type
            <select value={tagType} onChange={(event) => setTagType(event.target.value)}>
              {TAG_TYPES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" disabled={saving || !name.trim()}>
            Add tag
          </button>
        </form>
      ) : null}

      {canEdit ? (
        <form className="search-form" onSubmit={handleCreateRule}>
          <label>
            Tag
            <select value={ruleTagId} onChange={(event) => setRuleTagId(event.target.value)}>
              <option value="">Choose a tag</option>
              {tags.map((tag) => (
                <option key={tag.id} value={tag.id}>
                  {tag.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Keywords
            <input
              value={keywords}
              onChange={(event) => setKeywords(event.target.value)}
              placeholder="ubl, united bank"
            />
          </label>
          <button type="submit" disabled={saving || !ruleTagId || !keywords.trim()}>
            Add rule
          </button>
        </form>
      ) : null}

      {canEdit ? (
        <form className="search-form" onSubmit={handleAssign}>
          <label>
            Mention ID
            <input
              value={mentionId}
              onChange={(event) => setMentionId(event.target.value)}
              placeholder="123"
            />
          </label>
          <label>
            Tag
            <select
              value={assignTagId}
              onChange={(event) => setAssignTagId(event.target.value)}
            >
              <option value="">Choose a tag</option>
              {tags.map((tag) => (
                <option key={tag.id} value={tag.id}>
                  {tag.name}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" disabled={saving || !mentionId || !assignTagId}>
            Assign tag
          </button>
        </form>
      ) : null}

      {loading ? <p>Loading tags…</p> : null}
      {error ? <p className="error">{error}</p> : null}

      {!loading && tags.length === 0 ? <p>No tags yet.</p> : null}
      {tags.length > 0 ? (
        <ul className="health-list">
          {tags.map((tag) => (
            <li key={tag.id}>
              <div>
                {editingTagId === tag.id ? (
                  <div className="search-form">
                    <label>
                      Name
                      <input
                        value={editName}
                        onChange={(event) => setEditName(event.target.value)}
                      />
                    </label>
                    <label>
                      Type
                      <select
                        value={editType}
                        onChange={(event) => setEditType(event.target.value)}
                      >
                        {TAG_TYPES.map((value) => (
                          <option key={value} value={value}>
                            {value}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="button"
                      onClick={() => saveTag(tag.id)}
                      disabled={saving || !editName.trim()}
                    >
                      Save tag
                    </button>
                    <button type="button" onClick={() => setEditingTagId(null)}>
                      Cancel
                    </button>
                  </div>
                ) : (
                  <>
                    <strong>
                      {tag.name}
                      {tag.sample ? ' · sample' : ''}
                    </strong>
                    <p className="meta">{tag.type}</p>
                  </>
                )}
                {(tag.rules || []).map((rule) => (
                  <p key={rule.id} className="meta">
                    {editingRuleId === rule.id ? (
                      <>
                        <input
                          value={editKeywords}
                          onChange={(event) => setEditKeywords(event.target.value)}
                        />
                        <button
                          type="button"
                          onClick={() => saveRule(rule.id)}
                          disabled={saving || !editKeywords.trim()}
                        >
                          Save rule
                        </button>
                        <button type="button" onClick={() => setEditingRuleId(null)}>
                          Cancel
                        </button>
                      </>
                    ) : (
                      <>
                        Keywords: {rule.keywords}
                        {canEdit ? (
                          <>
                            {' '}
                            <button type="button" onClick={() => startEditRule(rule)}>
                              Edit rule
                            </button>
                          </>
                        ) : null}
                        {canDelete ? (
                          <>
                            {' '}
                            <button type="button" onClick={() => deleteRule(rule.id)}>
                              Delete rule
                            </button>
                          </>
                        ) : null}
                      </>
                    )}
                  </p>
                ))}
              </div>
              <div>
                {canEdit && editingTagId !== tag.id ? (
                  <button type="button" onClick={() => startEditTag(tag)}>
                    Edit
                  </button>
                ) : null}
                {canDelete ? (
                  <button type="button" onClick={() => deleteTag(tag.id)}>
                    Delete
                  </button>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      <h3>Mention tags</h3>
      {!loading && mentionTags.length === 0 ? <p>No mention tags yet.</p> : null}
      {mentionTags.length > 0 ? (
        <ul className="health-list">
          {mentionTags.map((row) => (
            <li key={row.id}>
              <div>
                <strong>
                  {row.tag_name} · mention {row.mention_id}
                </strong>
                <p className="meta">
                  {row.tag_type} · {row.source}
                  {row.removed ? ' · removed' : ''}
                </p>
              </div>
              {canEdit ? (
                <button
                  type="button"
                  onClick={() => setRemoved(row.id, !row.removed)}
                >
                  {row.removed ? 'Restore' : 'Remove'}
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}

export default TagsPage
