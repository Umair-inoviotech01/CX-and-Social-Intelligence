import { useEffect, useState } from 'react'
import AlertsPage from './AlertsPage'
import ApprovalsPage from './ApprovalsPage'
import ComparePage from './ComparePage'
import GbpSyncBar from './GbpSyncBar'
import ListingsPage from './ListingsPage'
import LocationsPage from './LocationsPage'
import LoginPage from './LoginPage'
import MediaPage from './MediaPage'
import ListeningPage from './ListeningPage'
import MentionsPage from './MentionsPage'
import MetricsPage from './MetricsPage'
import RanksPage from './RanksPage'
import ReportsPage from './ReportsPage'
import ReviewsPage from './ReviewsPage'
import SyncHealthPage from './SyncHealthPage'
import TagsPage from './TagsPage'
import ThemesPage from './ThemesPage'
import TrendsPage from './TrendsPage'
import { apiFetch } from './lib/api'
import { supabase, supabaseConfigured } from './lib/supabase'
import './App.css'

const NAV_GROUPS = [
  {
    label: 'Overview',
    items: [
      { id: 'mentions', label: 'Mentions', hint: 'Search collected mentions' },
      { id: 'listening', label: 'Listening', hint: 'Boolean query builder' },
      { id: 'tags', label: 'Tags', hint: 'Tag manager and sample tags' },
      { id: 'themes', label: 'Themes', hint: 'Extracted themes and examples' },
      { id: 'compare', label: 'Compare', hint: 'Cohort volume, voice, and themes' },
      { id: 'trends', label: 'Trends', hint: 'Volume and sentiment charts' },
      { id: 'alerts', label: 'Alerts', hint: 'Rules, alerts, and reputation' },
      { id: 'media', label: 'Media', hint: 'Upload and review assets' },
      { id: 'health', label: 'Sync health', hint: 'Source sync status' },
    ],
  },
  {
    label: 'GBP Monitor',
    items: [
      { id: 'locations', label: 'Locations', hint: 'Brand, region, and store tree' },
      { id: 'reviews', label: 'Reviews', hint: 'Inbox and replies' },
      { id: 'metrics', label: 'Metrics', hint: 'Daily performance' },
    ],
  },
  {
    label: 'Listings',
    items: [
      { id: 'listings', label: 'Listings', hint: 'Compare and edit master data' },
      { id: 'approvals', label: 'Approvals', hint: 'Review listing changes' },
    ],
  },
  {
    label: 'Local SEO',
    items: [
      { id: 'ranks', label: 'Ranks', hint: 'Keyword and geo ranks' },
      { id: 'reports', label: 'Reports', hint: 'Node totals and CSV export' },
    ],
  },
]

const GBP_SCREENS = new Set([
  'locations',
  'reviews',
  'metrics',
  'listings',
  'approvals',
  'ranks',
  'reports',
])

function findNavItem(screen) {
  for (const group of NAV_GROUPS) {
    const item = group.items.find((entry) => entry.id === screen)
    if (item) {
      return { ...item, group: group.label }
    }
  }
  return NAV_GROUPS[0].items[0]
}

