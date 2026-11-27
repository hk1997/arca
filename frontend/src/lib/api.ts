import { getValidToken } from './cognito'

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await getValidToken()
  const headers = new Headers(init.headers)
  if (!headers.has('Content-Type') && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `Request failed (${res.status})`)
  }
  return (await res.json()) as T
}

export async function apiUploadCsv<T>(path: string, file: File): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<T>(path, { method: 'POST', body: form })
}
