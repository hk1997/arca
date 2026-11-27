import { useMemo, useState, type FormEvent } from 'react'
import { ArrowDownRight, ArrowUpRight, Loader2, Plus, Upload, X } from 'lucide-react'
import { SparklineChart } from '../components/SparklineChart'
import { BENCHMARK_SERIES, convertCurrency, formatMoney } from '../data/mockData'
import { useArca } from '../state/arcaStore'

export function InvestView() {
  const { portfolios, holdings, currency, scope, uploadBrokerCsv, createPortfolio } = useArca()
  const [selectedPort, setSelectedPort] = useState<string>('all')
  const [subTab, setSubTab] = useState<'holdings' | 'benchmarks' | 'realized'>('holdings')
  const [importStatus, setImportStatus] = useState<string | null>(null)
  const [importingCsv, setImportingCsv] = useState(false)
  const [addPortOpen, setAddPortOpen] = useState(false)
  const [savingPort, setSavingPort] = useState(false)
  const [portError, setPortError] = useState<string | null>(null)
  const [portName, setPortName] = useState('')
  const [portBroker, setPortBroker] = useState('')

  const handleCreatePortfolio = async (e: FormEvent) => {
    e.preventDefault()
    if (!portName.trim() || savingPort) return
    setSavingPort(true)
    setPortError(null)
    try {
      await createPortfolio({ name: portName, broker: portBroker })
      setPortName('')
      setPortBroker('')
      setAddPortOpen(false)
    } catch (err: unknown) {
      setPortError(err instanceof Error ? err.message : 'Failed to create portfolio')
    } finally {
      setSavingPort(false)
    }
  }

  const handleBrokerCsv = async (file: File | undefined) => {
    if (!file || importingCsv) return
    setImportingCsv(true)
    try {
      const msg = await uploadBrokerCsv(selectedPort, file)
      setImportStatus(msg)
    } catch (err: unknown) {
      setImportStatus(err instanceof Error ? err.message : 'Broker CSV upload failed')
    } finally {
      setImportingCsv(false)
    }
  }

  const visiblePortfolios = useMemo(
    () => (scope === 'household' ? portfolios : portfolios.filter((p) => p.owner === 'me')),
    [portfolios, scope],
  )

  const visiblePortIds = useMemo(
    () => new Set(visiblePortfolios.map((p) => p.id)),
    [visiblePortfolios],
  )

  const activeHoldings = useMemo(
    () =>
      holdings.filter((h) => {
        if (!visiblePortIds.has(h.portfolioId)) return false
        return selectedPort === 'all' || h.portfolioId === selectedPort
      }),
    [holdings, visiblePortIds, selectedPort],
  )

  const totals = useMemo(() => {
    let value = 0
    let cost = 0
    for (const h of activeHoldings) {
      value += convertCurrency(h.shares * h.price, h.currency, currency)
      cost += convertCurrency(h.shares * h.avgCost, h.currency, currency)
    }
    const pnl = value - cost
    const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0
    return { value, cost, pnl, pnlPct }
  }, [activeHoldings, currency])

  const realizedTotal = visiblePortfolios
    .filter((p) => selectedPort === 'all' || p.id === selectedPort)
    .reduce((sum, p) => sum + convertCurrency(p.realizedPnlGbp, 'GBP', currency), 0)

  const dividendTotal = visiblePortfolios
    .filter((p) => selectedPort === 'all' || p.id === selectedPort)
    .reduce((sum, p) => sum + convertCurrency(p.dividendsYtdGbp, 'GBP', currency), 0)

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Investments</h1>
          <p className="text-xs text-[#687588]">US, UK (GBp→GBP), and India holdings</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setAddPortOpen(true)}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            Portfolio
          </button>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]">
            {importingCsv ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
            ) : (
              <Upload className="h-3.5 w-3.5 text-[#22c58b]" />
            )}
            {importingCsv ? 'Merging...' : 'Broker CSV'}
            <input
              type="file"
              accept=".csv,text/csv"
              disabled={importingCsv}
              className="sr-only"
              onChange={(e) => {
                void handleBrokerCsv(e.target.files?.[0])
                e.target.value = ''
              }}
            />
          </label>
        </div>
      </div>

      {importStatus && (
        <div
          role="status"
          className="rounded-xl border border-[#22c58b]/30 bg-[#22c58b]/10 px-4 py-3 text-xs text-[#f3f5f7]"
        >
          {importStatus}
        </div>
      )}

      {/* Portfolio Pills */}
      <div className="flex gap-2 overflow-x-auto pb-1">
        <button
          type="button"
          onClick={() => setSelectedPort('all')}
          className={`shrink-0 rounded-full px-3 py-1.5 text-xs font-medium transition ${
            selectedPort === 'all'
              ? 'bg-[#22c58b] text-[#06130e]'
              : 'border border-[#1f2733] bg-[#11151b] text-[#98a4b5]'
          }`}
        >
          All Unified
        </button>
        {visiblePortfolios.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => setSelectedPort(p.id)}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition ${
              selectedPort === p.id
                ? 'bg-[#22c58b] text-[#06130e]'
                : 'border border-[#1f2733] bg-[#11151b] text-[#98a4b5]'
            }`}
          >
            <span>{p.name}</span>
            {scope === 'household' && p.ownerName && (
              <span
                className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                  selectedPort === p.id
                    ? 'bg-[#06130e]/20 text-[#06130e]'
                    : p.owner === 'me'
                      ? 'bg-[#22c58b]/15 text-[#22c58b]'
                      : 'bg-[#e5a54b]/15 text-[#e5a54b]'
                }`}
              >
                {p.ownerName}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Valuation Hero */}
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
        <p className="text-xs text-[#687588]">Current Market Value</p>
        <p className="mt-1 text-3xl font-semibold tabular-nums">
          {formatMoney(totals.value, currency)}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-4 text-xs tabular-nums">
          <span
            className={`inline-flex items-center gap-1 font-medium ${
              totals.pnl >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
            }`}
          >
            {totals.pnl >= 0 ? (
              <ArrowUpRight className="h-3.5 w-3.5" />
            ) : (
              <ArrowDownRight className="h-3.5 w-3.5" />
            )}
            {formatMoney(totals.pnl, currency, { signed: true })} ({totals.pnlPct.toFixed(1)}%)
          </span>
          <span className="text-[#687588]">
            Cost Basis: {formatMoney(totals.cost, currency)}
          </span>
        </div>
      </section>

      {/* Sub-Tabs */}
      <div className="grid grid-cols-3 gap-1 rounded-xl bg-[#11151b] p-1 ring-1 ring-[#1f2733]">
        {(
          [
            { id: 'holdings', label: 'Holdings' },
            { id: 'benchmarks', label: 'Benchmarks' },
            { id: 'realized', label: 'Realized P&L' },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={`rounded-lg py-2 text-xs font-semibold transition ${
              subTab === t.id ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588]'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === 'holdings' && (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
          {activeHoldings.length === 0 ? (
            <p className="p-8 text-center text-xs text-[#687588]">
              No holdings yet. Click &ldquo;Broker CSV&rdquo; above to import Trading 212 or Schwab
              trades.
            </p>
          ) : (
          <ul className="divide-y divide-[#1f2733]">
            {activeHoldings.map((h) => {
              const val = convertCurrency(h.shares * h.price, h.currency, currency)
              const cost = convertCurrency(h.shares * h.avgCost, h.currency, currency)
              const gainPct = cost > 0 ? ((val - cost) / cost) * 100 : 0
              const weight = totals.value > 0 ? (val / totals.value) * 100 : 0
              return (
                <li key={h.id} className="flex items-center justify-between px-4 py-3.5">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-[#f3f5f7]">{h.ticker}</span>
                      <span className="rounded bg-[#171d26] px-1.5 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                        {h.market}
                      </span>
                      <span className="text-[11px] tabular-nums text-[#687588]">
                        {weight.toFixed(1)}%
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-[#687588]">
                      {h.name} · {h.shares} sh @ {formatMoney(h.price, h.currency)}
                    </p>
                  </div>
                  <div className="text-right tabular-nums">
                    <p className="text-sm font-semibold text-[#f3f5f7]">
                      {formatMoney(val, currency)}
                    </p>
                    <p
                      className={`text-xs font-medium ${
                        gainPct >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                      }`}
                    >
                      {gainPct >= 0 ? '+' : ''}
                      {gainPct.toFixed(1)}%
                    </p>
                  </div>
                </li>
              )
            })}
          </ul>
          )}
        </section>
      )}

      {subTab === 'benchmarks' && (
        <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">YTD Indexed Return (Base = 100)</h2>
            <div className="flex gap-3 text-[11px]">
              <span className="text-[#22c58b]">● Arca (+24.2%)</span>
              <span className="text-[#e5a54b]">● S&amp;P 500 (+19.1%)</span>
              <span className="text-[#98a4b5]">● FTSE 100 (+8.4%)</span>
            </div>
          </div>
          <div className="mt-4">
            <SparklineChart
              labels={BENCHMARK_SERIES.labels}
              series={[
                { label: 'Arca', values: BENCHMARK_SERIES.arca, color: '#22c58b' },
                { label: 'S&P 500', values: BENCHMARK_SERIES.sp500, color: '#e5a54b' },
                { label: 'FTSE 100', values: BENCHMARK_SERIES.ftse100, color: '#98a4b5' },
              ]}
              height={165}
              ariaLabel="Portfolio return vs S&P 500 and FTSE 100"
            />
          </div>
        </section>
      )}

      {subTab === 'realized' && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
            <p className="text-xs text-[#687588]">Realized P&amp;L (YTD)</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-[#22c58b]">
              {formatMoney(realizedTotal, currency, { signed: true })}
            </p>
            <p className="mt-1 text-xs text-[#687588]">Computed from imported sell lots</p>
          </div>
          <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
            <p className="text-xs text-[#687588]">Dividends Received (YTD)</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-[#f3f5f7]">
              {formatMoney(dividendTotal, currency)}
            </p>
            <p className="mt-1 text-xs text-[#687588]">Across all active brokerages</p>
          </div>
        </div>
      )}

      {addPortOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Add portfolio"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">New Portfolio</h2>
              <button
                type="button"
                onClick={() => setAddPortOpen(false)}
                aria-label="Close new portfolio"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleCreatePortfolio(e)} className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="port-name" className="block text-xs font-medium text-[#98a4b5]">
                  Portfolio Name
                </label>
                <input
                  id="port-name"
                  required
                  placeholder="e.g. Vanguard SIPP, Robinhood"
                  value={portName}
                  onChange={(e) => setPortName(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
              <div>
                <label htmlFor="port-broker" className="block text-xs font-medium text-[#98a4b5]">
                  Broker
                </label>
                <input
                  id="port-broker"
                  placeholder="e.g. Trading 212, Schwab, Zerodha"
                  value={portBroker}
                  onChange={(e) => setPortBroker(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
              {portError && (
                <p role="alert" className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]">
                  {portError}
                </p>
              )}
              <button
                type="submit"
                disabled={savingPort}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingPort ? 'Creating...' : 'Create Portfolio'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