function App() {
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(true)
  const [me, setMe] = useState(null)
  const [orgId, setOrgId] = useState('')
  const [screen, setScreen] = useState('locations')
  const [gbpRefresh, setGbpRefresh] = useState(0)
  const [error, setError] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [unreadAlerts, setUnreadAlerts] = useState(0)
  const [mentionFilters, setMentionFilters] = useState(null)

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

  useEffect(() => {
    if (!orgId) {
      setUnreadAlerts(0)
      return
    }
    apiFetch('/alerts', { orgId })
      .then((payload) => {
        setUnreadAlerts(payload.unread || 0)
      })
      .catch(() => {
        setUnreadAlerts(0)
      })
  }, [orgId, screen])

  async function handleLogout() {
    if (supabase) {
      await supabase.auth.signOut()
    }
  }

  function openScreen(nextScreen) {
    if (nextScreen !== 'mentions') {
      setMentionFilters(null)
    }
    setScreen(nextScreen)
    setSidebarOpen(false)
  }

  function openMentions(filters) {
    setMentionFilters(filters || null)
    setScreen('mentions')
    setSidebarOpen(false)
  }

  const activeMembership = me?.memberships?.find(
    (membership) => String(membership.org_id) === String(orgId),
  )
  const currentNav = findNavItem(screen)

  if (!supabaseConfigured) {
    return (
      <main className="auth-shell">
        <section className="auth-card">
          <h1>Sentiment Analysis</h1>
          <p className="error">Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY.</p>
        </section>
      </main>
    )
  }

  if (loading) {
    return (
      <main className="auth-shell">
        <p>Loading…</p>
      </main>
    )
  }

  if (!session) {
    return <LoginPage />
  }

  return (
    <div className={`app-shell${sidebarOpen ? ' sidebar-open' : ''}`}>
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">SA</span>
          <div>
            <strong>Sentiment Analysis</strong>
            <p>GBP and local SEO</p>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Main">
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="nav-group">
              <p className="nav-group-label">{group.label}</p>
              {group.items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={screen === item.id ? 'nav-item active' : 'nav-item'}
                  onClick={() => openScreen(item.id)}
                >
                  <span>
                    {item.label}
                    {item.id === 'alerts' && unreadAlerts > 0 ? ` (${unreadAlerts})` : ''}
                  </span>
                  <small>{item.hint}</small>
                </button>
              ))}
            </div>
          ))}
        </nav>
      </aside>

      {sidebarOpen ? (
        <button
          type="button"
          className="sidebar-backdrop"
          aria-label="Close menu"
          onClick={() => setSidebarOpen(false)}
        />
      ) : null}

      <div className="app-main">
        <header className="navbar">
          <div className="navbar-left">
            <button
              type="button"
              className="menu-button"
              onClick={() => setSidebarOpen((open) => !open)}
            >
              Menu
            </button>
            <div>
              <p className="navbar-kicker">{currentNav.group}</p>
              <h1>{currentNav.label}</h1>
            </div>
          </div>

          <div className="navbar-right">
            {me?.memberships?.length ? (
              <label className="org-picker">
                Organization
                <select value={orgId} onChange={(event) => setOrgId(event.target.value)}>
                  {me.memberships.map((membership) => (
                    <option key={membership.org_id} value={membership.org_id}>
                      {membership.name} ({membership.role})
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
            <div className="user-chip">
              <span>{session.user.email}</span>
              <small>{activeMembership?.role || 'member'}</small>
            </div>
            <button type="button" className="ghost-button" onClick={handleLogout}>
              Log out
            </button>
          </div>
        </header>

        <main className="content">
          {!me?.memberships?.length ? (
            <section className="card">
              <h2>Organization</h2>
              <p>No organization membership yet. Run the seed script after signing up.</p>
            </section>
          ) : null}
          {error ? <p className="error banner">{error}</p> : null}

          {orgId ? (
            <>
              {screen === 'mentions' ? (
                <MentionsPage
                  orgId={orgId}
                  role={activeMembership?.role}
                  initialFilters={mentionFilters}
                />
              ) : null}
              {screen === 'listening' ? (
                <ListeningPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {screen === 'tags' ? (
                <TagsPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {screen === 'themes' ? (
                <ThemesPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {screen === 'compare' ? (
                <ComparePage orgId={orgId} onOpenMentions={openMentions} />
              ) : null}
              {screen === 'trends' ? <TrendsPage orgId={orgId} /> : null}
              {screen === 'alerts' ? (
                <AlertsPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {screen === 'media' ? (
                <MediaPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {screen === 'health' ? (
                <SyncHealthPage orgId={orgId} role={activeMembership?.role} />
              ) : null}
              {GBP_SCREENS.has(screen) ? (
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
        </main>
      </div>
    </div>
  )
}

export default App
