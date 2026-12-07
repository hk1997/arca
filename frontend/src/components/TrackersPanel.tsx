import { useCallback, useEffect, useState } from 'react'
import {
  ArrowDownRight,
  ArrowUpRight,
  ExternalLink,
  GitCompareArrows,
  Layers,
  RefreshCw,
  TrendingUp,
} from 'lucide-react'
import { apiFetch } from '../lib/api'

interface TrackedHolding {
  key: string
  name: string
  ticker: string
  allocation_pct: number | null
  category: string
  status: string
  notes: string
  raw?: Record<string, string>
}

interface TrackedPortfolioSnapshot {
  slug: string
  name: string
  url: string
  snapshot_date: string
  synced_at: string
  holdings_count: number
  holdings: TrackedHolding[]
  raw_headers: string[]
  raw_rows: string[][]
}

interface AllocationDiff {
  slug: string
  name: string
  detected_at: string
  snapshot_date: string
  added: Array<{ name: string; ticker: string; new_pct: number | null }>
  removed: Array<{ name: string; ticker: string; old_pct: number | null }>
  changed: Array<{
    name: string
    ticker: string
    old_pct: number | null
    new_pct: number | null
    delta_pct: number | null
    old_status?: string
    new_status?: string
  }>
}

interface TrackersPayload {
  last_sync_at: string
  last_status: string
  last_error: string
  portfolios: TrackedPortfolioSnapshot[]
  recent_diffs: AllocationDiff[]
  comparison: {
    overlap_count: number
    overlap: Array<{
      ticker: string
      user_holding: { ticker: string; name: string; shares: number; currency: string }
      tracked_in: Array<{ portfolio: string; allocation_pct: number | null }>
    }>
    only_in_tracked_count: number
    only_in_tracked: Array<{
      ticker: string
      tracked_in: Array<{ portfolio: string; allocation_pct: number | null }>
    }>
    only_in_user_count: number
  }
}

