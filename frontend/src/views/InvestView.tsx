import { useEffect, useMemo, useState, type FormEvent } from 'react'
import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Loader2,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from 'lucide-react'
import { SparklineChart } from '../components/SparklineChart'
import {
  BENCHMARK_SERIES,
  type CurrencyCode,
  convertCurrency,
  formatMoney,
} from '../data/mockData'
import { apiFetch } from '../lib/api'
import { useArca } from '../state/arcaStore'

interface ClosedSellTrade {
  id: string
  portfolio_id?: string
  portfolio_name?: string
  date: string
  is_ytd?: boolean
  ticker: string
  shares: number
  price: number
  currency?: string
  proceeds?: number
  result: number
}

interface PaginatedTradesResponse {
  currency: string
  page: number
  page_size: number
  total: number
  total_pages: number
  summary: {
    buy_count: number
    sell_count: number
    dividend_count: number
    deposit_count?: number
    total_bought: number
    total_sold: number
    total_deposited?: number
  }
  items: Array<{
    id: string
    date: string
    action: string
    kind: 'buy' | 'sell' | 'dividend' | 'deposit'
    ticker: string
    name: string
    portfolio_id: string
    portfolio_name: string
    shares: number
    price: number
    price_currency: string
    total: number
    result: number
  }>
}

interface PortfolioAnalyticsResponse {
  has_data: boolean
  metrics: {
    return_1y_pct: number
    xirr_pct?: number | null
    sp500_return_1y_pct: number
    nasdaq_return_1y_pct: number
    ftse100_return_1y_pct: number
    sharpe_ratio: number
    sortino_ratio: number
    volatility_pct: number
    max_drawdown_pct: number
    beta: number
    beta_nasdaq: number
    alpha_pct: number
    top3_weight_pct: number
  }
  series: {
    labels: string[]
    portfolio: number[]
    sp500: number[]
    nasdaq: number[]
    ftse100: number[]
  }
  pme?: {
    currency: string
    has_data: boolean
    first_cashflow_date: string
    net_deployed: number
    portfolio_value: number
    portfolio_profit: number
    portfolio_xirr_pct: number | null
    benchmarks: Array<{
      id: string
      name: string
      simulated_value: number
      simulated_profit: number
      wealth_diff: number
      xirr_pct: number | null
      xirr_diff_pct: number | null
    }>
  }
  methodology?: {
    mode?: string
    start_date: string
    end_date: string
    trading_days: number
    risk_free_rate_pct: number
  }
  actual_return?: {
    currency: string
    market_value: number
    cost_basis: number
    unrealized_pnl: number
    realized_pnl: number
    dividends: number
    net_total_pnl: number
    net_total_return_pct: number
  }
  realized: {
    currency: string
    all_time_pnl: number
    ytd_pnl: number
    all_time_dividends: number
    ytd_dividends: number
    closed_trades_count: number
    wins_count?: number
    losses_count?: number
    win_rate_pct: number
    profit_factor?: number
    avg_win?: number
    avg_loss?: number
    recent_sells: ClosedSellTrade[]
  }
  uk_tax?: {
    tax_year: string
    start_date: string
    end_date: string
    currency: string
    isa_allowance: number
    isa_used: number
    isa_remaining: number
    isa_used_source: 'deposits' | 'buys_estimate'
    isa_realized_tax_free: number
    isa_dividends_tax_free: number
    cgt_allowance: number
    taxable_realized_gains: number
    cgt_remaining: number
    cgt_over_allowance: number
    dividend_allowance: number
    taxable_dividends: number
  }
}

type PillTone = 'good' | 'warn' | 'bad' | 'neutral'

