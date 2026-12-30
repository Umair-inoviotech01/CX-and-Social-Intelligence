import { useEffect, useState } from 'react'
import { apiFetch } from './lib/api'

function LocationNode({ node }) {
  return (
    <li>
      <strong>
        {node.title} · {node.level}
      </strong>
      <p>{node.address || 'No address'}</p>
      <p className="meta">
        {node.phone || 'No phone'}
        {node.verified ? ' · Verified' : ' · Unverified'}
      </p>
      {node.children?.length ? (
        <ul className="location-tree">
          {node.children.map((child) => (
            <LocationNode key={child.id} node={child} />
          ))}
        </ul>
      ) : null}
    </li>
  )
}

function LocationsPage({ orgId, refreshKey }) {
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [tree, setTree] = useState([])
  const [sample, setSample] = useState(false)

  async function loadTree() {
    if (!orgId) {
      return
    }
    setLoading(true)
    setError('')
    try {
      const payload = await apiFetch('/locations/tree', { orgId })
      setTree(payload.tree || [])
      setSample(Boolean(payload.sample))
    } catch (err) {
      setTree([])
      setSample(false)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadTree()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orgId, refreshKey])

  return (
    <section className="card">
      <h2>Location hierarchy</h2>
      {sample ? <p className="sample-label">Sample data</p> : null}
      {loading ? <p>Loading locations…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {!loading && !error && tree.length === 0 ? (
        <p>No locations yet. Run GBP sync to import them.</p>
      ) : null}
      {!loading && tree.length > 0 ? (
        <ul className="location-tree">
          {tree.map((node) => (
            <LocationNode key={node.id} node={node} />
          ))}
        </ul>
      ) : null}
    </section>
  )
}

export default LocationsPage