export function TrackersPanel({ onSelectTicker }: { onSelectTicker?: (ticker: string) => void }) {
  const [data, setData] = useState<TrackersPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [activeSlug, setActiveSlug] = useState<string>('')
  const [error, setError] = useState('')
  const [showRawTable, setShowRawTable] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const res = await apiFetch<TrackersPayload>('/api/v1/trackers')
      setData(res)
      if (!activeSlug && res.portfolios.length > 0) {
        setActiveSlug(res.portfolios[0].slug)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load tracked portfolios')
    } finally {
      setLoading(false)
    }
  }, [activeSlug])

  useEffect(() => {
    void load()
  }, [load])

  const handleSync = async () => {
    setSyncing(true)
    setError('')
    try {
      const res = await apiFetch<{ status: string; error?: string; reason?: string }>(
        '/api/v1/trackers/sync',
        { method: 'POST' },
      )
      if (res.status === 'error') {
        setError(res.error || 'Sync failed')
      } else if (res.status === 'skipped') {
        setError(res.reason || 'Configure your Wisdom Hatch login in Hub → Wisdom Hatch Tracker.')
      }
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed')
    } finally {
      setSyncing(false)
    }
  }

  const activePortfolio =
    data?.portfolios.find((p) => p.slug === activeSlug) ?? data?.portfolios[0] ?? null

  return (
    <div className="space-y-4">
      {/* Header & Sync Action */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold text-[#f3f5f7]">
            <TrendingUp className="h-4 w-4 text-[#e5a54b]" />
            Tracked Portfolios &amp; Allocation Diffs
          </div>
          <p className="mt-0.5 text-[11px] text-[#687588]">
            {data?.last_sync_at
              ? `Last synced ${data.last_sync_at.slice(0, 16).replace('T', ' ')} UTC · Daily at 07:00 UTC`
              : 'Configure your Wisdom Hatch login in Hub → Wisdom Hatch Portfolio Tracker'}
          </p>
        </div>

        <button
          type="button"
          onClick={() => void handleSync()}
          disabled={syncing || loading}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#e5a54b] px-3 py-1.5 text-xs font-semibold text-[#130d04] transition hover:bg-[#d6963e] disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
          {syncing ? 'Syncing…' : 'Sync Now'}
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-[#f06464]/30 bg-[#f06464]/10 px-3.5 py-2.5 text-xs text-[#f06464]">
          {error}
        </div>
      )}

      {/* Overlap Comparison Summary */}
      {data && (data.comparison.overlap_count > 0 || data.comparison.only_in_tracked_count > 0) && (
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#f3f5f7]">
            <GitCompareArrows className="h-3.5 w-3.5 text-[#38bdf8]" />
            Your Holdings vs. Akshat Tracked Portfolios
          </div>
          <div className="mt-2.5 grid grid-cols-3 gap-2 text-center">
            <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-2">
              <p className="text-[10px] text-[#687588]">Overlap</p>
              <p className="mt-0.5 text-base font-semibold tabular-nums text-[#22c58b]">
                {data.comparison.overlap_count}
              </p>
            </div>
            <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-2">
              <p className="text-[10px] text-[#687588]">Watchlist (Akshat only)</p>
              <p className="mt-0.5 text-base font-semibold tabular-nums text-[#e5a54b]">
                {data.comparison.only_in_tracked_count}
              </p>
            </div>
            <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-2">
              <p className="text-[10px] text-[#687588]">Your Independents</p>
              <p className="mt-0.5 text-base font-semibold tabular-nums text-[#38bdf8]">
                {data.comparison.only_in_user_count}
              </p>
            </div>
          </div>

          {data.comparison.overlap.length > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {data.comparison.overlap.map((row) => (
                <button
                  key={row.ticker}
                  type="button"
                  onClick={() => onSelectTicker?.(row.ticker)}
                  className="inline-flex items-center gap-1 rounded-full border border-[#22c58b]/30 bg-[#22c58b]/10 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b] hover:bg-[#22c58b]/20"
                >
                  ${row.ticker}
                  {row.tracked_in[0]?.allocation_pct != null && (
                    <span className="font-normal text-[#a7f3d0]">
                      ({row.tracked_in[0].allocation_pct}%)
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Recent Allocation Changes Feed */}
      {data && data.recent_diffs.length > 0 && (
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#f3f5f7]">
            <Layers className="h-3.5 w-3.5 text-[#22c58b]" />
            Allocation Change History ({data.recent_diffs.length})
          </div>
          <div className="mt-2.5 space-y-2">
            {data.recent_diffs.slice(0, 6).map((diff, idx) => (
              <div
                key={`${diff.slug}-${diff.detected_at}-${idx}`}
                className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-2.5 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-[#f3f5f7]">{diff.name}</span>
                  <span className="text-[10px] tabular-nums text-[#687588]">
                    {diff.snapshot_date}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {diff.added.map((a) => (
                    <span
                      key={`add-${a.name}`}
                      className="inline-flex items-center gap-0.5 rounded-full bg-[#22c58b]/15 px-2 py-0.5 text-[10px] font-medium text-[#22c58b]"
                    >
                      <ArrowUpRight className="h-3 w-3" />+{a.ticker || a.name}
                      {a.new_pct != null ? ` (${a.new_pct}%)` : ''}
                    </span>
                  ))}
                  {diff.removed.map((r) => (
                    <span
                      key={`rem-${r.name}`}
                      className="inline-flex items-center gap-0.5 rounded-full bg-[#f06464]/15 px-2 py-0.5 text-[10px] font-medium text-[#f06464]"
                    >
                      <ArrowDownRight className="h-3 w-3" />-{r.ticker || r.name}
                      {r.old_pct != null ? ` (was ${r.old_pct}%)` : ''}
                    </span>
                  ))}
                  {diff.changed.map((c) => (
                    <span
                      key={`chg-${c.name}`}
                      className="inline-flex items-center gap-0.5 rounded-full bg-[#e5a54b]/15 px-2 py-0.5 text-[10px] font-medium text-[#e5a54b]"
                    >
                      {c.ticker || c.name}: {c.old_pct ?? '–'}% → {c.new_pct ?? '–'}%
                      {c.delta_pct != null
                        ? ` (${c.delta_pct > 0 ? '+' : ''}${c.delta_pct}%)`
                        : ''}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Portfolio Selector & Holdings Table */}
      {data && data.portfolios.length > 0 && (
        <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {data.portfolios.map((p) => (
                <button
                  key={p.slug}
                  type="button"
                  onClick={() => setActiveSlug(p.slug)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                    activePortfolio?.slug === p.slug
                      ? 'bg-[#e5a54b] text-[#130d04]'
                      : 'border border-[#1f2733] bg-[#090b0e] text-[#98a4b5] hover:text-[#f3f5f7]'
                  }`}
                >
                  {p.name} ({p.holdings_count})
                </button>
              ))}
            </div>

            {activePortfolio && activePortfolio.raw_headers.length > 0 && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowRawTable((v) => !v)}
                  className="text-[11px] font-medium text-[#38bdf8] hover:underline"
                >
                  {showRawTable ? 'Normalized View' : 'Full Raw Table'}
                </button>
                <a
                  href={activePortfolio.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-0.5 text-[11px] text-[#687588] hover:text-[#f3f5f7]"
                >
                  Source <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            )}
          </div>

          {!activePortfolio || activePortfolio.holdings_count === 0 ? (
            <p className="mt-3 rounded-lg border border-[#1f2733] bg-[#090b0e] p-4 text-center text-xs text-[#687588]">
              No holdings synced yet. Add your Wisdom Hatch login in{' '}
              <strong className="text-[#f3f5f7]">Hub → Wisdom Hatch Portfolio Tracker</strong> and
              click <strong className="text-[#e5a54b]">Sync Now</strong>.
            </p>
          ) : showRawTable && activePortfolio.raw_headers.length > 0 ? (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#1f2733] text-[10px] uppercase tracking-wider text-[#687588]">
                    {activePortfolio.raw_headers.map((h, i) => (
                      <th key={i} className="px-2 py-2 font-semibold">
                        {h || `Col ${i + 1}`}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#1f2733]/60">
                  {activePortfolio.raw_rows.map((row, rIdx) => (
                    <tr key={rIdx} className="hover:bg-[#090b0e]/60">
                      {row.map((cell, cIdx) => (
                        <td key={cIdx} className="px-2 py-2 text-[#d0d7e2]">
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#1f2733] text-[10px] uppercase tracking-wider text-[#687588]">
                    <th className="px-2 py-2 font-semibold">Asset</th>
                    <th className="px-2 py-2 text-right font-semibold">Alloc %</th>
                    <th className="px-2 py-2 font-semibold">Status / Category</th>
                    <th className="px-2 py-2 font-semibold">Notes</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#1f2733]/60">
                  {activePortfolio.holdings.map((h) => (
                    <tr key={h.key} className="hover:bg-[#090b0e]/60">
                      <td className="px-2 py-2">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-[#f3f5f7]">{h.name}</span>
                          {h.ticker && (
                            <button
                              type="button"
                              onClick={() => onSelectTicker?.(h.ticker)}
                              className="rounded bg-[#38bdf8]/12 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#38bdf8] hover:bg-[#38bdf8]/25"
                            >
                              ${h.ticker}
                            </button>
                          )}
                        </div>
                      </td>
                      <td className="px-2 py-2 text-right font-semibold tabular-nums text-[#22c58b]">
                        {h.allocation_pct != null ? `${h.allocation_pct.toFixed(1)}%` : '—'}
                      </td>
                      <td className="px-2 py-2 text-[11px] text-[#98a4b5]">
                        {[h.status, h.category].filter(Boolean).join(' · ') || '—'}
                      </td>
                      <td className="max-w-[220px] truncate px-2 py-2 text-[11px] text-[#687588]">
                        {h.notes || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