function StatusPill({ label, tone }: { label: string; tone: PillTone }) {
  const cls =
    tone === 'good'
      ? 'bg-[#22c58b]/15 text-[#22c58b] ring-[#22c58b]/25'
      : tone === 'warn'
        ? 'bg-[#e5a54b]/15 text-[#e5a54b] ring-[#e5a54b]/25'
        : tone === 'bad'
          ? 'bg-[#f06464]/15 text-[#f06464] ring-[#f06464]/25'
          : 'bg-[#171d26] text-[#98a4b5] ring-[#273140]'
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${cls}`}
    >
      {label}
    </span>
  )
}

const SLICE_COLORS = ['#22c58b', '#38bdf8', '#e5a54b', '#a78bfa', '#f472b6', '#475569']

export function InvestView() {
  const {
    mode,
    portfolios,
    holdings,
    currency,
    scope,
    selectedInvestPortfolio,
    setSelectedInvestPortfolio,
    uploadBrokerCsv,
    createPortfolio,
    deletePortfolio,
    upsertHolding,
    deleteHolding,
    recordManualTrade,
  } = useArca()

  const selectedPort = selectedInvestPortfolio
  const setSelectedPort = setSelectedInvestPortfolio

  const [subTab, setSubTab] = useState<'holdings' | 'analytics' | 'realized' | 'trades'>('holdings')
  const [importStatus, setImportStatus] = useState<string | null>(null)
  const [importingCsv, setImportingCsv] = useState(false)
  const [csvModalOpen, setCsvModalOpen] = useState(false)
  const [csvTargetPort, setCsvTargetPort] = useState('')
  const [addPortOpen, setAddPortOpen] = useState(false)
  const [savingPort, setSavingPort] = useState(false)
  const [deletingPort, setDeletingPort] = useState(false)
  const [expandedTicker, setExpandedTicker] = useState<string | null>(null)
  const [portError, setPortError] = useState<string | null>(null)
  const [portName, setPortName] = useState('')
  const [portBroker, setPortBroker] = useState('')

  // Manual Trade / Holding Modal
  const [manualOpen, setManualOpen] = useState(false)
  const [manualTab, setManualTab] = useState<'trade' | 'holding'>('trade')
  const [manualPortId, setManualPortId] = useState('')
  const [manualAction, setManualAction] = useState<'buy' | 'sell' | 'deposit' | 'withdraw' | 'dividend'>('buy')
  const [manualTicker, setManualTicker] = useState('')
  const [manualName, setManualName] = useState('')
  const [manualShares, setManualShares] = useState('')
  const [manualPrice, setManualPrice] = useState('')
  const [manualTotal, setManualTotal] = useState('')
  const [manualCurr, setManualCurr] = useState<CurrencyCode>('USD')
  const [manualDate, setManualDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [savingManual, setSavingManual] = useState(false)
  const [manualError, setManualError] = useState<string | null>(null)
  const [analytics, setAnalytics] = useState<PortfolioAnalyticsResponse | null>(null)
  const [loadingAnalytics, setLoadingAnalytics] = useState(false)
  const [analyticsHorizon, setAnalyticsHorizon] = useState<'all' | '1y'>('all')
  const [tradeFilter, setTradeFilter] = useState<'all' | 'ytd' | 'wins' | 'losses'>('all')
  const [tradeSearch, setTradeSearch] = useState('')
  const [tradesData, setTradesData] = useState<PaginatedTradesResponse | null>(null)
  const [loadingTrades, setLoadingTrades] = useState(false)
  const [tradesAction, setTradesAction] = useState<'all' | 'buy' | 'sell' | 'deposit' | 'dividend'>(
    'all',
  )
  const [tradesSearch, setTradesSearch] = useState('')
  const [tradesPage, setTradesPage] = useState(1)

  const visiblePortfolios = useMemo(
    () => (scope === 'household' ? portfolios : portfolios.filter((p) => p.owner === 'me')),
    [portfolios, scope],
  )

  const visiblePortIds = useMemo(
    () => new Set(visiblePortfolios.map((p) => p.id)),
    [visiblePortfolios],
  )

  // If scope changed and selected portfolio is no longer visible, cleanly fall back to All Unified
  const effectivePort =
    selectedPort !== 'all' && visiblePortIds.has(selectedPort) ? selectedPort : 'all'

  useEffect(() => {
    if (mode !== 'live' || (subTab !== 'analytics' && subTab !== 'realized')) return
    let active = true
    setLoadingAnalytics(true)
    setAnalytics(null)
    apiFetch<PortfolioAnalyticsResponse>(
      `/api/v1/portfolios/unified/analytics?portfolio_id=${encodeURIComponent(effectivePort)}&currency=${currency}&scope=${scope}&horizon=${analyticsHorizon}`,
    )
      .then((data) => {
        if (active) setAnalytics(data)
      })
      .catch(() => {
        if (active) setAnalytics(null)
      })
      .finally(() => {
        if (active) setLoadingAnalytics(false)
      })
    return () => {
      active = false
    }
  }, [mode, subTab, effectivePort, currency, scope, analyticsHorizon])

  useEffect(() => {
    setTradesPage(1)
  }, [effectivePort, scope, tradesAction, tradesSearch])

  useEffect(() => {
    if (mode !== 'live' || subTab !== 'trades') return
    let active = true
    setLoadingTrades(true)
    const params = new URLSearchParams({
      portfolio_id: effectivePort,
      currency,
      scope,
      action: tradesAction,
      search: tradesSearch.trim(),
      page: String(tradesPage),
      page_size: '25',
    })
    apiFetch<PaginatedTradesResponse>(`/api/v1/portfolios/unified/trades?${params.toString()}`)
      .then((data) => {
        if (active) setTradesData(data)
      })
      .catch(() => {
        if (active) setTradesData(null)
      })
      .finally(() => {
        if (active) setLoadingTrades(false)
      })
    return () => {
      active = false
    }
  }, [mode, subTab, effectivePort, currency, scope, tradesAction, tradesSearch, tradesPage])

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

  const handleBrokerCsv = async (file: File | undefined, targetPortId?: string) => {
    if (!file || importingCsv) return
    const destId = targetPortId || effectivePort
    if (!destId || destId === 'all') {
      setImportStatus('Select a specific portfolio before importing a broker CSV.')
      return
    }
    setImportingCsv(true)
    try {
      const msg = await uploadBrokerCsv(destId, file)
      setImportStatus(msg)
      setCsvModalOpen(false)
    } catch (err: unknown) {
      setImportStatus(err instanceof Error ? err.message : 'Broker CSV upload failed')
    } finally {
      setImportingCsv(false)
    }
  }

  const openManualModal = () => {
    const defaultPort = effectivePort !== 'all' ? effectivePort : (visiblePortfolios[0]?.id ?? '')
    setManualPortId(defaultPort)
    setManualError(null)
    setManualOpen(true)
  }

  const handleManualSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!manualPortId || savingManual) return
    setSavingManual(true)
    setManualError(null)
    try {
      if (manualTab === 'holding') {
        const sh = Number(manualShares)
        const cost = Number(manualPrice)
        if (!manualTicker.trim() || !Number.isFinite(sh) || sh <= 0 || !Number.isFinite(cost) || cost < 0) {
          setManualError('Enter a valid ticker, shares (> 0), and average cost.')
          return
        }
        await upsertHolding(manualPortId, {
          ticker: manualTicker.trim().toUpperCase(),
          name: manualName.trim() || manualTicker.trim().toUpperCase(),
          shares: sh,
          avgCost: cost,
          currency: manualCurr,
        })
      } else {
        const isCashFlow = manualAction === 'deposit' || manualAction === 'withdraw'
        const isDiv = manualAction === 'dividend'
        const sh = Number(manualShares) || 0
        const px = Number(manualPrice) || 0
        const tot = Number(manualTotal) || 0
        if (isCashFlow && tot <= 0) {
          setManualError('Enter a positive deposit/withdrawal amount.')
          return
        }
        if (!isCashFlow && !manualTicker.trim()) {
          setManualError('Ticker symbol is required.')
          return
        }
        if (!isCashFlow && !isDiv && (sh <= 0 || px < 0)) {
          setManualError('Enter valid shares (> 0) and execution price.')
          return
        }
        if (isDiv && tot <= 0 && sh * px <= 0) {
          setManualError('Enter a dividend payout amount.')
          return
        }
        await recordManualTrade(manualPortId, {
          action: manualAction,
          ticker: manualTicker.trim().toUpperCase(),
          name: manualName.trim(),
          shares: sh,
          price: px,
          total: tot,
          currency: manualCurr,
          executedAt: manualDate,
        })
      }
      setManualTicker('')
      setManualName('')
      setManualShares('')
      setManualPrice('')
      setManualTotal('')
      setManualOpen(false)
    } catch (err: unknown) {
      setManualError(err instanceof Error ? err.message : 'Failed to save entry')
    } finally {
      setSavingManual(false)
    }
  }

  const portfolioNameById = useMemo(() => {
    const map = new Map<string, string>()
    for (const p of visiblePortfolios) map.set(p.id, p.name)
    return map
  }, [visiblePortfolios])

  const selectedPortfolioObj = useMemo(
    () =>
      effectivePort === 'all'
        ? null
        : (visiblePortfolios.find((p) => p.id === effectivePort) ?? null),
    [visiblePortfolios, effectivePort],
  )

  const handleDeleteSelectedPortfolio = async () => {
    if (!selectedPortfolioObj || deletingPort) return
    const ok = window.confirm(
      `Delete "${selectedPortfolioObj.name}" and its holdings? This cannot be undone.`,
    )
    if (!ok) return
    setDeletingPort(true)
    try {
      await deletePortfolio(selectedPortfolioObj.id)
      setSelectedPort('all')
    } finally {
      setDeletingPort(false)
    }
  }

  const activeHoldings = useMemo(
    () =>
      holdings.filter((h) => {
        if (!visiblePortIds.has(h.portfolioId)) return false
        return effectivePort === 'all' || h.portfolioId === effectivePort
      }),
    [holdings, visiblePortIds, effectivePort],
  )

  const displayHoldings = useMemo(() => {
    interface LotBreakdown {
      portfolioId: string
      portfolioName: string
      shares: number
      value: number
      cost: number
    }
    interface ConsolidatedRow {
      key: string
      ticker: string
      name: string
      market: string
      shares: number
      price: number
      priceCurrency: CurrencyCode
      value: number
      cost: number
      lots: LotBreakdown[]
    }

    if (effectivePort !== 'all') {
      return activeHoldings
        .map((h): ConsolidatedRow => {
          const val = convertCurrency(h.shares * h.price, h.currency, currency)
          const cost = convertCurrency(h.shares * h.avgCost, h.currency, currency)
          return {
            key: h.id,
            ticker: h.ticker,
            name: h.name,
            market: h.market,
            shares: h.shares,
            price: h.price,
            priceCurrency: h.currency,
            value: val,
            cost,
            lots: [
              {
                portfolioId: h.portfolioId,
                portfolioName: portfolioNameById.get(h.portfolioId) ?? 'Portfolio',
                shares: h.shares,
                value: val,
                cost,
              },
            ],
          }
        })
        .sort((a, b) => b.value - a.value)
    }

    const merged = new Map<string, ConsolidatedRow>()
    for (const h of activeHoldings) {
      const tk = h.ticker.toUpperCase()
      const val = convertCurrency(h.shares * h.price, h.currency, currency)
      const cost = convertCurrency(h.shares * h.avgCost, h.currency, currency)
      const lot: LotBreakdown = {
        portfolioId: h.portfolioId,
        portfolioName: portfolioNameById.get(h.portfolioId) ?? 'Portfolio',
        shares: h.shares,
        value: val,
        cost,
      }
      const existing = merged.get(tk)
      if (existing) {
        existing.shares += h.shares
        existing.value += val
        existing.cost += cost
        existing.lots.push(lot)
      } else {
        merged.set(tk, {
          key: `unified-${tk}`,
          ticker: tk,
          name: h.name,
          market: h.market,
          shares: h.shares,
          price: h.price,
          priceCurrency: h.currency,
          value: val,
          cost,
          lots: [lot],
        })
      }
    }

    const rows = Array.from(merged.values())
    for (const r of rows) r.lots.sort((a, b) => b.value - a.value)
    return rows.sort((a, b) => b.value - a.value)
  }, [activeHoldings, effectivePort, currency, portfolioNameById])

  const activePortfolioCount = useMemo(
    () => new Set(activeHoldings.map((h) => h.portfolioId)).size,
    [activeHoldings],
  )

  const totals = useMemo(() => {
    let value = 0
    let cost = 0
    for (const h of displayHoldings) {
      value += h.value
      cost += h.cost
    }
    const pnl = value - cost
    const pnlPct = cost > 0 ? (pnl / cost) * 100 : 0
    return { value, cost, pnl, pnlPct }
  }, [displayHoldings])

  const topSlices = useMemo(() => {
    if (totals.value <= 0 || displayHoldings.length === 0) return []
    const top5 = displayHoldings.slice(0, 5).map((h, i) => ({
      label: h.ticker,
      pct: (h.value / totals.value) * 100,
      color: SLICE_COLORS[i],
    }))
    const restVal = displayHoldings.slice(5).reduce((s, h) => s + h.value, 0)
    if (restVal > 0) {
      top5.push({
        label: `+${displayHoldings.length - 5} other`,
        pct: (restVal / totals.value) * 100,
        color: SLICE_COLORS[5],
      })
    }
    return top5
  }, [displayHoldings, totals.value])

  const maxHoldingWeight = useMemo(() => {
    if (totals.value <= 0 || displayHoldings.length === 0) return 1
    return Math.max((displayHoldings[0].value / totals.value) * 100, 1)
  }, [displayHoldings, totals.value])

  const fallbackRealized = visiblePortfolios
    .filter((p) => effectivePort === 'all' || p.id === effectivePort)
    .reduce((sum, p) => sum + convertCurrency(p.realizedPnlGbp, 'GBP', currency), 0)

  const fallbackDividends = visiblePortfolios
    .filter((p) => effectivePort === 'all' || p.id === effectivePort)
    .reduce((sum, p) => sum + convertCurrency(p.dividendsYtdGbp, 'GBP', currency), 0)

  const realizedAll = analytics ? analytics.realized.all_time_pnl : fallbackRealized
  const realizedYtd = analytics ? analytics.realized.ytd_pnl : fallbackRealized
  const dividendsAll = analytics ? analytics.realized.all_time_dividends : fallbackDividends
  const dividendsYtd = analytics ? analytics.realized.ytd_dividends : fallbackDividends

  const allSells = useMemo(() => analytics?.realized.recent_sells ?? [], [analytics])
  const winsCount =
    analytics?.realized.wins_count ?? allSells.filter((t) => t.result > 0).length
  const lossesCount =
    analytics?.realized.losses_count ?? allSells.filter((t) => t.result < 0).length

  const filteredSells = useMemo(() => {
    const q = tradeSearch.trim().toLowerCase()
    return allSells.filter((s) => {
      if (tradeFilter === 'ytd' && !s.is_ytd) return false
      if (tradeFilter === 'wins' && s.result <= 0) return false
      if (tradeFilter === 'losses' && s.result >= 0) return false
      if (q) {
        const hay = `${s.ticker} ${s.portfolio_name ?? ''} ${s.date}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [allSells, tradeFilter, tradeSearch])

  const filteredSellsSum = useMemo(
    () => filteredSells.reduce((sum, s) => sum + s.result, 0),
    [filteredSells],
  )

  const chartSeries = analytics?.has_data
    ? analytics.series
    : {
        labels: BENCHMARK_SERIES.labels,
        portfolio: BENCHMARK_SERIES.arca,
        sp500: BENCHMARK_SERIES.sp500,
        nasdaq: BENCHMARK_SERIES.sp500.map((v, idx) => Number((v + idx * 0.6).toFixed(1))),
        ftse100: BENCHMARK_SERIES.ftse100,
      }
  const metrics = analytics?.has_data
    ? analytics.metrics
    : {
        return_1y_pct: 24.2,
        xirr_pct: 18.6,
        sp500_return_1y_pct: 19.1,
        nasdaq_return_1y_pct: 22.8,
        ftse100_return_1y_pct: 8.4,
        sharpe_ratio: 1.42,
        sortino_ratio: 1.98,
        volatility_pct: 18.4,
        max_drawdown_pct: -11.2,
        beta: 1.18,
        beta_nasdaq: 0.96,
        alpha_pct: 3.1,
        top3_weight_pct: 42.5,
      }

  const actualNetPnl = analytics?.actual_return
    ? analytics.actual_return.net_total_pnl
    : totals.pnl + realizedAll + dividendsAll
  const actualNetPct = analytics?.actual_return
    ? analytics.actual_return.net_total_return_pct
    : totals.cost > 0
      ? ((totals.pnl + realizedAll + dividendsAll) / totals.cost) * 100
      : 0

  // Semantic signal interpretations for quant metrics
  const sharpeSignal: { label: string; tone: PillTone } =
    metrics.sharpe_ratio >= 1.5
      ? { label: 'Excellent', tone: 'good' }
      : metrics.sharpe_ratio >= 1
        ? { label: 'Solid', tone: 'good' }
        : metrics.sharpe_ratio >= 0
          ? { label: 'Subpar', tone: 'warn' }
          : { label: 'Below Rf', tone: 'bad' }

  const sortinoSignal: { label: string; tone: PillTone } =
    metrics.sortino_ratio >= 2
      ? { label: 'Strong', tone: 'good' }
      : metrics.sortino_ratio >= 1
        ? { label: 'Healthy', tone: 'good' }
        : metrics.sortino_ratio >= 0
          ? { label: 'Modest', tone: 'warn' }
          : { label: 'Negative', tone: 'bad' }

  const ddSignal: { label: string; tone: PillTone } =
    metrics.max_drawdown_pct > -10
      ? { label: 'Shallow', tone: 'good' }
      : metrics.max_drawdown_pct > -20
        ? { label: 'Moderate', tone: 'warn' }
        : { label: 'Deep', tone: 'bad' }

  const volSignal: { label: string; tone: PillTone } =
    metrics.volatility_pct < 15
      ? { label: 'Calm', tone: 'good' }
      : metrics.volatility_pct <= 22
        ? { label: 'Moderate', tone: 'warn' }
        : { label: 'High Vol', tone: 'bad' }

  const betaSignal: { label: string; tone: PillTone } =
    metrics.beta < 0.85
      ? { label: 'Defensive', tone: 'good' }
      : metrics.beta <= 1.15
        ? { label: 'Market-Like', tone: 'neutral' }
        : { label: 'High Beta', tone: 'warn' }

  const concSignal: { label: string; tone: PillTone } =
    metrics.top3_weight_pct < 35
      ? { label: 'Diversified', tone: 'good' }
      : metrics.top3_weight_pct <= 55
        ? { label: 'Focused', tone: 'warn' }
        : { label: 'Concentrated', tone: 'bad' }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Investments</h1>
          <p className="text-xs text-[#687588]">
            Live multi-broker portfolios · auto-synced to Net Worth
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setAddPortOpen(true)}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-3 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            Portfolio
          </button>
          {visiblePortfolios.length > 0 && (
            <button
              type="button"
              onClick={openManualModal}
              className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848]"
            >
              <Plus className="h-3.5 w-3.5 text-[#38bdf8]" />
              Trade / Holding
            </button>
          )}
          {effectivePort === 'all' ? (
            <button
              type="button"
              disabled={importingCsv || visiblePortfolios.length === 0}
              onClick={() => {
                setCsvTargetPort(visiblePortfolios[0]?.id ?? '')
                setCsvModalOpen(true)
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#1f2733] bg-[#11151b] px-3 py-1.5 text-xs font-medium text-[#f3f5f7] hover:border-[#2d3848] disabled:opacity-40"
            >
              {importingCsv ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
              ) : (
                <Upload className="h-3.5 w-3.5 text-[#22c58b]" />
              )}
              {importingCsv ? 'Merging...' : 'Broker CSV'}
            </button>
          ) : (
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
                  void handleBrokerCsv(e.target.files?.[0], effectivePort)
                  e.target.value = ''
                }}
              />
            </label>
          )}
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
            effectivePort === 'all'
              ? 'bg-[#22c58b] text-[#06130e]'
              : 'border border-[#1f2733] bg-[#11151b] text-[#98a4b5] hover:border-[#2d3848]'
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
              effectivePort === p.id
                ? 'bg-[#22c58b] text-[#06130e]'
                : 'border border-[#1f2733] bg-[#11151b] text-[#98a4b5] hover:border-[#2d3848]'
            }`}
          >
            <span>{p.name}</span>
            {scope === 'household' && p.ownerName && (
              <span
                className={`rounded-full px-1.5 py-0.2 text-[10px] ${
                  effectivePort === p.id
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
        <div className="flex items-start justify-between gap-2">
          <div>
            <p className="text-xs text-[#687588]">
              {effectivePort === 'all'
                ? `Unified Market Value · ${activePortfolioCount} portfolios · ${displayHoldings.length} stocks`
                : `${selectedPortfolioObj?.name ?? 'Portfolio'} · ${selectedPortfolioObj?.broker ?? ''}`}
            </p>
            <div className="mt-1 flex flex-wrap items-baseline gap-2.5">
              <p className="text-3xl font-semibold tracking-tight tabular-nums">
                {formatMoney(totals.value, currency)}
              </p>
              <span
                className={`inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums ${
                  totals.pnl >= 0
                    ? 'bg-[#22c58b]/15 text-[#22c58b]'
                    : 'bg-[#f06464]/15 text-[#f06464]'
                }`}
              >
                {totals.pnl >= 0 ? (
                  <ArrowUpRight className="h-3.5 w-3.5" />
                ) : (
                  <ArrowDownRight className="h-3.5 w-3.5" />
                )}
                {totals.pnlPct >= 0 ? '+' : ''}
                {totals.pnlPct.toFixed(1)}%
              </span>
            </div>
          </div>
          {selectedPortfolioObj && (
            <button
              type="button"
              disabled={deletingPort}
              onClick={() => void handleDeleteSelectedPortfolio()}
              aria-label={`Delete ${selectedPortfolioObj.name}`}
              title="Delete portfolio"
              className="rounded-lg border border-[#1f2733] p-2 text-[#687588] transition hover:border-[#f06464]/50 hover:text-[#f06464] disabled:opacity-50"
            >
              {deletingPort ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Trash2 className="h-3.5 w-3.5" />
              )}
            </button>
          )}
        </div>

        <div className="mt-4 grid grid-cols-3 gap-2.5 border-t border-[#1f2733] pt-3.5 text-xs tabular-nums">
          <div className="rounded-lg bg-[#090b0e] p-2.5">
            <p className="text-[11px] text-[#687588]">Unrealized P&amp;L</p>
            <p
              className={`mt-0.5 text-sm font-semibold ${
                totals.pnl >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
              }`}
            >
              {formatMoney(totals.pnl, currency, { signed: true, compact: true })}
            </p>
          </div>
          <div className="rounded-lg bg-[#090b0e] p-2.5">
            <p className="text-[11px] text-[#687588]">Cost Basis</p>
            <p className="mt-0.5 text-sm font-semibold text-[#f3f5f7]">
              {formatMoney(totals.cost, currency, { compact: true })}
            </p>
          </div>
          <div className="rounded-lg bg-[#090b0e] p-2.5">
            <p className="text-[11px] text-[#687588]">Realized (All)</p>
            <p
              className={`mt-0.5 text-sm font-semibold ${
                realizedAll >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
              }`}
            >
              {formatMoney(realizedAll, currency, { signed: true, compact: true })}
            </p>
          </div>
        </div>
      </section>

      {/* Sub-Tabs */}
      <div className="grid grid-cols-4 gap-1 rounded-xl bg-[#11151b] p-1 ring-1 ring-[#1f2733]">
        {(
          [
            { id: 'holdings', label: `Holdings (${displayHoldings.length})` },
            { id: 'analytics', label: 'Analytics' },
            { id: 'realized', label: 'Realized' },
            { id: 'trades', label: 'Trades' },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id)}
            className={`rounded-lg py-2 text-xs font-semibold transition ${
              subTab === t.id ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588] hover:text-[#98a4b5]'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === 'holdings' && (
        <div className="space-y-4">
          {/* Visual Top-5 Allocation Bar */}
          {topSlices.length > 0 && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[#98a4b5]">Position Concentration</span>
                <span className="tabular-nums text-[#687588]">
                  Top 3: {topSlices.slice(0, 3).reduce((s, x) => s + x.pct, 0).toFixed(1)}%
                </span>
              </div>
              <div className="mt-2.5 flex h-2.5 w-full overflow-hidden rounded-full bg-[#171d26]">
                {topSlices.map((sl) => (
                  <div
                    key={sl.label}
                    style={{ width: `${sl.pct}%`, backgroundColor: sl.color }}
                    title={`${sl.label}: ${sl.pct.toFixed(1)}%`}
                    className="h-full border-r border-[#090b0e] last:border-r-0"
                  />
                ))}
              </div>
              <div className="mt-2.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] tabular-nums text-[#98a4b5]">
                {topSlices.map((sl) => (
                  <span key={sl.label} className="inline-flex items-center gap-1.5">
                    <span
                      className="h-2 w-2 rounded-full"
                      style={{ backgroundColor: sl.color }}
                    />
                    <span className="font-medium text-[#f3f5f7]">{sl.label}</span>
                    <span className="text-[#687588]">{sl.pct.toFixed(1)}%</span>
                  </span>
                ))}
              </div>
            </section>
          )}

          <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
            {displayHoldings.length === 0 ? (
              <p className="p-8 text-center text-xs text-[#687588]">
                No holdings yet. Click &ldquo;Broker CSV&rdquo; above to import Trading 212 or
                Schwab trades.
              </p>
            ) : (
              <ul className="divide-y divide-[#1f2733]">
                {displayHoldings.map((h) => {
                  const gain = h.value - h.cost
                  const gainPct = h.cost > 0 ? (gain / h.cost) * 100 : 0
                  const weight = totals.value > 0 ? (h.value / totals.value) * 100 : 0
                  const barPct = Math.max(4, (weight / maxHoldingWeight) * 100)
                  const isMulti = h.lots.length > 1
                  const isExpanded = isMulti && expandedTicker === h.ticker
                  return (
                    <li key={h.key} className="px-4 py-3.5">
                      <div
                        role={isMulti ? 'button' : undefined}
                        tabIndex={isMulti ? 0 : undefined}
                        onClick={() =>
                          isMulti &&
                          setExpandedTicker((prev) => (prev === h.ticker ? null : h.ticker))
                        }
                        onKeyDown={(e) => {
                          if (isMulti && (e.key === 'Enter' || e.key === ' ')) {
                            e.preventDefault()
                            setExpandedTicker((prev) => (prev === h.ticker ? null : h.ticker))
                          }
                        }}
                        className={`flex items-center justify-between gap-3 ${isMulti ? 'cursor-pointer' : ''}`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-sm font-semibold text-[#f3f5f7]">{h.ticker}</span>
                            <span className="rounded bg-[#171d26] px-1.5 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                              {h.market}
                            </span>
                            {isMulti && (
                              <span className="inline-flex items-center gap-0.5 rounded-full bg-[#22c58b]/12 px-2 py-0.5 text-[10px] font-semibold text-[#22c58b]">
                                {h.lots.length} portfolios
                                {isExpanded ? (
                                  <ChevronUp className="h-2.5 w-2.5" />
                                ) : (
                                  <ChevronDown className="h-2.5 w-2.5" />
                                )}
                              </span>
                            )}
                            <span className="text-[11px] font-medium tabular-nums text-[#98a4b5]">
                              {weight.toFixed(1)}%
                            </span>
                          </div>
                          <p className="mt-0.5 truncate text-xs text-[#687588]">
                            {h.name} · {Number(h.shares.toFixed(4))} sh @{' '}
                            {formatMoney(h.price, h.priceCurrency)}
                          </p>
                          <div className="mt-2 h-1 w-full max-w-[160px] overflow-hidden rounded-full bg-[#171d26]">
                            <div
                              className={`h-full rounded-full ${
                                gain >= 0 ? 'bg-[#22c58b]/70' : 'bg-[#f06464]/70'
                              }`}
                              style={{ width: `${barPct}%` }}
                            />
                          </div>
                        </div>

                        <div className="flex shrink-0 items-center gap-2 text-right tabular-nums">
                          <div>
                            <p className="text-sm font-semibold text-[#f3f5f7]">
                              {formatMoney(h.value, currency)}
                            </p>
                            <div className="mt-1 flex items-center justify-end gap-1.5">
                              <span className="text-[11px] text-[#687588]">
                                {formatMoney(gain, currency, { signed: true, compact: true })}
                              </span>
                              <span
                                className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                                  gainPct >= 0
                                    ? 'bg-[#22c58b]/15 text-[#22c58b]'
                                    : 'bg-[#f06464]/15 text-[#f06464]'
                                }`}
                              >
                                {gainPct >= 0 ? '+' : ''}
                                {gainPct.toFixed(1)}%
                              </span>
                            </div>
                          </div>
                          {effectivePort !== 'all' && (
                            <button
                              type="button"
                              aria-label={`Remove ${h.ticker}`}
                              title={`Remove ${h.ticker} from portfolio`}
                              onClick={() => {
                                if (window.confirm(`Remove ${h.ticker} holding from this portfolio?`)) {
                                  void deleteHolding(effectivePort, h.ticker)
                                }
                              }}
                              className="rounded-lg p-1.5 text-[#687588] transition hover:bg-[#f06464]/15 hover:text-[#f06464]"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </div>

                      {isExpanded && (
                        <div className="mt-2.5 space-y-1.5 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs">
                          {h.lots.map((lot) => {
                            const lotGainPct =
                              lot.cost > 0 ? ((lot.value - lot.cost) / lot.cost) * 100 : 0
                            return (
                              <div
                                key={`${h.ticker}-${lot.portfolioId}`}
                                className="flex items-center justify-between gap-2 tabular-nums"
                              >
                                <span className="truncate text-[#98a4b5]">
                                  {lot.portfolioName}{' '}
                                  <span className="text-[#687588]">
                                    ({Number(lot.shares.toFixed(4))} sh)
                                  </span>
                                </span>
                                <span className="shrink-0 font-medium text-[#f3f5f7]">
                                  {formatMoney(lot.value, currency)}{' '}
                                  <span
                                    className={
                                      lotGainPct >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                                    }
                                  >
                                    ({lotGainPct >= 0 ? '+' : ''}
                                    {lotGainPct.toFixed(1)}%)
                                  </span>
                                </span>
                              </div>
                            )
                          })}
                        </div>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </section>
        </div>
      )}

      {subTab === 'analytics' && (
        <div className="space-y-4">
          {loadingAnalytics && (
            <div className="flex items-center gap-2 rounded-xl border border-[#1f2733] bg-[#11151b] px-4 py-3 text-xs text-[#98a4b5]">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
              Computing 1Y quant risk metrics &amp; S&amp;P / NASDAQ / FTSE curves...
            </div>
          )}

          {mode === 'live' && !loadingAnalytics && (!analytics || !analytics.has_data) ? (
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-8 text-center text-xs text-[#687588]">
              {analytics === null
                ? 'Unable to load analytics right now. Try refreshing or check that this portfolio has funded holdings.'
                : 'Not enough price history or holdings in this portfolio yet to compute quant risk metrics.'}
            </div>
          ) : mode === 'live' && loadingAnalytics && !analytics ? null : (
            <>
              {/* Actual Net Profit Hero + Per-Deposit XIRR */}
              <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-[11px] font-medium uppercase tracking-wider text-[#687588]">
                      Actual Net Profit · Money-Weighted
                    </p>
                    <div className="mt-1 flex flex-wrap items-baseline gap-2">
                      <p
                        className={`text-2xl font-semibold tabular-nums ${
                          actualNetPnl >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                        }`}
                      >
                        {formatMoney(actualNetPnl, currency, { signed: true })}
                      </p>
                      <StatusPill
                        label={`${actualNetPct >= 0 ? '+' : ''}${actualNetPct.toFixed(1)}% on cost`}
                        tone={actualNetPnl >= 0 ? 'good' : 'bad'}
                      />
                      {metrics.xirr_pct !== null && metrics.xirr_pct !== undefined && (
                        <StatusPill
                          label={`XIRR ${metrics.xirr_pct >= 0 ? '+' : ''}${metrics.xirr_pct.toFixed(1)}% p.a.`}
                          tone={metrics.xirr_pct >= 10 ? 'good' : metrics.xirr_pct >= 0 ? 'warn' : 'bad'}
                        />
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-3 gap-3 text-xs tabular-nums">
                    <div>
                      <p className="text-[10px] text-[#687588]">Unrealized</p>
                      <p
                        className={`font-semibold ${
                          totals.pnl >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                        }`}
                      >
                        {formatMoney(totals.pnl, currency, { signed: true, compact: true })}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-[#687588]">Realized</p>
                      <p
                        className={`font-semibold ${
                          realizedAll >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                        }`}
                      >
                        {formatMoney(realizedAll, currency, { signed: true, compact: true })}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-[#687588]">Dividends</p>
                      <p className="font-semibold text-[#f3f5f7]">
                        {formatMoney(dividendsAll, currency)}
                      </p>
                    </div>
                  </div>
                </div>
              </section>

              {/* Money-Weighted Same-Deposits Benchmark (Public Market Equivalent) */}
              {analytics?.pme?.has_data && (
                <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-semibold">
                        Same Deposits vs Index (Money-Weighted PME)
                      </h2>
                      <p className="mt-0.5 text-[11px] text-[#687588]">
                        If every exact buy &amp; sell since{' '}
                        {analytics.pme.first_cashflow_date || 'inception'} had gone into an index
                        instead
                      </p>
                    </div>
                    <div className="text-right text-[11px] tabular-nums text-[#98a4b5]">
                      <span>Net deployed </span>
                      <strong className="text-[#f3f5f7]">
                        {formatMoney(analytics.pme.net_deployed, currency)}
                      </strong>
                    </div>
                  </div>

                  {/* Portfolio baseline reference row */}
                  <div className="mt-3.5 flex items-center justify-between rounded-lg border border-[#22c58b]/25 bg-[#22c58b]/8 px-3.5 py-2.5 text-xs tabular-nums">
                    <div>
                      <span className="font-semibold text-[#f3f5f7]">Your Portfolio</span>
                      <span className="ml-2 text-[#98a4b5]">
                        Profit{' '}
                        <strong
                          className={
                            analytics.pme.portfolio_profit >= 0
                              ? 'text-[#22c58b]'
                              : 'text-[#f06464]'
                          }
                        >
                          {formatMoney(analytics.pme.portfolio_profit, currency, { signed: true })}
                        </strong>
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="text-sm font-semibold text-[#f3f5f7]">
                        {formatMoney(analytics.pme.portfolio_value, currency)}
                      </span>
                      {analytics.pme.portfolio_xirr_pct !== null && (
                        <span className="ml-2 text-[11px] font-semibold text-[#22c58b]">
                          {analytics.pme.portfolio_xirr_pct >= 0 ? '+' : ''}
                          {analytics.pme.portfolio_xirr_pct.toFixed(1)}% p.a.
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Benchmark PME rows */}
                  <ul className="mt-2.5 divide-y divide-[#1f2733] rounded-lg border border-[#1f2733] bg-[#090b0e]">
                    {analytics.pme.benchmarks.map((b) => {
                      const dotColor =
                        b.id === 'sp500'
                          ? '#e5a54b'
                          : b.id === 'nasdaq'
                            ? '#38bdf8'
                            : '#98a4b5'
                      const beat = b.wealth_diff >= 0
                      return (
                        <li
                          key={b.id}
                          className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-3 text-xs tabular-nums"
                        >
                          <div>
                            <div className="flex items-center gap-2">
                              <span
                                className="h-2 w-2 rounded-full"
                                style={{ backgroundColor: dotColor }}
                              />
                              <span className="font-semibold text-[#f3f5f7]">
                                If in {b.name}
                              </span>
                              {b.xirr_pct !== null && (
                                <span className="text-[11px] text-[#687588]">
                                  ({b.xirr_pct >= 0 ? '+' : ''}
                                  {b.xirr_pct.toFixed(1)}% p.a.)
                                </span>
                              )}
                            </div>
                            <p className="mt-0.5 pl-4 text-[11px] text-[#687588]">
                              Value {formatMoney(b.simulated_value, currency)} · Profit{' '}
                              {formatMoney(b.simulated_profit, currency, { signed: true })}
                            </p>
                          </div>

                          <div className="text-right">
                            <span
                              className={`inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                                beat
                                  ? 'bg-[#22c58b]/15 text-[#22c58b]'
                                  : 'bg-[#f06464]/15 text-[#f06464]'
                              }`}
                            >
                              {beat ? 'Beat by ' : 'Lag by '}
                              {formatMoney(b.wealth_diff, currency, { signed: true })}
                            </span>
                            {b.xirr_diff_pct !== null && (
                              <p
                                className={`mt-0.5 text-[10px] font-medium ${
                                  b.xirr_diff_pct >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                                }`}
                              >
                                {b.xirr_diff_pct >= 0 ? '+' : ''}
                                {b.xirr_diff_pct.toFixed(1)}% p.a. alpha
                              </p>
                            )}
                          </div>
                        </li>
                      )
                    })}
                  </ul>
                </section>
              )}

              {/* Time-Weighted Performance Comparison Chart */}
              <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold">
                      Time-Weighted Return (TWR) vs Indices
                    </h2>
                    <p className="text-[11px] text-[#687588]">
                      {analyticsHorizon === 'all' ? 'All-Time since first trade' : 'Trailing 12 months'}{' '}
                      · Cash-flow adjusted · Hover or tap to inspect
                    </p>
                  </div>
                  <div className="flex items-center gap-1 rounded-lg bg-[#090b0e] p-1">
                    {(
                      [
                        { id: '1y', label: '1Y' },
                        { id: 'all', label: 'All-Time' },
                      ] as const
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setAnalyticsHorizon(opt.id)}
                        className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                          analyticsHorizon === opt.id
                            ? 'bg-[#171d26] text-[#f3f5f7]'
                            : 'text-[#687588] hover:text-[#98a4b5]'
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-2.5 text-[11px] font-medium tabular-nums">
                  <span className="text-[#22c58b]">
                    ● Portfolio ({metrics.return_1y_pct >= 0 ? '+' : ''}
                    {metrics.return_1y_pct.toFixed(1)}%)
                  </span>
                  <span className="text-[#e5a54b]">
                    ● S&amp;P 500 ({metrics.sp500_return_1y_pct >= 0 ? '+' : ''}
                    {metrics.sp500_return_1y_pct.toFixed(1)}%)
                  </span>
                  <span className="text-[#38bdf8]">
                    ● NASDAQ ({metrics.nasdaq_return_1y_pct >= 0 ? '+' : ''}
                    {metrics.nasdaq_return_1y_pct.toFixed(1)}%)
                  </span>
                  <span className="text-[#98a4b5]">
                    ● FTSE 100 ({metrics.ftse100_return_1y_pct >= 0 ? '+' : ''}
                    {metrics.ftse100_return_1y_pct.toFixed(1)}%)
                  </span>
                </div>

                <div className="mt-4">
                  <SparklineChart
                    labels={chartSeries.labels}
                    series={[
                      { label: 'Portfolio', values: chartSeries.portfolio, color: '#22c58b' },
                      { label: 'S&P 500', values: chartSeries.sp500, color: '#e5a54b' },
                      { label: 'NASDAQ', values: chartSeries.nasdaq, color: '#38bdf8' },
                      { label: 'FTSE 100', values: chartSeries.ftse100, color: '#98a4b5' },
                    ]}
                    baselineValue={100}
                    formatY={(v) => v.toFixed(0)}
                    height={185}
                    ariaLabel="1-year holdings backtest vs S&P 500, NASDAQ, and FTSE 100"
                  />
                </div>

                {/* Relative Spread Scorecard */}
                <div className="mt-4 grid grid-cols-3 gap-2 border-t border-[#1f2733] pt-3.5 text-xs tabular-nums">
                  {[
                    {
                      name: 'vs S&P 500',
                      diff: metrics.return_1y_pct - metrics.sp500_return_1y_pct,
                    },
                    {
                      name: 'vs NASDAQ',
                      diff: metrics.return_1y_pct - metrics.nasdaq_return_1y_pct,
                    },
                    {
                      name: 'vs FTSE 100',
                      diff: metrics.return_1y_pct - metrics.ftse100_return_1y_pct,
                    },
                  ].map((b) => (
                    <div key={b.name} className="rounded-lg bg-[#090b0e] p-2.5">
                      <p className="text-[10px] text-[#687588]">{b.name}</p>
                      <p
                        className={`mt-0.5 text-sm font-semibold ${
                          b.diff >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                        }`}
                      >
                        {b.diff >= 0 ? '+' : ''}
                        {b.diff.toFixed(1)}%
                      </p>
                    </div>
                  ))}
                </div>
              </section>

              {/* Indicative Quant Risk Metrics Grid */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Sharpe Ratio</p>
                    <StatusPill label={sharpeSignal.label} tone={sharpeSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#f3f5f7]">
                    {metrics.sharpe_ratio.toFixed(2)}
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">Excess return / vol (4.5% Rf)</p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Sortino Ratio</p>
                    <StatusPill label={sortinoSignal.label} tone={sortinoSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#f3f5f7]">
                    {metrics.sortino_ratio.toFixed(2)}
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">Downside-only risk-adjusted</p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Max Drawdown</p>
                    <StatusPill label={ddSignal.label} tone={ddSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#f06464]">
                    {metrics.max_drawdown_pct.toFixed(1)}%
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">
                    Worst {analyticsHorizon === 'all' ? 'All-Time' : '1Y'} peak-to-trough
                  </p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Volatility</p>
                    <StatusPill label={volSignal.label} tone={volSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#f3f5f7]">
                    {metrics.volatility_pct.toFixed(1)}%
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">Annualized std dev</p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Beta</p>
                    <StatusPill label={betaSignal.label} tone={betaSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#f3f5f7]">
                    {metrics.beta.toFixed(2)}{' '}
                    <span className="text-sm font-normal text-[#38bdf8]">
                      / {metrics.beta_nasdaq.toFixed(2)}
                    </span>
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">vs S&amp;P 500 / NASDAQ</p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Alpha (CAPM)</p>
                    <StatusPill
                      label={metrics.alpha_pct >= 0 ? 'Outperforming' : 'Lagging'}
                      tone={metrics.alpha_pct >= 0 ? 'good' : 'bad'}
                    />
                  </div>
                  <p
                    className={`mt-1.5 text-xl font-semibold tabular-nums ${
                      metrics.alpha_pct >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                    }`}
                  >
                    {metrics.alpha_pct >= 0 ? '+' : ''}
                    {metrics.alpha_pct.toFixed(1)}%
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">Excess vs S&amp;P CAPM</p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">XIRR (Per-Deposit)</p>
                    <StatusPill
                      label={
                        metrics.xirr_pct === null || metrics.xirr_pct === undefined
                          ? '<90d'
                          : metrics.xirr_pct >= 12
                            ? 'Strong'
                            : metrics.xirr_pct >= 0
                              ? 'Positive'
                              : 'Negative'
                      }
                      tone={
                        metrics.xirr_pct === null || metrics.xirr_pct === undefined
                          ? 'neutral'
                          : metrics.xirr_pct >= 12
                            ? 'good'
                            : metrics.xirr_pct >= 0
                              ? 'warn'
                              : 'bad'
                      }
                    />
                  </div>
                  <p
                    className={`mt-1.5 text-xl font-semibold tabular-nums ${
                      metrics.xirr_pct === null || metrics.xirr_pct === undefined
                        ? 'text-[#98a4b5]'
                        : metrics.xirr_pct >= 0
                          ? 'text-[#22c58b]'
                          : 'text-[#f06464]'
                    }`}
                  >
                    {metrics.xirr_pct === null || metrics.xirr_pct === undefined
                      ? 'N/A'
                      : `${metrics.xirr_pct >= 0 ? '+' : ''}${metrics.xirr_pct.toFixed(1)}%`}
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">
                    {metrics.xirr_pct === null || metrics.xirr_pct === undefined
                      ? 'Needs ≥90d trade history'
                      : 'Annualized money-weighted'}
                  </p>
                </div>

                <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-[11px] text-[#687588]">Top-3 Weight</p>
                    <StatusPill label={concSignal.label} tone={concSignal.tone} />
                  </div>
                  <p className="mt-1.5 text-xl font-semibold tabular-nums text-[#e5a54b]">
                    {metrics.top3_weight_pct.toFixed(1)}%
                  </p>
                  <p className="mt-0.5 text-[10px] text-[#687588]">Concentration risk</p>
                </div>
              </div>

              <p className="px-1 text-[11px] leading-relaxed text-[#687588]">
                Time-Weighted Return (TWR) &amp; risk metrics reconstruct your actual daily
                positions backwards from today&apos;s verified holdings across{' '}
                {analytics?.methodology?.start_date
                  ? `${analytics.methodology.start_date} → ${analytics.methodology.end_date} (${analytics.methodology.trading_days} trading days)`
                  : 'your active trading window'}
                , so each buy counts from its purchase date and closed trades count while held
                (Rf = 4.5%). XIRR weights every deposit/withdrawal by exact days invested.
              </p>
            </>
          )}
        </div>
      )}

      {subTab === 'realized' && (
        <div className="space-y-4">
          {loadingAnalytics && (
            <div className="flex items-center gap-2 rounded-xl border border-[#1f2733] bg-[#11151b] px-4 py-3 text-xs text-[#98a4b5]">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#22c58b]" />
              Loading full realized trade journal...
            </div>
          )}

          {/* Realized Summary KPI Grid */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <p className="text-xs text-[#687588]">All-Time Realized</p>
              <p
                className={`mt-1 text-xl font-semibold tabular-nums ${
                  realizedAll >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                }`}
              >
                {formatMoney(realizedAll, currency, { signed: true })}
              </p>
              <p className="mt-1 text-[11px] text-[#687588]">
                {analytics ? `${analytics.realized.closed_trades_count} closed sells` : 'All trades'}
              </p>
            </div>

            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <p className="text-xs text-[#687588]">YTD Realized</p>
              <p
                className={`mt-1 text-xl font-semibold tabular-nums ${
                  realizedYtd >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                }`}
              >
                {formatMoney(realizedYtd, currency, { signed: true })}
              </p>
              <p className="mt-1 text-[11px] text-[#687588]">Current calendar year</p>
            </div>

            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-[#687588]">Win Rate</p>
                {analytics && (
                  <StatusPill
                    label={
                      analytics.realized.win_rate_pct >= 65
                        ? 'Strong'
                        : analytics.realized.win_rate_pct >= 50
                          ? 'Balanced'
                          : 'Low'
                    }
                    tone={
                      analytics.realized.win_rate_pct >= 65
                        ? 'good'
                        : analytics.realized.win_rate_pct >= 50
                          ? 'warn'
                          : 'bad'
                    }
                  />
                )}
              </div>
              <p className="mt-1 text-xl font-semibold tabular-nums text-[#22c58b]">
                {analytics ? `${analytics.realized.win_rate_pct.toFixed(1)}%` : '—'}
              </p>
              <p className="mt-1 text-[11px] tabular-nums text-[#687588]">
                {winsCount}W · {lossesCount}L
                {analytics?.realized.profit_factor
                  ? ` · PF ${analytics.realized.profit_factor.toFixed(1)}x`
                  : ''}
              </p>
            </div>

            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <p className="text-xs text-[#687588]">Dividends (All / YTD)</p>
              <p className="mt-1 text-xl font-semibold tabular-nums text-[#f3f5f7]">
                {formatMoney(dividendsAll, currency)}
              </p>
              <p className="mt-1 text-[11px] tabular-nums text-[#687588]">
                YTD: {formatMoney(dividendsYtd, currency)}
              </p>
            </div>
          </div>

          {/* UK Tax Year ISA Allowance & Taxable CGT Tracker */}
          {analytics?.uk_tax && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold">
                    UK Tax Year {analytics.uk_tax.tax_year} · ISA &amp; CGT Tracker
                  </h2>
                  <p className="text-[11px] text-[#687588]">
                    {analytics.uk_tax.start_date} → {analytics.uk_tax.end_date} · ISA tax-free vs
                    taxable GIA / RSU gains
                  </p>
                </div>
                <span className="rounded-full bg-[#38bdf8]/15 px-2 py-0.5 text-[10px] font-semibold text-[#38bdf8]">
                  HMRC Allowances
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {/* ISA Allowance Card */}
                <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3 tabular-nums">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-[#f3f5f7]">ISA Allowance</span>
                    <span className="text-[11px] text-[#98a4b5]">
                      {formatMoney(analytics.uk_tax.isa_used, currency)} /{' '}
                      {formatMoney(analytics.uk_tax.isa_allowance, currency)}
                    </span>
                  </div>
                  <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                    <div
                      className="h-full rounded-full bg-[#22c58b]"
                      style={{
                        width: `${Math.min(
                          100,
                          analytics.uk_tax.isa_allowance > 0
                            ? (analytics.uk_tax.isa_used / analytics.uk_tax.isa_allowance) * 100
                            : 0,
                        )}%`,
                      }}
                    />
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#687588]">
                    <span>
                      Remaining:{' '}
                      <strong className="text-[#22c58b]">
                        {formatMoney(analytics.uk_tax.isa_remaining, currency)}
                      </strong>
                    </span>
                    <span>
                      {analytics.uk_tax.isa_used_source === 'deposits'
                        ? 'From ISA deposits'
                        : 'Est. from ISA buys'}
                    </span>
                  </div>
                  <p className="mt-1.5 border-t border-[#1f2733] pt-1.5 text-[11px] text-[#98a4b5]">
                    ISA Tax-Free Gains:{' '}
                    <strong className="text-[#22c58b]">
                      {formatMoney(analytics.uk_tax.isa_realized_tax_free, currency, {
                        signed: true,
                      })}
                    </strong>{' '}
                    · Divs {formatMoney(analytics.uk_tax.isa_dividends_tax_free, currency)}
                  </p>
                </div>

                {/* Taxable Capital Gains Card */}
                <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3 tabular-nums">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-[#f3f5f7]">Taxable CGT (Non-ISA)</span>
                    <span
                      className={`text-[11px] font-semibold ${
                        analytics.uk_tax.cgt_over_allowance > 0
                          ? 'text-[#f06464]'
                          : 'text-[#22c58b]'
                      }`}
                    >
                      {formatMoney(analytics.uk_tax.taxable_realized_gains, currency, {
                        signed: true,
                      })}{' '}
                      / {formatMoney(analytics.uk_tax.cgt_allowance, currency)}
                    </span>
                  </div>
                  <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                    <div
                      className={`h-full rounded-full ${
                        analytics.uk_tax.cgt_over_allowance > 0
                          ? 'bg-[#f06464]'
                          : 'bg-[#38bdf8]'
                      }`}
                      style={{
                        width: `${Math.min(
                          100,
                          analytics.uk_tax.cgt_allowance > 0
                            ? (Math.max(0, analytics.uk_tax.taxable_realized_gains) /
                                analytics.uk_tax.cgt_allowance) *
                              100
                            : 0,
                        )}%`,
                      }}
                    />
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#687588]">
                    {analytics.uk_tax.cgt_over_allowance > 0 ? (
                      <span className="text-[#f06464]">
                        Over £3k exemption by{' '}
                        <strong>
                          {formatMoney(analytics.uk_tax.cgt_over_allowance, currency)}
                        </strong>
                      </span>
                    ) : (
                      <span>
                        CGT Exempt Left:{' '}
                        <strong className="text-[#38bdf8]">
                          {formatMoney(analytics.uk_tax.cgt_remaining, currency)}
                        </strong>
                      </span>
                    )}
                    <span>GIA / RSU sells</span>
                  </div>
                  <p className="mt-1.5 border-t border-[#1f2733] pt-1.5 text-[11px] text-[#98a4b5]">
                    Taxable Dividends:{' '}
                    <strong className="text-[#f3f5f7]">
                      {formatMoney(analytics.uk_tax.taxable_dividends, currency)}
                    </strong>{' '}
                    / {formatMoney(analytics.uk_tax.dividend_allowance, currency)} allowance
                  </p>
                </div>
              </div>
            </section>
          )}

          {/* Win / Loss Visual Bar + Avg Win / Avg Loss */}
          {allSells.length > 0 && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs tabular-nums">
                <span className="text-[#22c58b]">
                  Avg Win:{' '}
                  <strong>
                    {formatMoney(analytics?.realized.avg_win ?? 0, currency, { signed: true })}
                  </strong>
                </span>
                <span className="text-[#f06464]">
                  Avg Loss:{' '}
                  <strong>
                    {formatMoney(analytics?.realized.avg_loss ?? 0, currency, { signed: true })}
                  </strong>
                </span>
              </div>
              <div className="mt-2 flex h-2 w-full overflow-hidden rounded-full bg-[#171d26]">
                <div
                  className="h-full bg-[#22c58b]"
                  style={{
                    width: `${(winsCount / Math.max(1, winsCount + lossesCount)) * 100}%`,
                  }}
                />
                <div
                  className="h-full bg-[#f06464]"
                  style={{
                    width: `${(lossesCount / Math.max(1, winsCount + lossesCount)) * 100}%`,
                  }}
                />
              </div>
            </section>
          )}

          {/* Complete Searchable & Filterable Closed Sells Journal */}
          {allSells.length > 0 && (
            <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
              <div className="space-y-3 border-b border-[#1f2733] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-[#98a4b5]">
                    All Realized Trades ({filteredSells.length} of {allSells.length})
                  </h2>
                  <span
                    className={`text-xs font-semibold tabular-nums ${
                      filteredSellsSum >= 0 ? 'text-[#22c58b]' : 'text-[#f06464]'
                    }`}
                  >
                    Filtered Sum: {formatMoney(filteredSellsSum, currency, { signed: true })}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative min-w-[160px] flex-1">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#687588]" />
                    <input
                      type="search"
                      placeholder="Filter ticker, portfolio, or date..."
                      value={tradeSearch}
                      onChange={(e) => setTradeSearch(e.target.value)}
                      className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] py-1.5 pl-8 pr-3 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                  <div className="flex gap-1 rounded-lg bg-[#090b0e] p-1">
                    {(
                      [
                        { id: 'all', label: 'All' },
                        { id: 'ytd', label: 'YTD' },
                        { id: 'wins', label: 'Gains' },
                        { id: 'losses', label: 'Losses' },
                      ] as const
                    ).map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        onClick={() => setTradeFilter(f.id)}
                        className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                          tradeFilter === f.id
                            ? 'bg-[#171d26] text-[#f3f5f7]'
                            : 'text-[#687588] hover:text-[#98a4b5]'
                        }`}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <ul className="max-h-[520px] divide-y divide-[#1f2733] overflow-y-auto">
                {filteredSells.map((s, idx) => (
                  <li
                    key={`${s.id}-${s.date}-${idx}`}
                    className="flex items-center justify-between gap-3 px-4 py-3 text-sm"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-[#f3f5f7]">{s.ticker}</span>
                        {s.portfolio_name && effectivePort === 'all' && (
                          <span className="rounded bg-[#171d26] px-1.5 py-0.5 text-[10px] text-[#98a4b5]">
                            {s.portfolio_name}
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 text-xs tabular-nums text-[#687588]">
                        {s.date} · {Number(s.shares.toFixed(4))} sh @{' '}
                        {formatMoney(
                          s.price,
                          s.currency === 'GBP' || s.currency === 'USD' || s.currency === 'INR'
                            ? s.currency
                            : 'USD',
                        )}
                      </p>
                    </div>
                    <div className="shrink-0 text-right tabular-nums">
                      <span
                        className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${
                          s.result > 0
                            ? 'bg-[#22c58b]/15 text-[#22c58b]'
                            : s.result < 0
                              ? 'bg-[#f06464]/15 text-[#f06464]'
                              : 'bg-[#171d26] text-[#98a4b5]'
                        }`}
                      >
                        {formatMoney(s.result, currency, { signed: true })}
                      </span>
                      {s.proceeds !== undefined && s.proceeds > 0 && (
                        <p className="mt-0.5 text-[10px] text-[#687588]">
                          Proceeds {formatMoney(s.proceeds, currency)}
                        </p>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {subTab === 'trades' && (
        <div className="space-y-4">
          {mode !== 'live' ? (
            <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-8 text-center text-xs text-[#687588]">
              Sign in on live mode to inspect your full paginated BUY / SELL trade ledger.
            </div>
          ) : (
            <>
              {/* Trade Activity Summary */}
              {tradesData && (
                <div className="grid grid-cols-2 gap-2.5 tabular-nums sm:grid-cols-4">
                  <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                    <p className="text-[11px] text-[#687588]">Buys ({tradesData.summary.buy_count})</p>
                    <p className="mt-1 text-base font-semibold text-[#38bdf8]">
                      {formatMoney(tradesData.summary.total_bought, currency, { compact: true })}
                    </p>
                  </div>
                  <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                    <p className="text-[11px] text-[#687588]">
                      Sells ({tradesData.summary.sell_count})
                    </p>
                    <p className="mt-1 text-base font-semibold text-[#e5a54b]">
                      {formatMoney(tradesData.summary.total_sold, currency, { compact: true })}
                    </p>
                  </div>
                  <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                    <p className="text-[11px] text-[#687588]">
                      Deposits ({tradesData.summary.deposit_count ?? 0})
                    </p>
                    <p className="mt-1 text-base font-semibold text-[#22c58b]">
                      {formatMoney(tradesData.summary.total_deposited ?? 0, currency, {
                        compact: true,
                      })}
                    </p>
                  </div>
                  <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5">
                    <p className="text-[11px] text-[#687588]">Dividends</p>
                    <p className="mt-1 text-base font-semibold text-[#a78bfa]">
                      {tradesData.summary.dividend_count} payouts
                    </p>
                  </div>
                </div>
              )}

              {/* Paginated BUY / SELL Ledger */}
              <section className="rounded-xl border border-[#1f2733] bg-[#11151b]">
                <div className="space-y-3 border-b border-[#1f2733] p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-xs font-semibold uppercase tracking-wider text-[#98a4b5]">
                      Portfolio Trade History{' '}
                      {tradesData ? `(${tradesData.total} matching)` : ''}
                    </h2>
                    {loadingTrades && (
                      <span className="inline-flex items-center gap-1.5 text-[11px] text-[#22c58b]">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Loading...
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="relative min-w-[160px] flex-1">
                      <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#687588]" />
                      <input
                        type="search"
                        placeholder="Search ticker, stock, portfolio, date..."
                        value={tradesSearch}
                        onChange={(e) => setTradesSearch(e.target.value)}
                        className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] py-1.5 pl-8 pr-3 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                      />
                    </div>
                    <div className="flex gap-1 rounded-lg bg-[#090b0e] p-1">
                      {(
                        [
                          { id: 'all', label: 'All' },
                          { id: 'buy', label: 'Buys' },
                          { id: 'sell', label: 'Sells' },
                          { id: 'deposit', label: 'Deposits' },
                          { id: 'dividend', label: 'Divs' },
                        ] as const
                      ).map((f) => (
                        <button
                          key={f.id}
                          type="button"
                          onClick={() => setTradesAction(f.id)}
                          className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                            tradesAction === f.id
                              ? 'bg-[#171d26] text-[#f3f5f7]'
                              : 'text-[#687588] hover:text-[#98a4b5]'
                          }`}
                        >
                          {f.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                {!tradesData || tradesData.items.length === 0 ? (
                  <p className="p-8 text-center text-xs text-[#687588]">
                    {loadingTrades
                      ? 'Fetching trade ledger...'
                      : 'No trades found matching this filter.'}
                  </p>
                ) : (
                  <>
                    <ul className="divide-y divide-[#1f2733]">
                      {tradesData.items.map((t, idx) => {
                        const isWithdraw =
                          t.kind === 'deposit' && t.action.toLowerCase().includes('withdraw')
                        const badgeCls =
                          t.kind === 'buy'
                            ? 'bg-[#38bdf8]/15 text-[#38bdf8]'
                            : t.kind === 'sell'
                              ? 'bg-[#e5a54b]/15 text-[#e5a54b]'
                              : t.kind === 'deposit'
                                ? isWithdraw
                                  ? 'bg-[#f06464]/15 text-[#f06464]'
                                  : 'bg-[#22c58b]/15 text-[#22c58b]'
                                : 'bg-[#a78bfa]/15 text-[#a78bfa]'
                        const badgeText =
                          t.kind === 'dividend'
                            ? 'DIV'
                            : t.kind === 'deposit'
                              ? isWithdraw
                                ? 'WITHDRAW'
                                : 'DEPOSIT'
                              : t.kind
                        const nativeCurr: CurrencyCode =
                          t.price_currency === 'GBP' ||
                          t.price_currency === 'USD' ||
                          t.price_currency === 'INR'
                            ? t.price_currency
                            : 'USD'
                        return (
                          <li
                            key={`${t.id}-${t.date}-${idx}`}
                            className="flex items-center justify-between gap-3 px-4 py-3 text-sm"
                          >
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span
                                  className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${badgeCls}`}
                                >
                                  {badgeText}
                                </span>
                                <span className="font-semibold text-[#f3f5f7]">
                                  {t.kind === 'deposit' ? t.name || 'Cash Transfer' : t.ticker}
                                </span>
                                {effectivePort === 'all' && t.portfolio_name && (
                                  <span className="truncate rounded bg-[#171d26] px-1.5 py-0.5 text-[10px] text-[#98a4b5]">
                                    {t.portfolio_name}
                                  </span>
                                )}
                              </div>
                              <p className="mt-0.5 truncate text-xs tabular-nums text-[#687588]">
                                {t.kind === 'deposit'
                                  ? `${t.date} · Cash funding`
                                  : `${t.date} · ${Number(t.shares.toFixed(4))} sh @ ${formatMoney(t.price, nativeCurr)}`}
                              </p>
                            </div>
                            <div className="shrink-0 text-right tabular-nums">
                              <p className="text-sm font-semibold text-[#f3f5f7]">
                                {formatMoney(t.total, currency)}
                              </p>
                              {t.kind === 'sell' && t.result !== 0 && (
                                <span
                                  className={`mt-0.5 inline-block rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                                    t.result >= 0
                                      ? 'bg-[#22c58b]/15 text-[#22c58b]'
                                      : 'bg-[#f06464]/15 text-[#f06464]'
                                  }`}
                                >
                                  {formatMoney(t.result, currency, { signed: true })}
                                </span>
                              )}
                            </div>
                          </li>
                        )
                      })}
                    </ul>

                    {/* Pagination Footer */}
                    <div className="flex items-center justify-between border-t border-[#1f2733] px-4 py-3 text-xs tabular-nums text-[#98a4b5]">
                      <span>
                        Showing {(tradesData.page - 1) * tradesData.page_size + 1}–
                        {Math.min(tradesData.page * tradesData.page_size, tradesData.total)} of{' '}
                        {tradesData.total}
                      </span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={tradesData.page <= 1 || loadingTrades}
                          onClick={() => setTradesPage((p) => Math.max(1, p - 1))}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#f3f5f7] transition hover:border-[#2d3848] disabled:opacity-40"
                        >
                          <ChevronLeft className="h-3.5 w-3.5" />
                          Prev
                        </button>
                        <span className="text-[11px] text-[#687588]">
                          {tradesData.page} / {tradesData.total_pages}
                        </span>
                        <button
                          type="button"
                          disabled={tradesData.page >= tradesData.total_pages || loadingTrades}
                          onClick={() =>
                            setTradesPage((p) => Math.min(tradesData.total_pages, p + 1))
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs font-medium text-[#f3f5f7] transition hover:border-[#2d3848] disabled:opacity-40"
                        >
                          Next
                          <ChevronRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </>
                )}
              </section>
            </>
          )}
        </div>
      )}

      {csvModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Import broker CSV"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="w-full max-w-sm rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Import Broker CSV</h2>
              <button
                type="button"
                onClick={() => setCsvModalOpen(false)}
                aria-label="Close broker CSV import"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mt-1 text-xs text-[#687588]">
              Choose which portfolio to safely merge this Trading 212 or Schwab CSV into.
            </p>
            <div className="mt-4 space-y-3.5">
              <div>
                <label htmlFor="csv-port-target" className="block text-xs font-medium text-[#98a4b5]">
                  Target Portfolio
                </label>
                <select
                  id="csv-port-target"
                  value={csvTargetPort}
                  onChange={(e) => setCsvTargetPort(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2.5 text-sm text-[#f3f5f7]"
                >
                  {visiblePortfolios.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.broker})
                    </option>
                  ))}
                </select>
              </div>
              <label className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]">
                <Upload className="h-4 w-4" />
                {importingCsv ? 'Merging CSV...' : 'Choose CSV File'}
                <input
                  type="file"
                  accept=".csv,text/csv"
                  disabled={importingCsv || !csvTargetPort}
                  className="sr-only"
                  onChange={(e) => {
                    void handleBrokerCsv(e.target.files?.[0], csvTargetPort)
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
          </div>
        </div>
      )}

      {manualOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Add trade or holding"
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 sm:items-center sm:p-4"
        >
          <div className="max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">Manual Trade / Holding</h2>
              <button
                type="button"
                onClick={() => setManualOpen(false)}
                aria-label="Close manual trade"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-3 grid grid-cols-2 gap-1 rounded-xl bg-[#090b0e] p-1">
              {(
                [
                  { id: 'trade', label: 'Log Trade / Cash' },
                  { id: 'holding', label: 'Set Holding' },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setManualTab(t.id)}
                  className={`rounded-lg py-1.5 text-xs font-semibold transition ${
                    manualTab === t.id ? 'bg-[#171d26] text-[#f3f5f7]' : 'text-[#687588]'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <form onSubmit={(e) => void handleManualSubmit(e)} className="mt-4 space-y-3">
              <div>
                <label htmlFor="man-port" className="block text-xs font-medium text-[#98a4b5]">
                  Portfolio
                </label>
                <select
                  id="man-port"
                  value={manualPortId}
                  onChange={(e) => setManualPortId(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                >
                  {visiblePortfolios.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>

              {manualTab === 'trade' && (
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label htmlFor="man-act" className="block text-xs font-medium text-[#98a4b5]">
                      Action
                    </label>
                    <select
                      id="man-act"
                      value={manualAction}
                      onChange={(e) =>
                        setManualAction(
                          e.target.value as 'buy' | 'sell' | 'deposit' | 'withdraw' | 'dividend',
                        )
                      }
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                    >
                      <option value="buy">Buy / RSU Vest</option>
                      <option value="sell">Sell</option>
                      <option value="deposit">Cash Deposit</option>
                      <option value="withdraw">Cash Withdrawal</option>
                      <option value="dividend">Dividend</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="man-date" className="block text-xs font-medium text-[#98a4b5]">
                      Date
                    </label>
                    <input
                      id="man-date"
                      type="date"
                      value={manualDate}
                      onChange={(e) => setManualDate(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                    />
                  </div>
                </div>
              )}

              {(manualTab === 'holding' ||
                (manualAction !== 'deposit' && manualAction !== 'withdraw')) && (
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label htmlFor="man-tk" className="block text-xs font-medium text-[#98a4b5]">
                      Ticker
                    </label>
                    <input
                      id="man-tk"
                      placeholder="e.g. AAPL, VUAG.L"
                      value={manualTicker}
                      onChange={(e) => setManualTicker(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm uppercase text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                  <div>
                    <label htmlFor="man-name" className="block text-xs font-medium text-[#98a4b5]">
                      Name (optional)
                    </label>
                    <input
                      id="man-name"
                      placeholder="Apple Inc."
                      value={manualName}
                      onChange={(e) => setManualName(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                </div>
              )}

              {manualTab === 'trade' &&
              (manualAction === 'deposit' ||
                manualAction === 'withdraw' ||
                manualAction === 'dividend') ? (
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label htmlFor="man-tot" className="block text-xs font-medium text-[#98a4b5]">
                      Amount
                    </label>
                    <input
                      id="man-tot"
                      type="number"
                      step="0.01"
                      min="0.01"
                      placeholder="0.00"
                      value={manualTotal}
                      onChange={(e) => setManualTotal(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                  <div>
                    <label htmlFor="man-curr" className="block text-xs font-medium text-[#98a4b5]">
                      Currency
                    </label>
                    <select
                      id="man-curr"
                      value={manualCurr}
                      onChange={(e) => setManualCurr(e.target.value as CurrencyCode)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7]"
                    >
                      <option value="GBP">GBP (£)</option>
                      <option value="USD">USD ($)</option>
                      <option value="INR">INR (₹)</option>
                    </select>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label htmlFor="man-sh" className="block text-xs font-medium text-[#98a4b5]">
                      Shares
                    </label>
                    <input
                      id="man-sh"
                      type="number"
                      step="any"
                      min="0.0001"
                      placeholder="10"
                      value={manualShares}
                      onChange={(e) => setManualShares(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                  <div>
                    <label htmlFor="man-px" className="block text-xs font-medium text-[#98a4b5]">
                      {manualTab === 'holding' ? 'Avg Cost' : 'Price'}
                    </label>
                    <input
                      id="man-px"
                      type="number"
                      step="any"
                      min="0"
                      placeholder="150.00"
                      value={manualPrice}
                      onChange={(e) => setManualPrice(e.target.value)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-sm tabular-nums text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                    />
                  </div>
                  <div>
                    <label htmlFor="man-curr2" className="block text-xs font-medium text-[#98a4b5]">
                      Currency
                    </label>
                    <select
                      id="man-curr2"
                      value={manualCurr}
                      onChange={(e) => setManualCurr(e.target.value as CurrencyCode)}
                      className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2 py-2 text-sm text-[#f3f5f7]"
                    >
                      <option value="USD">USD</option>
                      <option value="GBP">GBP</option>
                      <option value="INR">INR</option>
                    </select>
                  </div>
                </div>
              )}

              {manualError && (
                <p role="alert" className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]">
                  {manualError}
                </p>
              )}

              <button
                type="submit"
                disabled={savingManual}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] disabled:opacity-60"
              >
                {savingManual
                  ? 'Saving...'
                  : manualTab === 'holding'
                    ? 'Save Holding'
                    : 'Record Trade'}
              </button>
            </form>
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
                <p
                  role="alert"
                  className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]"
                >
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
