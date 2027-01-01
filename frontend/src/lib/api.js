import { supabase } from './supabase'

export async function apiFetch(path, { orgId, headers, ...options } = {}) {
  if (!supabase) {
    throw new Error('Supabase is not configured')
  }

  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  if (!token) {
    throw new Error('You must be signed in')
  }

  const response = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...(orgId ? { 'X-Org-Id': String(orgId) } : {}),
      ...headers,
    },
  })

  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(payload.detail || `Request failed (${response.status})`)
  }
  return payload
}

export async function apiUpload(path, { orgId, body }) {
  if (!supabase) {
    throw new Error('Supabase is not configured')
  }

  const { data } = await supabase.auth.getSession()
  const token = data.session?.access_token
  if (!token) {
    throw new Error('You must be signed in')
  }

  const response = await fetch(path, {
    method: 'POST',
    body,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(orgId ? { 'X-Org-Id': String(orgId) } : {}),
    },
  })

  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(payload.detail || `Request failed (${response.status})`)
  }
  return payload
}
