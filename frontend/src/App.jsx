import { useEffect, useState } from 'react'
import ApprovalsPage from './ApprovalsPage'
import GbpSyncBar from './GbpSyncBar'
import ListingsPage from './ListingsPage'
import LocationsPage from './LocationsPage'
import LoginPage from './LoginPage'
import MentionsPage from './MentionsPage'
import MetricsPage from './MetricsPage'
import RanksPage from './RanksPage'
import ReportsPage from './ReportsPage'
import ReviewsPage from './ReviewsPage'
import SyncHealthPage from './SyncHealthPage'
import { apiFetch } from './lib/api'
import { supabase, supabaseConfigured } from './lib/supabase'
import './App.css'

function App() {
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(true)
  const [me, setMe] = useState(null)
  const [orgId, setOrgId] = useState('')
  const [screen, setScreen] = useState('mentions')
  const [gbpRefresh, setGbpRefresh] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!supabase) {
      setLoading(false)
      return undefined
    }

    supabase.auth.getSession().then(({ data }) => {
      setSession(data.session)
      setLoading(false)
    })

    const { data } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
    })

    return () => {
      data.subscription.unsubscribe()
    }
  }, [])

  useEffect(() => {
    if (!session) {
      setMe(null)
      setOrgId('')
      setError('')
      return
    }

    apiFetch('/api/me')
      .then((payload) => {
        setMe(payload)
        const firstOrg = payload.memberships?.[0]?.org_id
        setOrgId(firstOrg ? String(firstOrg) : '')
      })
      .catch((err) => {
        setError(err.message)
      })
  }, [session])

  async function handleLogout() {
    if (supabase) {
      await supabase.auth.signOut()
    }
  }

  const activeMembership = me?.memberships?.find(
    (membership) => String(membership.org_id) === String(orgId),
  )

  if (!supabaseConfigured) {
    return (
      <main className="page">
        <h1>Sentiment Analysis</h1>
        <p className="error">Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY.</p>
      </main>
    )
  }

  if (loading) {
    return (
      <main className="page">
        <p>Loading…</p>
      </main>
    )
  }

  if (!session) {
    return <LoginPage />
  }

  return (
    <main className="page">
      <h1>Sentiment Analysis</h1>
      <p className="lede">Signed in as {session.user.email}</p>

      <section className="card">
        <h2>Organization</h2>
        {me?.memberships?.length ? (
          <label>
            Active organization
            <select value={orgId} onChange={(event) => setOrgId(event.target.value)}>
              {me.memberships.map((membership) => (
                <option key={membership.org_id} value={membership.org_id}>
                  {membership.name} ({membership.role})
                </option>
              ))}
            </select>
          </label>
        ) : (
          <p>No organization membership yet. Run the seed script after signing up.</p>
        )}
        {error ? <p className="error">{error}</p> : null}
      </section>

      {orgId ? (
        <>
          <nav className="tabs">
            <button
              type="button"
              className={screen === 'mentions' ? 'active' : ''}
              onClick={() => setScreen('mentions')}
            >
              Mentions
            </button>
            <button
              type="button"
              className={screen === 'health' ? 'active' : ''}
              onClick={() => setScreen('health')}
            >
              Sync health
            </button>
            <button
              type="button"
              className={screen === 'locations' ? 'active' : ''}
              onClick={() => setScreen('locations')}
            >
              Locations
            </button>
            <button
              type="button"
              className={screen === 'reviews' ? 'active' : ''}
              onClick={() => setScreen('reviews')}
            >
              Reviews
            </button>
            <button
              type="button"
              className={screen === 'metrics' ? 'active' : ''}
              onClick={() => setScreen('metrics')}
            >
              Metrics
            </button>
            <button
              type="button"
              className={screen === 'listings' ? 'active' : ''}
              onClick={() => setScreen('listings')}
            >
              Listings
            </button>
            <button
              type="button"
              className={screen === 'approvals' ? 'active' : ''}
              onClick={() => setScreen('approvals')}
            >
              Approvals
            </button>
            <button
              type="button"
              className={screen === 'ranks' ? 'active' : ''}
              onClick={() => setScreen('ranks')}
            >
              Ranks
            </button>
            <button
              type="button"
              className={screen === 'reports' ? 'active' : ''}
              onClick={() => setScreen('reports')}
            >
              Reports
            </button>
          </nav>
          {screen === 'mentions' ? <MentionsPage orgId={orgId} /> : null}
          {screen === 'health' ? (
            <SyncHealthPage orgId={orgId} role={activeMembership?.role} />
          ) : null}
          {screen === 'locations' ||
          screen === 'reviews' ||
          screen === 'metrics' ||
          screen === 'listings' ||
          screen === 'approvals' ||
          screen === 'ranks' ||
          screen === 'reports' ? (
            <GbpSyncBar
              orgId={orgId}
              role={activeMembership?.role}
              onSynced={() => setGbpRefresh((value) => value + 1)}
            />
          ) : null}
          {screen === 'locations' ? (
            <LocationsPage orgId={orgId} refreshKey={gbpRefresh} />
          ) : null}
          {screen === 'reviews' ? (
            <ReviewsPage
              orgId={orgId}
              role={activeMembership?.role}
              refreshKey={gbpRefresh}
            />
          ) : null}
          {screen === 'metrics' ? (
            <MetricsPage orgId={orgId} refreshKey={gbpRefresh} />
          ) : null}
          {screen === 'listings' ? (
            <ListingsPage
              orgId={orgId}
              role={activeMembership?.role}
              refreshKey={gbpRefresh}
            />
          ) : null}
          {screen === 'approvals' ? (
            <ApprovalsPage
              orgId={orgId}
              role={activeMembership?.role}
              refreshKey={gbpRefresh}
            />
          ) : null}
          {screen === 'ranks' ? (
            <RanksPage
              orgId={orgId}
              role={activeMembership?.role}
              refreshKey={gbpRefresh}
            />
          ) : null}
          {screen === 'reports' ? (
            <ReportsPage orgId={orgId} refreshKey={gbpRefresh} />
          ) : null}
        </>
      ) : null}

      <button type="button" onClick={handleLogout}>
        Log out
      </button>
    </main>
  )
}

export default App
