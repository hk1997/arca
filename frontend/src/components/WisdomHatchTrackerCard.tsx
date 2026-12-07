import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  CheckCircle2,
  ExternalLink,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  TrendingUp,
} from 'lucide-react'
import { apiFetch } from '../lib/api'

interface TrackedPortfolioEntry {
  slug: string
  name: string
  url: string
  enabled: boolean
}

interface TrackerConfig {
  enabled: boolean
  has_credentials: boolean
  username_hint: string
  has_password: boolean
  portfolios: TrackedPortfolioEntry[]
  last_sync_at: string
  last_status: string
  last_error: string
  updated_at: string
}

interface SyncResponse {
  status: string
  synced?: number
  changes_detected?: number
  error?: string
  reason?: string
  portfolios?: Array<{
    slug: string
    name?: string
    status: string
    holdings_count?: number
    has_changes?: boolean
    error?: string
  }>
}

export function WisdomHatchTrackerCard({ mode }: { mode: string }) {
  const [cfg, setCfg] = useState<TrackerConfig | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [error, setError] = useState('')
  const [statusMsg, setStatusMsg] = useState('')

  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [portfolios, setPortfolios] = useState<TrackedPortfolioEntry[]>([])
  const [newName, setNewName] = useState('')
  const [newUrl, setNewUrl] = useState('')

  const hydrate = useCallback((data: TrackerConfig) => {
    setCfg(data)
    setPortfolios(data.portfolios || [])
    setUsername('')
    setPassword('')
  }, [])

  const loadConfig = useCallback(async () => {
    if (mode !== 'live') return
    setLoading(true)
    setError('')
    try {
      const data = await apiFetch<TrackerConfig>('/api/v1/trackers/config')
      hydrate(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load tracker settings')
    } finally {
      setLoading(false)
    }
  }, [hydrate, mode])

  useEffect(() => {
    void loadConfig()
  }, [loadConfig])

  const addPortfolioUrl = () => {
    const cleanUrl = newUrl.trim()
    const cleanName = newName.trim()
    if (!cleanUrl || !cleanName) return
    const slug = cleanName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
    setPortfolios((prev) => [
      ...prev,
      { slug: slug || `p-${prev.length + 1}`, name: cleanName, url: cleanUrl, enabled: true },
    ])
    setNewName('')
    setNewUrl('')
  }

  const removePortfolio = (slug: string) => {
    setPortfolios((prev) => prev.filter((p) => p.slug !== slug))
  }

  const togglePortfolio = (slug: string) => {
    setPortfolios((prev) =>
      prev.map((p) => (p.slug === slug ? { ...p, enabled: !p.enabled } : p)),
    )
  }

  const handleSave = async (e: FormEvent) => {
    e.preventDefault()
    if (mode !== 'live') return
    setSaving(true)
    setError('')
    setStatusMsg('')
    try {
      const effectivePortfolios = [...portfolios]
      if (newUrl.trim() && newName.trim()) {
        const slug = newName
          .trim()
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, '-')
          .replace(/^-|-$/g, '')
        effectivePortfolios.push({
          slug: slug || `p-${effectivePortfolios.length + 1}`,
          name: newName.trim(),
          url: newUrl.trim(),
          enabled: true,
        })
        setNewName('')
        setNewUrl('')
      }

      const payload: Record<string, unknown> = {
        portfolios: effectivePortfolios,
      }
      if (username.trim()) payload.username = username.trim()
      if (password.trim()) payload.password = password

      const updated = await apiFetch<TrackerConfig>('/api/v1/trackers/config', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      hydrate(updated)
      setStatusMsg('Wisdom Hatch credentials & tracked URLs saved.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const handleSyncNow = async () => {
    if (mode !== 'live') return
    setSyncing(true)
    setError('')
    setStatusMsg('')
    try {
      const res = await apiFetch<SyncResponse>('/api/v1/trackers/sync', { method: 'POST' })
      if (res.status === 'error') {
        setError(res.error || 'Sync failed')
      } else if (res.status === 'skipped') {
        setError(res.reason || 'Save your Wisdom Hatch login credentials first.')
      } else {
        const counts = (res.portfolios || [])
          .map((p) => `${p.name || p.slug}: ${p.holdings_count ?? 0}`)
          .join(' · ')
        setStatusMsg(
          `Synced ${res.synced ?? 0} portfolios (${counts || 'done'}) · ${res.changes_detected ?? 0} changed.`,
        )
      }
      await loadConfig()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed')
    } finally {
      setSyncing(false)
    }
  }

  return (
    <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <TrendingUp className="h-4 w-4 text-[#e5a54b]" />
          Wisdom Hatch Portfolio Tracker
        </div>
        <div className="flex items-center gap-2">
          {cfg && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                cfg.last_status === 'ok'
                  ? 'bg-[#22c58b]/15 text-[#22c58b]'
                  : cfg.last_status === 'error'
                    ? 'bg-[#f06464]/15 text-[#f06464]'
                    : 'bg-[#e5a54b]/15 text-[#e5a54b]'
              }`}
            >
              <ShieldCheck className="h-3 w-3" />
              {cfg.last_status === 'ok'
                ? 'Synced'
                : cfg.has_credentials
                  ? 'Ready to Sync'
                  : 'Add Login'}
            </span>
          )}
          {mode === 'live' && (
            <button
              type="button"
              disabled={syncing || !cfg?.has_credentials}
              onClick={() => void handleSyncNow()}
              className="inline-flex items-center gap-1 rounded-lg border border-[#e5a54b]/40 bg-[#e5a54b]/10 px-2.5 py-1 text-[11px] font-semibold text-[#e5a54b] hover:bg-[#e5a54b]/20 disabled:opacity-40"
            >
              <RefreshCw className={`h-3 w-3 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing…' : 'Sync Now'}
            </button>
          )}
        </div>
      </div>

      <p className="mt-1.5 text-xs text-[#98a4b5]">
        Runs daily at 07:00 UTC via EventBridge to snapshot Akshat&apos;s Wisdom Hatch portfolio
        tables, detect allocation diffs, and feed Gemini MCP research. Credentials are browser-only
        (never exposed to API keys or MCP).
      </p>

      {mode !== 'live' ? (
        <p className="mt-3 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#687588]">
          Sign in to configure Wisdom Hatch portfolio tracking.
        </p>
      ) : (
        <form onSubmit={(e) => void handleSave(e)} className="mt-3 space-y-3 text-xs">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <label className="space-y-1">
              <span className="text-[11px] text-[#98a4b5]">
                Wisdom Hatch Email / Username{' '}
                {cfg?.username_hint && (
                  <span className="text-[#22c58b]">({cfg.username_hint})</span>
                )}
              </span>
              <input
                type="text"
                autoComplete="off"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder={
                  cfg?.username_hint ? 'Leave blank to keep stored login' : 'you@example.com'
                }
                className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b]"
              />
            </label>

            <label className="space-y-1">
              <span className="text-[11px] text-[#98a4b5]">
                Wisdom Hatch Password{' '}
                {cfg?.has_password && <span className="text-[#22c58b]">(stored)</span>}
              </span>
              <input
                type="password"
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={
                  cfg?.has_password ? 'Leave blank to keep stored password' : 'Enter member password'
                }
                className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b]"
              />
            </label>
          </div>

          <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-[#f3f5f7]">Tracked Portfolio Pages</span>
              <span className="text-[11px] text-[#687588]">{portfolios.length} configured</span>
            </div>

            <ul className="mt-2 space-y-1.5">
              {portfolios.map((p) => (
                <li
                  key={p.slug}
                  className="flex items-center justify-between gap-2 rounded-md border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5"
                >
                  <label className="flex min-w-0 items-center gap-2">
                    <input
                      type="checkbox"
                      checked={p.enabled}
                      onChange={() => togglePortfolio(p.slug)}
                      className="h-3.5 w-3.5 accent-[#e5a54b]"
                    />
                    <div className="min-w-0">
                      <p className="truncate font-medium text-[#f3f5f7]">{p.name}</p>
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 truncate font-mono text-[10px] text-[#687588] hover:text-[#38bdf8]"
                      >
                        {p.url}
                        <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                      </a>
                    </div>
                  </label>
                  <button
                    type="button"
                    onClick={() => removePortfolio(p.slug)}
                    aria-label={`Remove ${p.name}`}
                    className="rounded p-1 text-[#687588] hover:text-[#f06464]"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>

            <div className="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-12">
              <input
                type="text"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Portfolio label"
                className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b] sm:col-span-4"
              />
              <input
                type="url"
                value={newUrl}
                onChange={(e) => setNewUrl(e.target.value)}
                placeholder="https://wisdomhatch.com/..."
                className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#e5a54b] sm:col-span-6"
              />
              <button
                type="button"
                onClick={addPortfolioUrl}
                className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#e5a54b]/40 bg-[#e5a54b]/10 px-2.5 py-1.5 font-medium text-[#e5a54b] hover:bg-[#e5a54b]/20 sm:col-span-2"
              >
                <Plus className="h-3.5 w-3.5" /> Add
              </button>
            </div>
          </div>

          {cfg?.last_error && !error && (
            <p className="rounded-lg border border-[#f06464]/30 bg-[#f06464]/10 px-2.5 py-1.5 text-[11px] text-[#f06464]">
              Last sync error: {cfg.last_error}
            </p>
          )}
          {error && <p className="text-[11px] text-[#f06464]">{error}</p>}
          {statusMsg && (
            <p className="inline-flex items-center gap-1 text-[11px] text-[#22c58b]">
              <CheckCircle2 className="h-3.5 w-3.5" /> {statusMsg}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="text-[11px] text-[#687588]">
              {loading
                ? 'Loading…'
                : cfg?.last_sync_at
                  ? `Last sync: ${cfg.last_sync_at.slice(0, 16).replace('T', ' ')} UTC`
                  : 'View tables & allocation diffs in Brain → Trackers'}
            </span>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#e5a54b] px-4 py-1.5 text-xs font-semibold text-[#130d04] transition hover:bg-[#d6963e] disabled:opacity-50"
            >
              {saving ? 'Saving…' : 'Save Tracker Settings'}
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
