import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'
import { flattenTree, locationOptionLabel } from './lib/hierarchy'

function ReviewsPage({ orgId, role, refreshKey }) {
  const [locations, setLocations] = useState([])
  const [location, setLocation] = useState('')
  const [rating, setRating] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [drafts, setDrafts] = useState({})
  const [replyingId, setReplyingId] = useState(null)
  const [sample, setSample] = useState(false)
  const canReply = role === 'admin' || role === 'manager' || role === 'agent'

  async function loadLocations() {
    const payload = await apiFetch('/locations/tree', { orgId })
    setLocations(flattenTree(payload.tree || []))
  }

  async function loadReviews(nextPage = page) {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    const params = new URLSearchParams()
    if (location) params.set('location', location)
    if (rating) params.set('rating', rating)
    if (status) params.set('status', status)
    params.set('page', String(nextPage))
    try {
      const payload = await apiFetch(`/reviews?${params.toString()}`, { orgId })
      setResult(payload)
      setPage(payload.page)
      setSample(Boolean(payload.sample))
    } catch (err) {
      setResult(null)
      setSample(false)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!orgId) {
      return
    }
    loadLocations().catch((err) => setError(err.message))
    loadReviews(1)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  async function handleReply(reviewId) {
    const text = (drafts[reviewId] || '').trim()
    if (!text) {
      setError('Reply text is required')
      return
    }
    setReplyingId(reviewId)
    setError('')
    try {
      await apiFetch(`/reviews/${reviewId}/reply`, {
        orgId,
        method: 'POST',
        body: JSON.stringify({ text }),
      })
      setDrafts((current) => ({ ...current, [reviewId]: '' }))
      await loadReviews(page)
    } catch (err) {
      setError(err.message)
    } finally {
      setReplyingId(null)
    }
  }

  const reviews = result?.reviews || []
  const totalPages = result ? Math.max(1, Math.ceil(result.total / result.page_size)) : 1

  return (
    <section className="card">
      <h2>Review inbox</h2>
      {sample ? <p className="sample-label">Sample data</p> : null}
      <form
        className="search-form"
        onSubmit={(event) => {
          event.preventDefault()
          loadReviews(1)
        }}
      >
        <label>
          Hierarchy
          <select value={location} onChange={(event) => setLocation(event.target.value)}>
            <option value="">All locations</option>
            {locations.map((item) => (
              <option key={item.id} value={item.id}>
                {locationOptionLabel(item)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Rating
          <select value={rating} onChange={(event) => setRating(event.target.value)}>
            <option value="">All ratings</option>
            {[1, 2, 3, 4, 5].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label>
          Status
          <select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All statuses</option>
            <option value="new">new</option>
            <option value="replied">replied</option>
          </select>
        </label>
        <button type="submit" disabled={loading}>
          Filter
        </button>
      </form>

      {loading ? <p>Loading reviews…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && reviews.length === 0 ? <p>No reviews found.</p> : null}

      {!loading && reviews.length > 0 ? (
        <ul className="mention-list">
          {reviews.map((review) => (
            <li key={review.id}>
              <strong>
                {review.author || 'Unknown'} · {review.rating} stars
              </strong>
              <p>{review.comment || 'No comment'}</p>
              <p className="meta">
                Status: {review.status}
                {review.reply_state ? ` · Reply ${review.reply_state}` : ' · No reply yet'}
              </p>
              {review.reply_text ? <p>{review.reply_text}</p> : null}
              {canReply ? (
                <div className="reply-box">
                  <textarea
                    value={drafts[review.id] || ''}
                    onChange={(event) =>
                      setDrafts((current) => ({
                        ...current,
                        [review.id]: event.target.value,
                      }))
                    }
                    placeholder="Write a reply"
                    rows={3}
                  />
                  <button
                    type="button"
                    onClick={() => handleReply(review.id)}
                    disabled={replyingId === review.id}
                  >
                    {replyingId === review.id ? 'Sending…' : 'Send reply'}
                  </button>
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {result && result.total > 0 ? (
        <div className="pager">
          <button
            type="button"
            disabled={loading || page <= 1}
            onClick={() => loadReviews(page - 1)}
          >
            Previous
          </button>
          <span>
            Page {page} of {totalPages}
          </span>
          <button
            type="button"
            disabled={loading || page >= totalPages}
            onClick={() => loadReviews(page + 1)}
          >
            Next
          </button>
        </div>
      ) : null}
    </section>
  )
}

export default ReviewsPage
