import { useEffect, useState } from 'react'
import { supabaseConfigured } from './lib/supabase'
import './App.css'

function App() {
  const [health, setHealth] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false

    fetch('/health')
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`Health check failed (${response.status})`)
        }
        return response.json()
      })
      .then((payload) => {
        if (!cancelled) {
          setHealth(payload)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err.message)
        }
      })

    return () => {
      cancelled = true
    }
  }, [])

  return (
    <main className="page">
      <h1>Sentiment Analysis</h1>
      <p className="lede">
        React frontend talks to the FastAPI backend. Secrets stay on the server.
      </p>

      <section className="card">
        <h2>Backend</h2>
        {error ? <p className="error">{error}</p> : null}
        {!error && !health ? <p>Checking backend health…</p> : null}
        {health ? (
          <p>
            Status: <strong>{health.status}</strong>
          </p>
        ) : null}
      </section>

      <section className="card">
        <h2>Supabase</h2>
        <p>
          Browser client uses the publishable key only:{' '}
          <strong>{supabaseConfigured ? 'configured' : 'not configured'}</strong>
        </p>
      </section>
    </main>
  )
}

export default App
