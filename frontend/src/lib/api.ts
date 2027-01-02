import { getValidToken } from './cognito'

export class ApiError extends Error {
  status: number
  body: unknown
  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const maxAttempts = init.method && init.method !== 'GET' ? 1 : 2
  let lastError: unknown = null

  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const token = await getValidToken()
    const headers = new Headers(init.headers)
    if (!headers.has('Content-Type') && !(init.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json')
    }
    if (token) {
      headers.set('Authorization', `Bearer ${token}`)
    }

    const res = await fetch(path, { ...init, headers })
    if (res.ok) {
      return (await res.json()) as T
    }
    const text = await res.text()
    let parsedBody: unknown = undefined
    try {
      parsedBody = text ? JSON.parse(text) : undefined
    } catch {
      parsedBody = undefined
    }
    lastError = new ApiError(res.status, text || `Request failed (${res.status})`, parsedBody)
    if ((res.status === 429 || res.status === 503) && attempt + 1 < maxAttempts) {
      await new Promise((r) => window.setTimeout(r, 450 * (attempt + 1)))
      continue
    }
    throw lastError
  }
  throw lastError instanceof Error ? lastError : new Error('Request failed')
}

export async function apiUploadCsv<T>(path: string, file: File): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<T>(path, { method: 'POST', body: form })
}

export async function apiUploadDocument<T>(
  file: File,
  metadata?: Record<string, unknown>,
  autoExtract = true,
): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  if (metadata && Object.keys(metadata).length > 0) {
    form.append('metadata', JSON.stringify(metadata))
  }
  form.append('auto_extract', autoExtract ? 'true' : 'false')
  return apiFetch<T>('/api/v1/documents/upload', { method: 'POST', body: form })
}
