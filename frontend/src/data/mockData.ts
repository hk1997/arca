export type CurrencyCode = 'GBP' | 'USD' | 'INR'
export type ViewScope = 'household' | 'solo'
export type TabId = 'home' | 'wealth' | 'spend' | 'invest' | 'brain' | 'documents' | 'hub'

export const CURRENCY_SYMBOL: Record<CurrencyCode, string> = {
  GBP: '£',
  USD: '$',
  INR: '₹',
}

// Base rates relative to 1 GBP (updated dynamically from /api/v1/fx when live)
export const FX_FROM_GBP: Record<CurrencyCode, number> = {
  GBP: 1,
  USD: 1.31,
  INR: 121.8,
}

export function setLiveFxRates(rates: Partial<Record<CurrencyCode, number>>): void {
  if (rates.USD && rates.USD > 0) FX_FROM_GBP.USD = rates.USD
  if (rates.INR && rates.INR > 0) FX_FROM_GBP.INR = rates.INR
}

export function convertCurrency(
  amount: number,
  from: CurrencyCode,
  to: CurrencyCode,
): number {
  if (from === to) return amount
  const inGbp = amount / FX_FROM_GBP[from]
  return inGbp * FX_FROM_GBP[to]
}

export function formatMoney(
  amount: number,
  currency: CurrencyCode,
  options?: { compact?: boolean; signed?: boolean },
): string {
  const abs = Math.abs(amount)
  const sign = amount < 0 ? '-' : options?.signed && amount > 0 ? '+' : ''
  const locale = currency === 'INR' ? 'en-IN' : 'en-GB'
  const formatted = new Intl.NumberFormat(locale, {
    notation: options?.compact ? 'compact' : 'standard',
    maximumFractionDigits: options?.compact ? 1 : abs >= 1000 ? 0 : 2,
    minimumFractionDigits: !options?.compact && abs < 1000 && abs % 1 !== 0 ? 2 : 0,
  }).format(abs)
  return `${sign}${CURRENCY_SYMBOL[currency]}${formatted}`
}

export function formatRelativeFreshness(
  iso?: string,
  fallback = 'Synced',
): { label: string; isStale: boolean } {
  if (!iso) return { label: fallback, isStale: false }
  const ts = Date.parse(iso)
  if (!Number.isFinite(ts)) return { label: fallback, isStale: false }
  const diffDays = Math.floor((Date.now() - ts) / 86_400_000)
  if (diffDays <= 0) return { label: 'Updated today', isStale: false }
  if (diffDays === 1) return { label: 'Updated 1d ago', isStale: false }
  if (diffDays > 30) return { label: `Stale · ${diffDays}d ago`, isStale: true }
  return { label: `Updated ${diffDays}d ago`, isStale: false }
}

export type CommodityType = 'gold_24k' | 'gold_22k' | 'gold_18k' | 'silver'

export interface CommodityPriceInfo {
  label: string
  ticker: string
  purity: number
  perGramUsd: number
  perGramGbp: number
  perGramInr: number
  spotOzUsd: number
  dayChangePct: number
}

export type CommodityPriceMap = Record<CommodityType, CommodityPriceInfo>

export const DEFAULT_COMMODITY_PRICES: CommodityPriceMap = {
  gold_24k: {
    label: 'Physical Gold 24K',
    ticker: 'GC=F',
    purity: 1,
    perGramUsd: 117.95,
    perGramGbp: 89.88,
    perGramInr: 10968,
    spotOzUsd: 3668.5,
    dayChangePct: 0.47,
  },
  gold_22k: {
    label: 'Physical Gold 22K',
    ticker: 'GC=F',
    purity: 0.9167,
    perGramUsd: 108.12,
    perGramGbp: 82.39,
    perGramInr: 10054,
    spotOzUsd: 3668.5,
    dayChangePct: 0.47,
  },
  gold_18k: {
    label: 'Physical Gold 18K',
    ticker: 'GC=F',
    purity: 0.75,
    perGramUsd: 88.46,
    perGramGbp: 67.41,
    perGramInr: 8226,
    spotOzUsd: 3668.5,
    dayChangePct: 0.47,
  },
  silver: {
    label: 'Physical Silver',
    ticker: 'SI=F',
    purity: 1,
    perGramUsd: 1.41,
    perGramGbp: 1.07,
    perGramInr: 131,
    spotOzUsd: 43.7,
    dayChangePct: 1.29,
  },
}

export function getCommodityUnitPrice(
  type: CommodityType,
  currency: CurrencyCode,
  prices: CommodityPriceMap,
): number {
  const info = prices[type]
  if (!info) return 0
  if (currency === 'USD') return info.perGramUsd
  if (currency === 'INR') return info.perGramInr
  return info.perGramGbp
}

export interface AccountItem {
  id: string
  name: string
  institution: string
  classification: 'asset' | 'liability'
  accountClass: 'cash' | 'brokerage' | 'pension' | 'property' | 'gold' | 'credit_card' | 'loan'
  balance: number
  currency: CurrencyCode
  commodityType?: CommodityType
  weightGrams?: number
  costBasis?: number
  liveUnitPrice?: number
  dayChangePct?: number
  owner: 'me' | 'partner'
  ownerName?: string
  updatedLabel: string
  updatedAt?: string
}

export interface NetWorthPoint {
  date: string
  totalAssetsGbp: number
  totalLiabilitiesGbp: number
  netWorthGbp: number
}

export interface MonthlyBudget {
  monthlyLimitGbp: number
  categoryLimitsGbp: Record<string, number>
}

export interface MonthlyDigest {
  hasDigest: boolean
  month?: string
  prevMonth?: string | null
  spendGbp?: number
  prevSpendGbp?: number
  spendMomPct?: number | null
  jointSpendGbp?: number
  topCategories?: Array<{ category: string; amountGbp: number }>
  netWorthGbp?: number
  totalAssetsGbp?: number
  totalLiabilitiesGbp?: number
  goalsCount?: number
  generatedAt?: string
}

export interface AccountTransaction {
  id: string
  accountId: string
  date: string
  description: string
  category: string
  amount: number
  type: 'income' | 'expense' | 'transfer_in' | 'transfer_out'
}

export interface ExpenseItem {
  id: string
  date: string
  month: string
  merchant: string
  category: string
  amountGbp: number
  isJoint: boolean
  isRefund?: boolean
  entryType?: 'expense' | 'credit'
  owner: 'me' | 'partner'
  ownerName?: string
  uncategorized?: boolean
}

export interface CategoryRule {
  id: string
  pattern: string
  category: string
  matches: number
}

export interface PortfolioHolding {
  id: string
  portfolioId: string
  ticker: string
  name: string
  market: 'US' | 'UK' | 'IN'
  shares: number
  avgCost: number
  price: number
  currency: CurrencyCode
  dayChangePct: number
  sector: string
}

export interface PortfolioSummary {
  id: string
  name: string
  broker: string
  owner: 'me' | 'partner'
  ownerName?: string
  realizedPnlGbp: number
  dividendsYtdGbp: number
}

export interface GoalLinkedSource {
  id: string
  kind: 'account' | 'portfolio'
  name: string
  valueGbp: number
}

export interface FinancialGoal {
  id: string
  title: string
  category: string
  targetGbp: number
  currentGbp: number
  effectiveCurrentGbp?: number
  targetDate: string
  linkedLabel: string
  linkedAccountIds?: string[]
  linkedPortfolioIds?: string[]
  linkedSources?: GoalLinkedSource[]
  isShared: boolean
  monthlyContributionGbp: number
}

export interface AutomationJob {
  id: string
  name: string
  schedule: string
  description: string
  enabled: boolean
  lastRun: string
  status: 'healthy' | 'paused'
}

export const NET_WORTH_SERIES: Record<'1M' | '3M' | '1Y' | 'ALL', { labels: string[]; valuesGbp: number[] }> = {
  '1M': {
    labels: ['1 Nov', '8 Nov', '15 Nov', '22 Nov', '27 Nov'],
    valuesGbp: [140200, 141050, 140880, 142100, 143420],
  },
  '3M': {
    labels: ['Sep', 'Mid Sep', 'Oct', 'Mid Oct', 'Nov', 'Now'],
    valuesGbp: [134500, 136100, 137800, 139400, 141050, 143420],
  },
  '1Y': {
    labels: ['Dec', 'Feb', 'Apr', 'Jun', 'Aug', 'Oct', 'Now'],
    valuesGbp: [112400, 117900, 121300, 126800, 132100, 138400, 143420],
  },
  ALL: {
    labels: ['2023', '2024', '2025', '2026'],
    valuesGbp: [68000, 94500, 119200, 143420],
  },
}

export const INITIAL_ACCOUNTS: AccountItem[] = [
  {
    id: 'acc-1',
    name: 'Monzo Joint',
    institution: 'Monzo',
    classification: 'asset',
    accountClass: 'cash',
    balance: 6420,
    currency: 'GBP',
    owner: 'me',
    updatedLabel: '2h ago',
  },
  {
    id: 'acc-2',
    name: 'HSBC Savings',
    institution: 'HSBC UK',
    classification: 'asset',
    accountClass: 'cash',
    balance: 18500,
    currency: 'GBP',
    owner: 'me',
    updatedLabel: 'Today',
  },
  {
    id: 'acc-3',
    name: 'SBI NRE/NRO',
    institution: 'State Bank of India',
    classification: 'asset',
    accountClass: 'cash',
    balance: 1480000,
    currency: 'INR',
    owner: 'me',
    updatedLabel: 'Yesterday',
  },
  {
    id: 'acc-4',
    name: 'Trading 212 ISA',
    institution: 'Trading 212',
    classification: 'asset',
    accountClass: 'brokerage',
    balance: 44850,
    currency: 'GBP',
    owner: 'me',
    updatedLabel: 'Live',
  },
  {
    id: 'acc-5',
    name: 'Schwab Equity Awards',
    institution: 'Charles Schwab',
    classification: 'asset',
    accountClass: 'brokerage',
    balance: 48200,
    currency: 'USD',
    owner: 'me',
    updatedLabel: 'Live',
  },
  {
    id: 'acc-6',
    name: 'Workplace Pension',
    institution: 'Aviva',
    classification: 'asset',
    accountClass: 'pension',
    balance: 26300,
    currency: 'GBP',
    owner: 'partner',
    updatedLabel: '5d ago',
  },
  {
    id: 'acc-7',
    name: 'Amex Preferred',
    institution: 'American Express',
    classification: 'liability',
    accountClass: 'credit_card',
    balance: 1480,
    currency: 'GBP',
    owner: 'me',
    updatedLabel: 'Today',
  },
]

export const INITIAL_ACCOUNT_TXNS: AccountTransaction[] = [
  { id: 'at-1', accountId: 'acc-1', date: '2026-11-26', description: 'Waitrose Groceries', category: 'Groceries', amount: -84.2, type: 'expense' },
  { id: 'at-2', accountId: 'acc-1', date: '2026-11-25', description: 'Monthly Joint Top-Up', category: 'Transfer', amount: 1500, type: 'transfer_in' },
  { id: 'at-3', accountId: 'acc-2', date: '2026-11-25', description: 'Transfer to Monzo Joint', category: 'Transfer', amount: -1500, type: 'transfer_out' },
  { id: 'at-4', accountId: 'acc-2', date: '2026-11-24', description: 'Monthly Salary', category: 'Salary', amount: 5250, type: 'income' },
  { id: 'at-5', accountId: 'acc-7', date: '2026-11-26', description: 'TfL Underground', category: 'Transport', amount: -14.8, type: 'expense' },
]

export const INITIAL_EXPENSES: ExpenseItem[] = [
  { id: 'exp-1', date: '2026-11-27', month: '2026-11', merchant: 'Sainsbury’s Local', category: 'Groceries', amountGbp: 52.4, isJoint: true, owner: 'me' },
  { id: 'exp-2', date: '2026-11-26', month: '2026-11', merchant: 'Octopus Energy', category: 'Utilities', amountGbp: 148.0, isJoint: true, owner: 'me' },
  { id: 'exp-3', date: '2026-11-25', month: '2026-11', merchant: 'Dishoom Shoreditch', category: 'Dining', amountGbp: 76.5, isJoint: true, owner: 'partner' },
  { id: 'exp-4', date: '2026-11-24', month: '2026-11', merchant: 'TfL Travel Cap', category: 'Transport', amountGbp: 38.4, isJoint: false, owner: 'me' },
  { id: 'exp-5', date: '2026-11-22', month: '2026-11', merchant: 'Flat Rent — Canary Wharf', category: 'Housing', amountGbp: 1850.0, isJoint: true, owner: 'me' },
  { id: 'exp-6', date: '2026-11-21', month: '2026-11', merchant: 'Third Space Gym', category: 'Health', amountGbp: 115.0, isJoint: false, owner: 'me' },
  { id: 'exp-7', date: '2026-11-27', month: '2026-11', merchant: 'AMZN MKTP UK*8F21', category: 'Uncategorized', amountGbp: 41.99, isJoint: false, owner: 'me', uncategorized: true },
  { id: 'exp-8', date: '2026-11-26', month: '2026-11', merchant: 'PRET A MANGER 402', category: 'Uncategorized', amountGbp: 9.45, isJoint: false, owner: 'me', uncategorized: true },
  { id: 'exp-9', date: '2026-10-28', month: '2026-10', merchant: 'Flat Rent — Canary Wharf', category: 'Housing', amountGbp: 1850.0, isJoint: true, owner: 'me' },
  { id: 'exp-10', date: '2026-10-19', month: '2026-10', merchant: 'Waitrose & Partners', category: 'Groceries', amountGbp: 312.8, isJoint: true, owner: 'partner' },
]

export const INITIAL_RULES: CategoryRule[] = [
  { id: 'r-1', pattern: 'SAINSBURY|WAITROSE|TESCO', category: 'Groceries', matches: 42 },
  { id: 'r-2', pattern: 'TFL|UBER|TRAINLINE', category: 'Transport', matches: 31 },
  { id: 'r-3', pattern: 'OCTOPUS|THAMES WATER', category: 'Utilities', matches: 14 },
  { id: 'r-4', pattern: 'DISHOOM|NANDO|PRET', category: 'Dining', matches: 19 },
]

export const PORTFOLIOS: PortfolioSummary[] = [
  { id: 'port-t212', name: 'Trading 212 ISA', broker: 'Trading 212', owner: 'me', realizedPnlGbp: 3240, dividendsYtdGbp: 685 },
  { id: 'port-schwab', name: 'Schwab Equity', broker: 'Charles Schwab', owner: 'me', realizedPnlGbp: 5120, dividendsYtdGbp: 420 },
  { id: 'port-india', name: 'India Core', broker: 'Zerodha', owner: 'partner', realizedPnlGbp: 1180, dividendsYtdGbp: 210 },
]

export const INITIAL_HOLDINGS: PortfolioHolding[] = [
  { id: 'h-1', portfolioId: 'port-t212', ticker: 'VUAG.L', name: 'Vanguard S&P 500 Acc', market: 'UK', shares: 310, avgCost: 78.4, price: 91.2, currency: 'GBP', dayChangePct: 0.74, sector: 'ETF' },
  { id: 'h-2', portfolioId: 'port-t212', ticker: 'MSFT', name: 'Microsoft Corp', market: 'US', shares: 24, avgCost: 372.0, price: 438.5, currency: 'USD', dayChangePct: 1.32, sector: 'Tech' },
  { id: 'h-3', portfolioId: 'port-t212', ticker: 'AZN.L', name: 'AstraZeneca PLC', market: 'UK', shares: 65, avgCost: 108.5, price: 116.8, currency: 'GBP', dayChangePct: -0.41, sector: 'Healthcare' },
  { id: 'h-4', portfolioId: 'port-schwab', ticker: 'NVDA', name: 'NVIDIA Corp', market: 'US', shares: 165, avgCost: 92.0, price: 142.6, currency: 'USD', dayChangePct: 2.18, sector: 'Semiconductors' },
  { id: 'h-5', portfolioId: 'port-schwab', ticker: 'GOOGL', name: 'Alphabet Inc', market: 'US', shares: 135, avgCost: 148.0, price: 183.4, currency: 'USD', dayChangePct: 0.56, sector: 'Tech' },
  { id: 'h-6', portfolioId: 'port-india', ticker: 'HDFCBANK.NS', name: 'HDFC Bank Ltd', market: 'IN', shares: 420, avgCost: 1540, price: 1745, currency: 'INR', dayChangePct: 0.92, sector: 'Financials' },
]

export const BENCHMARK_SERIES = {
  labels: ['Jan', 'Mar', 'May', 'Jul', 'Sep', 'Nov'],
  arca: [100, 105.2, 109.8, 114.6, 118.4, 124.2],
  sp500: [100, 104.0, 107.1, 111.5, 114.2, 119.1],
  ftse100: [100, 101.8, 103.5, 104.2, 106.0, 108.4],
}

export const INITIAL_GOALS: FinancialGoal[] = [
  {
    id: 'g-1',
    title: 'London Flat Deposit',
    category: 'Housing',
    targetGbp: 85000,
    currentGbp: 56400,
    targetDate: '2028-06-01',
    linkedLabel: 'Trading 212 ISA + HSBC Savings',
    linkedAccountIds: ['acc-2'],
    linkedPortfolioIds: ['port-t212'],
    isShared: true,
    monthlyContributionGbp: 1600,
  },
  {
    id: 'g-2',
    title: '6-Month Emergency Buffer',
    category: 'Safety Net',
    targetGbp: 20000,
    currentGbp: 18500,
    targetDate: '2027-02-01',
    linkedLabel: 'HSBC Savings',
    linkedAccountIds: ['acc-2'],
    linkedPortfolioIds: [],
    isShared: true,
    monthlyContributionGbp: 500,
  },
  {
    id: 'g-3',
    title: 'Japan Autumn Trip',
    category: 'Travel',
    targetGbp: 6500,
    currentGbp: 3900,
    targetDate: '2027-10-01',
    linkedLabel: 'Manual',
    linkedAccountIds: [],
    linkedPortfolioIds: [],
    isShared: true,
    monthlyContributionGbp: 300,
  },
]

export const INITIAL_AUTOMATIONS: AutomationJob[] = [
  {
    id: 'auto-1',
    name: 'Nightly Net Worth Snapshot',
    schedule: 'Daily · 23:59 UTC',
    description: 'Captures all accounts & live portfolio valuations into DynamoDB time-series.',
    enabled: true,
    lastRun: 'Last night · 23:59',
    status: 'healthy',
  },
  {
    id: 'auto-2',
    name: 'Live FX & Market Quote Cache',
    schedule: 'On-demand · 15m TTL',
    description: 'Caches GBP/USD/INR FX and ticker quotes in DynamoDB TTL without Redis.',
    enabled: true,
    lastRun: '4 mins ago',
    status: 'healthy',
  },
  {
    id: 'auto-3',
    name: 'Monthly Wealth & Spend Digest',
    schedule: '1st of month · 09:00 UTC',
    description: 'Sends household cashflow, category deltas, and portfolio recap via AWS SES.',
    enabled: true,
    lastRun: '1 Nov · 09:00',
    status: 'healthy',
  },
  {
    id: 'auto-4',
    name: 'Auto-Categorize Imported CSVs',
    schedule: 'On upload',
    description: 'Applies your regex rules automatically whenever bank statements are imported.',
    enabled: true,
    lastRun: 'Yesterday',
    status: 'healthy',
  },
]

// ── Second Brain (Unified Knowledge Base) ─────────────────────────────────────

export type BrainItemType = 'memory' | 'todo' | 'workout' | 'note'
export type BrainStatus = 'active' | 'open' | 'done' | 'archived'
export type BrainVisibility = 'solo' | 'household'

export interface BrainExercise {
  name: string
  sets?: number
  reps?: number
  weight_kg?: number
  distance_km?: number
  duration_sec?: number
  notes?: string
}

export interface BrainItem {
  id: string
  type: BrainItemType
  title: string
  content: string
  status: BrainStatus
  date?: string | null
  pinned: boolean
  tags: string[]
  searchKeywords: string[]
  visibility: BrainVisibility
  source: 'web' | 'gemini' | 'cli' | 'mcp' | 'whatsapp'
  metadata: Record<string, unknown>
  ownerId?: string
  createdAt?: string
  updatedAt?: string
  completedAt?: string
}

export interface BrainWorkoutPr {
  exercise: string
  max_weight_kg?: number | null
  best_reps?: number | null
  best_sets?: number | null
  max_distance_km?: number | null
  sessions: number
  last_date: string
}

export interface BrainWorkoutStats {
  total_workouts: number
  workouts_7d: number
  workouts_30d: number
  current_streak_days: number
  best_streak_days: number
  exercise_prs: BrainWorkoutPr[]
}

export const EMPTY_WORKOUT_STATS: BrainWorkoutStats = {
  total_workouts: 0,
  workouts_7d: 0,
  workouts_30d: 0,
  current_streak_days: 0,
  best_streak_days: 0,
  exercise_prs: [],
}

export const INITIAL_BRAIN_ITEMS: BrainItem[] = [
  {
    id: 'br_demo_mem1',
    type: 'memory',
    title: 'UK Passport & Travel Docs',
    content: 'Passport valid until Nov 2031. Always book aisle seats on long-haul flights.',
    status: 'active',
    date: '2026-11-28',
    pinned: true,
    tags: ['travel', 'admin'],
    searchKeywords: ['documents', 'id', 'expiry', 'flights', 'visa'],
    visibility: 'solo',
    source: 'gemini',
    metadata: {},
  },
  {
    id: 'br_demo_mem2',
    type: 'memory',
    title: 'Boiler & Utility Info',
    content: 'Annual boiler service due every October. Octopus Energy tariff resets April.',
    status: 'active',
    date: '2026-11-20',
    pinned: true,
    tags: ['home', 'utilities'],
    searchKeywords: ['heating', 'maintenance', 'electricity', 'flat'],
    visibility: 'household',
    source: 'web',
    metadata: {},
  },
  {
    id: 'br_demo_todo1',
    type: 'todo',
    title: 'Check-in EasyJet Winter Trip',
    content: 'Select seats together 48 hours before departure',
    status: 'open',
    date: '2026-12-03',
    pinned: false,
    tags: ['winter-trip', 'travel'],
    searchKeywords: ['flight', 'boarding', 'airport'],
    visibility: 'household',
    source: 'gemini',
    metadata: { priority: 'high' },
  },
  {
    id: 'br_demo_todo2',
    type: 'todo',
    title: 'Renew gym locker & order whey protein',
    content: 'Vanilla or unflavoured 2.5kg pouch',
    status: 'open',
    date: '2026-12-05',
    pinned: false,
    tags: ['gym', 'health'],
    searchKeywords: ['supplements', 'fitness'],
    visibility: 'solo',
    source: 'web',
    metadata: { priority: 'medium' },
  },
  {
    id: 'br_demo_todo3',
    type: 'todo',
    title: 'Sort old desk cables & archive paper receipts',
    content: 'Unlinked admin chore surfaced by Alignment Lens Orphan Work Detection.',
    status: 'open',
    date: '2026-11-15',
    pinned: false,
    tags: ['admin'],
    searchKeywords: ['desk', 'cables', 'receipts', 'clutter'],
    visibility: 'solo',
    source: 'web',
    metadata: { priority: 'low', deferral_count: 2 },
  },
  {
    id: 'br_demo_w1',
    type: 'workout',
    title: 'Push Day (Chest & Shoulders)',
    content: 'Felt strong on top set; move to 75kg next session.',
    status: 'active',
    date: new Date().toISOString().slice(0, 10),
    pinned: false,
    tags: ['gym', 'push'],
    searchKeywords: ['chest', 'bench', 'triceps', 'strength'],
    visibility: 'solo',
    source: 'gemini',
    metadata: {
      workout_type: 'strength',
      duration_min: 48,
      rpe: 8,
      exercises: [
        { name: 'Bench Press', sets: 3, reps: 8, weight_kg: 72.5 },
        { name: 'Incline DB Press', sets: 3, reps: 10, weight_kg: 24 },
        { name: 'Lateral Raises', sets: 4, reps: 15, weight_kg: 10 },
      ],
    },
  },
]

// ── Goal Mind Map (Living Goal Graph & Telemetry Lens) ────────────────────────

export type GoalNodeTier = 'core' | 'pillar' | 'milestone' | 'leaf'
export type GoalNodeStatus = 'active' | 'completed' | 'paused' | 'archived'
export type GoalBindingKind =
  | 'financial_goal'
  | 'account'
  | 'portfolio'
  | 'net_worth'
  | 'workout_pr'
  | 'workout_metric'
  | 'brain_todo'
  | 'brain_memory'
export type GoalBindingMetric =
  | 'balance'
  | 'value'
  | 'progress'
  | 'max_weight_kg'
  | 'max_distance_km'
  | 'workouts_7d'
  | 'workouts_30d'
  | 'current_streak_days'
  | 'total_workouts'
  | 'completion'
export type GoalMapLens = 'telemetry' | 'focus' | 'alignment'
export type GoalHealthStatus = 'green' | 'amber' | 'red' | 'neutral'
export type GoalFrictionLevel = 'low' | 'medium' | 'high'
export type FocusSprintStatus = 'completed' | 'aborted'
export type UltradianLoadStatus = 'optimal' | 'caution' | 'overloaded'
export type GoalPillarState = 'active' | 'maintenance' | 'archived'
export type GoalIndicatorType = 'lagging' | 'leading' | 'unclassified'
export type OrphanResolveAction = 'link' | 'defer' | 'archive'

export interface TradeOffGateActivePillar {
  id: string
  title: string
  visibility: BrainVisibility
}

export interface TradeOffGatePayload {
  code: 'TRADE_OFF_GATE_REQUIRED'
  message: string
  activePillarCap: number
  activePillarCount: number
  activePillars: TradeOffGateActivePillar[]
}

export interface PillarAllocationSummary {
  id: string
  title: string
  pillarState: GoalPillarState
  health: GoalHealthStatus
  progressPct: number | null
  activeMilestones: number
  activeLeaves: number
  openLinkedTodos: number
  overallocated: boolean
  warnings: string[]
  overrideRationale?: string | null
}

export interface UnwiredLaggingMilestone {
  id: string
  title: string
  parentId: string | null
  pillarId: string | null
  pillarTitle: string | null
  indicatorType: GoalIndicatorType
  health: GoalHealthStatus
  progressPct: number | null
  dueDate: string | null
  reason: string
}

export interface OrphanTodoItem {
  id: string
  title: string
  content: string
  date: string | null
  isOverdue: boolean
  priority: 'low' | 'medium' | 'high'
  tags: string[]
  visibility: BrainVisibility
  deferralCount: number
}

export interface WeeklyOrphanSweep {
  sweptAt: string
  openTodosCount: number
  linkedTodosCount: number
  orphanCount: number
  orphanRatioPct: number
  orphanIds: string[]
}

export interface TradeOffAuditEntry {
  id: string
  actorId?: string
  action: 'swap_to_maintenance' | 'explicit_override'
  activatedPillarId: string
  activatedPillarTitle: string
  demotedPillarId: string | null
  demotedPillarTitle: string | null
  rationale: string
  activeCountAfter: number
  createdAt: string
}

export interface GoalAlignmentAudit {
  scope: ViewScope
  currency: CurrencyCode
  alignmentScore: number
  branchAllocation: {
    activePillarCap: number
    activeCount: number
    maintenanceCount: number
    archivedCount: number
    overCap: boolean
    activePillars: PillarAllocationSummary[]
    maintenancePillars: PillarAllocationSummary[]
    archivedPillars: Array<{
      id: string
      title: string
      pillarState: GoalPillarState
      health: GoalHealthStatus
      progressPct: number | null
    }>
    overallocatedPillars: PillarAllocationSummary[]
    capacityWarnings: string[]
  }
  indicatorAudit: {
    wiredLaggingCount: number
    unwiredLaggingCount: number
    leadingMilestoneCount: number
    unwiredLaggingMilestones: UnwiredLaggingMilestone[]
  }
  orphanWork: {
    openTodosCount: number
    linkedTodosCount: number
    orphanCount: number
    orphanRatioPct: number
    orphanTodos: OrphanTodoItem[]
    latestWeeklySweep: WeeklyOrphanSweep | null
  }
  tradeOffHistory: TradeOffAuditEntry[]
  computedAt: string
}

export interface ExecutiveReviewFlaggedMilestone {
  id: string
  title: string
  pillarTitle: string | null
  status: GoalNodeStatus
  health: GoalHealthStatus
  progressPct: number | null
  dueDate: string | null
  deferralCount: number
  reasons: string[]
}

export interface ExecutiveReviewFlaggedTodo {
  id: string
  title: string
  date: string | null
  deferralCount: number
  reasons: string[]
}

export interface ExecutiveReviewMemo {
  id: string
  quarter: string
  scope: ViewScope
  currency: CurrencyCode
  alignmentScore: number
  metrics: {
    overallProgressPct: number
    alignmentScore: number
    activePillarCount: number
    activePillarCap: number
    maintenancePillarCount: number
    overallocatedPillarCount: number
    porterOverridesCount: number
    unwiredLaggingCount: number
    orphanTodoCount: number
    orphanRatioPct: number
    flaggedMilestonesCount: number
    flaggedTodosCount: number
    focusSprints90d: number
    focusHours90d: number
    workouts30d: number
  }
  flaggedMilestones: ExecutiveReviewFlaggedMilestone[]
  flaggedTodos: ExecutiveReviewFlaggedTodo[]
  overallocatedPillars: PillarAllocationSummary[]
  capacityWarnings: string[]
  doubleLoopQuestions: string[]
  markdownMemo: string
  brainItemId: string | null
  createdAt: string
}

export interface FocusReinforcement {
  triggered: boolean
  cueType: 'milestone_breakthrough' | 'friction_mastery' | 'deep_focus_pulse' | null
  message: string | null
}

export interface FocusSprint {
  id: string
  ownerId?: string
  visibility: BrainVisibility
  nodeId: string
  nodeTitle: string
  parentMilestoneId?: string | null
  date: string
  startedAt?: string
  completedAt?: string
  plannedMinutes: number
  durationMinutes: number
  status: FocusSprintStatus
  frictionLevel: GoalFrictionLevel
  effortRpe: number | null
  frictionNote: string
  reinforcementTriggered: boolean
  reinforcementCueType?: string | null
  reinforcementMessage?: string | null
  createdAt?: string
}

export interface DailyUltradianLoad {
  date: string
  completedSprints: number
  focusMinutes: number
  scheduledHighFrictionLeaves: number
  remainingScheduledBouts: number
  deepCognitiveBouts: number
  brainWorkouts: number
  totalLoadBouts: number
  loadStatus: UltradianLoadStatus
  nudge: string | null
  scheduledNodes: Array<{
    id: string
    title: string
    estimatedSprints: number
    remainingSprints: number
  }>
}

export interface FocusPeakHour {
  hour: number
  label: string
  count: number
  avgRpe: number | null
}

export interface FocusFrictionLog {
  sprintId: string
  nodeId: string
  nodeTitle: string
  date: string
  durationMinutes: number
  status: FocusSprintStatus
  effortRpe: number | null
  frictionNote: string
  reinforcementTriggered: boolean
}

export interface FocusTelemetry {
  scope: ViewScope
  windowDays: number
  targetDate: string
  summary: {
    totalSprints: number
    completedSprints: number
    abortedSprints: number
    completionRatePct: number
    totalFocusMinutes: number
    avgSprintMinutes: number
    avgEffortRpe: number | null
    reinforcementsTriggered: number
    workoutsInWindow: number
  }
  targetDayLoad: DailyUltradianLoad
  peakHours: FocusPeakHour[]
  frictionLogs: FocusFrictionLog[]
  dailyLoad: DailyUltradianLoad[]
  overloadedDays: DailyUltradianLoad[]
  recoveryNudge: string | null
  computedAt: string
}

export interface GoalNodeBinding {
  kind: GoalBindingKind
  entityId?: string | null
  exerciseName?: string | null
  metric?: GoalBindingMetric | null
  targetValue?: number | null
  currency?: CurrencyCode
  todoTag?: string | null
}

export interface GoalNodeTelemetry {
  source: 'binding' | 'rollup' | 'manual' | 'none'
  resolved: boolean
  bindingKind?: GoalBindingKind | null
  entityId?: string | null
  entityLabel?: string | null
  metric?: string | null
  currentValue?: number | null
  targetValue?: number | null
  unit?: string | null
  progressPct: number | null
  displayValue: string
  isCompleted: boolean
  visionExcerpt?: string | null
  warning?: string | null
}

export interface GoalMapNode {
  id: string
  ownerId?: string
  visibility: BrainVisibility
  tier: GoalNodeTier
  parentId: string | null
  title: string
  description: string
  status: GoalNodeStatus
  pillarState?: GoalPillarState
  indicatorType?: GoalIndicatorType
  deferralCount?: number
  lastProgressAt?: string | null
  overrideRationale?: string | null
  dueDate?: string | null
  sortOrder: number
  color?: string | null
  binding: GoalNodeBinding | null
  likelyFailurePoint?: string
  recoveryRule?: string
  frictionLevel?: GoalFrictionLevel
  scheduledDate?: string | null
  estimatedSprints?: number
  telemetry: GoalNodeTelemetry
  health: GoalHealthStatus
  childCount: number
  createdAt?: string
  updatedAt?: string
}

export interface GoalMapEdge {
  id: string
  source: string
  target: string
}

export interface GoalMapSummary {
  totalNodes: number
  countsByTier: Record<GoalNodeTier, number>
  pillarHealthCounts: Record<GoalHealthStatus, number>
  overallProgressPct: number
  completedLeaves: number
  totalLeaves: number
  activePillarCount?: number
  activePillarCap?: number
  maintenancePillarCount?: number
}

export interface GoalMapGraph {
  scope: ViewScope
  currency: CurrencyCode
  lens: GoalMapLens
  availableLenses: GoalMapLens[]
  nodes: GoalMapNode[]
  edges: GoalMapEdge[]
  summary: GoalMapSummary
  computedAt: string
}

export type StoredGoalMapNode = Omit<GoalMapNode, 'telemetry' | 'health' | 'childCount'>

export const INITIAL_GOAL_MAP_NODES: StoredGoalMapNode[] = [
  {
    id: 'gmn_demo_core',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'core',
    parentId: null,
    title: '2028 Financial Freedom & Peak Health',
    description: 'Build £250k resilient wealth, strong athletic baseline, and high-craft shipping.',
    status: 'active',
    dueDate: '2028-12-31',
    sortOrder: 0,
    color: '#38bdf8',
    binding: {
      kind: 'brain_memory',
      entityId: 'br_demo_mem1',
    },
  },
  {
    id: 'gmn_demo_p_wealth',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'pillar',
    parentId: 'gmn_demo_core',
    title: 'Wealth',
    description: 'Tax-efficient compounding & home deposit readiness.',
    status: 'active',
    pillarState: 'active',
    sortOrder: 0,
    color: '#22c58b',
    binding: null,
  },
  {
    id: 'gmn_demo_p_health',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'pillar',
    parentId: 'gmn_demo_core',
    title: 'Health',
    description: 'Consistent strength progression & recovery habits.',
    status: 'active',
    pillarState: 'active',
    sortOrder: 1,
    color: '#e5a54b',
    binding: null,
  },
  {
    id: 'gmn_demo_p_craft',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'pillar',
    parentId: 'gmn_demo_core',
    title: 'Craft',
    description: 'Deep work, Arca engineering, and high-leverage systems.',
    status: 'active',
    pillarState: 'active',
    sortOrder: 2,
    color: '#a855f7',
    binding: null,
  },
  {
    id: 'gmn_demo_m_deposit',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'milestone',
    parentId: 'gmn_demo_p_wealth',
    title: 'London Flat Deposit',
    description: 'Auto-synced from London Flat Deposit financial goal.',
    status: 'active',
    indicatorType: 'lagging',
    dueDate: '2028-06-01',
    sortOrder: 0,
    likelyFailurePoint: 'Unplanned travel or lifestyle creep dilutes monthly ISA transfers.',
    recoveryRule: 'Auto-sweep £1,600 on payday before discretionary spend and review variance on Sunday.',
    binding: {
      kind: 'financial_goal',
      entityId: 'g-1',
    },
  },
  {
    id: 'gmn_demo_m_buffer',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'milestone',
    parentId: 'gmn_demo_p_wealth',
    title: 'HSBC £20k Safety Buffer',
    description: 'Live balance of HSBC Savings toward £20k target.',
    status: 'active',
    indicatorType: 'lagging',
    deferralCount: 2,
    dueDate: '2027-06-01',
    sortOrder: 1,
    binding: {
      kind: 'account',
      entityId: 'acc-2',
      metric: 'balance',
      targetValue: 20000,
      currency: 'GBP',
    },
  },
  {
    id: 'gmn_demo_m_bench',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'milestone',
    parentId: 'gmn_demo_p_health',
    title: '80kg Bench Press PR',
    description: 'Tracked live from Second Brain workout logs.',
    status: 'active',
    indicatorType: 'lagging',
    dueDate: '2027-09-01',
    sortOrder: 0,
    binding: {
      kind: 'workout_pr',
      exerciseName: 'Bench Press',
      metric: 'max_weight_kg',
      targetValue: 80,
    },
  },
  {
    id: 'gmn_demo_m_weekly',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'milestone',
    parentId: 'gmn_demo_p_health',
    title: '4 Workouts / Week',
    description: 'Rolling 7-day training volume.',
    status: 'active',
    indicatorType: 'leading',
    sortOrder: 1,
    likelyFailurePoint: 'Back-to-back evening meetings cause skipped gym sessions.',
    recoveryRule: 'Drop immediately to a 25-minute morning kettlebell floor before 08:30 so cadence never breaks.',
    binding: {
      kind: 'workout_metric',
      metric: 'workouts_7d',
      targetValue: 4,
    },
  },
  {
    id: 'gmn_demo_m_ship',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'milestone',
    parentId: 'gmn_demo_p_craft',
    title: 'Ship Living Goal Graph',
    description: 'Deliver Phase 1 mind map & daily review ritual.',
    status: 'active',
    indicatorType: 'lagging',
    sortOrder: 0,
    likelyFailurePoint: 'Fragmented afternoon context-switching into Slack and minor UI polish.',
    recoveryRule: 'Enable Focus Lens, mute notifications for one 90m ultradian bout, and ship one vertical slice.',
    binding: null,
  },
  {
    id: 'gmn_demo_l_isa',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'leaf',
    parentId: 'gmn_demo_m_deposit',
    title: 'Automate £1,600 monthly ISA transfer',
    description: 'Completed standing order on 1st of month.',
    status: 'completed',
    sortOrder: 0,
    frictionLevel: 'low',
    estimatedSprints: 1,
    binding: null,
  },
  {
    id: 'gmn_demo_l_gym',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'leaf',
    parentId: 'gmn_demo_m_bench',
    title: 'Renew gym locker & protein',
    description: 'Wired directly to Second Brain todo.',
    status: 'active',
    sortOrder: 0,
    frictionLevel: 'low',
    estimatedSprints: 1,
    binding: {
      kind: 'brain_todo',
      entityId: 'br_demo_todo2',
    },
  },
  {
    id: 'gmn_demo_l_spec',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'leaf',
    parentId: 'gmn_demo_m_ship',
    title: 'Finalize Phase 1 telemetry spec',
    description: 'Ship core radial layout & telemetry lens.',
    status: 'completed',
    sortOrder: 0,
    frictionLevel: 'high',
    estimatedSprints: 1,
    binding: null,
  },
  {
    id: 'gmn_demo_l_review',
    ownerId: 'demo-user',
    visibility: 'solo',
    tier: 'leaf',
    parentId: 'gmn_demo_m_ship',
    title: 'Run Sunday goal graph review',
    description: '15-minute weekly pillar health check.',
    status: 'active',
    sortOrder: 1,
    frictionLevel: 'high',
    scheduledDate: new Date().toISOString().slice(0, 10),
    estimatedSprints: 1,
    binding: null,
  },
]

const DEMO_TODAY_ISO = new Date().toISOString().slice(0, 10)

export const INITIAL_FOCUS_SPRINTS: FocusSprint[] = [
  {
    id: 'fsp_demo_1',
    ownerId: 'demo-user',
    visibility: 'solo',
    nodeId: 'gmn_demo_l_spec',
    nodeTitle: 'Finalize Phase 1 telemetry spec',
    parentMilestoneId: 'gmn_demo_m_ship',
    date: DEMO_TODAY_ISO,
    startedAt: `${DEMO_TODAY_ISO}T08:30:00.000Z`,
    completedAt: `${DEMO_TODAY_ISO}T10:00:00.000Z`,
    plannedMinutes: 90,
    durationMinutes: 90,
    status: 'completed',
    frictionLevel: 'high',
    effortRpe: 8,
    frictionNote: 'Started sluggish before coffee; pushed through first 12 minutes of visual narrowing.',
    reinforcementTriggered: true,
    reinforcementCueType: 'friction_mastery',
    reinforcementMessage:
      'High-friction sprint completed despite resistance. Staying engaged during cognitive strain is the exact signal that drives dopaminergic adaptation.',
    createdAt: `${DEMO_TODAY_ISO}T10:00:00.000Z`,
  },
  {
    id: 'fsp_demo_2',
    ownerId: 'demo-user',
    visibility: 'solo',
    nodeId: 'gmn_demo_l_isa',
    nodeTitle: 'Automate £1,600 monthly ISA transfer',
    parentMilestoneId: 'gmn_demo_m_deposit',
    date: DEMO_TODAY_ISO,
    startedAt: `${DEMO_TODAY_ISO}T11:30:00.000Z`,
    completedAt: `${DEMO_TODAY_ISO}T12:15:00.000Z`,
    plannedMinutes: 45,
    durationMinutes: 45,
    status: 'completed',
    frictionLevel: 'low',
    effortRpe: 5,
    frictionNote: 'Cleared bank standing order in one focused bout.',
    reinforcementTriggered: false,
    reinforcementCueType: null,
    reinforcementMessage: null,
    createdAt: `${DEMO_TODAY_ISO}T12:15:00.000Z`,
  },
]

// ── Arca Document Hub (S3 + Facts-First Index) ────────────────────────────────

export type DocumentSensitivity = 'mcp_readable' | 'mcp_masked' | 'vault_only'
export type DocumentLifecycle = 'active' | 'expiring_soon' | 'expired' | 'archived'
export type DocumentFactValue = string | number | boolean

export interface DocumentItem {
  id: string
  ownerId: string
  title: string
  owner: string
  category: string
  taxYear: string
  lifecycle: DocumentLifecycle
  issuer: string
  issueDate: string | null
  expiryDate: string | null
  daysRemaining: number | null
  packets: string[]
  facts: Record<string, DocumentFactValue>
  summary: string
  searchKeywords: string[]
  s3Key: string
  filename: string
  mimeType: string
  sizeBytes: number
  sensitivity: DocumentSensitivity
  pinnedWallet: boolean
  verified: boolean
  extractionStatus: 'pending' | 'extracted' | 'failed' | 'manual'
  extractionProvider: 'gemini' | 'heuristic' | 'manual'
  extractionError?: string
  sourcePath?: string
  previewUrl: string | null
  downloadUrl: string | null
  createdAt: string
  updatedAt: string
}

export const DOCUMENT_OWNER_PRESETS = [
  'Hardik',
  'Saumya',
  'Household',
  'Ram Khandelwal',
  'Anuradha Khandelwal',
  'Mataji',
] as const

export const DOCUMENT_PARENTS_OWNERS = [
  'Ram Khandelwal',
  'Anuradha Khandelwal',
  'Mataji',
] as const

export const DOCUMENT_CATEGORY_PRESETS = [
  'Identity & Cards',
  'Immigration & Visas',
  'Tax & ITR',
  'Employment',
  'Health',
  'Housing & Bills',
  'Vehicles',
  'Education',
  'Other',
] as const

function isoDaysFromNow(deltaDays: number): string {
  const dt = new Date(Date.now() + deltaDays * 86_400_000)
  return dt.toISOString().slice(0, 10)
}

export function computeDocumentLifecycle(
  expiryDate: string | null,
  storedLifecycle?: DocumentLifecycle,
): { lifecycle: DocumentLifecycle; daysRemaining: number | null } {
  if (storedLifecycle === 'archived') {
    return { lifecycle: 'archived', daysRemaining: null }
  }
  if (!expiryDate) {
    return { lifecycle: 'active', daysRemaining: null }
  }
  const expMs = Date.parse(`${expiryDate.slice(0, 10)}T00:00:00Z`)
  if (!Number.isFinite(expMs)) {
    return { lifecycle: 'active', daysRemaining: null }
  }
  const todayStr = new Date().toISOString().slice(0, 10)
  const todayMs = Date.parse(`${todayStr}T00:00:00Z`)
  const days = Math.round((expMs - todayMs) / 86_400_000)
  if (days < 0) return { lifecycle: 'expired', daysRemaining: days }
  if (days <= 90) return { lifecycle: 'expiring_soon', daysRemaining: days }
  return { lifecycle: 'active', daysRemaining: days }
}

export const INITIAL_DOCUMENTS: DocumentItem[] = [
  {
    id: 'doc_demo_passport',
    ownerId: 'demo-user',
    title: 'Indian Passport — Hardik',
    owner: 'Hardik',
    category: 'Identity & Cards',
    taxYear: 'Evergreen',
    lifecycle: 'active',
    issuer: 'Ministry of External Affairs, India',
    issueDate: '2021-06-12',
    expiryDate: isoDaysFromNow(1600),
    daysRemaining: 1600,
    packets: ['ILR 2028 Pack'],
    facts: {
      passport_number: 'Z6284910',
      place_of_issue: 'Jaipur',
      nationality: 'Indian',
      dob: '1997-04-14',
    },
    summary: 'Primary international passport with UK Skilled Worker eVisa linked.',
    searchKeywords: ['passport', 'travel', 'hardik', 'id', 'ilr'],
    s3Key: 'docs/demo-hh/doc_demo_passport/hardik_passport.pdf',
    filename: 'hardik_passport.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 420_100,
    sensitivity: 'mcp_readable',
    pinnedWallet: true,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:00:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:00:00.000Z`,
  },
  {
    id: 'doc_demo_evisa',
    ownerId: 'demo-user',
    title: 'UK Skilled Worker eVisa',
    owner: 'Hardik',
    category: 'Immigration & Visas',
    taxYear: '2026-27',
    lifecycle: 'active',
    issuer: 'UK Home Office',
    issueDate: '2023-08-01',
    expiryDate: isoDaysFromNow(620),
    daysRemaining: 620,
    packets: ['ILR 2028 Pack'],
    facts: {
      ukvi_id: 'UKVI-9842-1120',
      visa_route: 'Skilled Worker',
      ni_number: 'QQ123456C',
      right_to_work: 'Full-time',
    },
    summary: 'Digital UKVI immigration status linked to passport Z6284910. Eligible for ILR in 2028.',
    searchKeywords: ['evisa', 'visa', 'brp', 'ilr', 'ukvi', 'share code', 'hardik'],
    s3Key: 'docs/demo-hh/doc_demo_evisa/hardik_uk_evisa.pdf',
    filename: 'hardik_uk_evisa.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 218_500,
    sensitivity: 'mcp_readable',
    pinnedWallet: true,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:05:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:05:00.000Z`,
  },
  {
    id: 'doc_demo_pan',
    ownerId: 'demo-user',
    title: 'PAN & Aadhaar Card Bundle',
    owner: 'Saumya',
    category: 'Identity & Cards',
    taxYear: 'Evergreen',
    lifecycle: 'active',
    issuer: 'Income Tax Department / UIDAI',
    issueDate: '2018-03-20',
    expiryDate: null,
    daysRemaining: null,
    packets: ['ITR 2024-25'],
    facts: {
      pan_number: 'ABCDE1234F',
      aadhaar_last4: '8921',
    },
    summary: 'Masked sensitivity example: MCP exposes last-4 digits and Arca UI link only.',
    searchKeywords: ['pan', 'aadhaar', 'saumya', 'kyc', 'tax'],
    s3Key: 'docs/demo-hh/doc_demo_pan/saumya_pan_aadhaar.pdf',
    filename: 'saumya_pan_aadhaar.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 310_400,
    sensitivity: 'mcp_masked',
    pinnedWallet: true,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:10:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:10:00.000Z`,
  },
  {
    id: 'doc_demo_sonet',
    ownerId: 'demo-user',
    title: 'Kia Sonet Comprehensive Insurance',
    owner: 'Ram Khandelwal',
    category: 'Vehicles',
    taxYear: '2026-27',
    lifecycle: 'expiring_soon',
    issuer: 'HDFC ERGO General Insurance',
    issueDate: isoDaysFromNow(-340),
    expiryDate: isoDaysFromNow(25),
    daysRemaining: 25,
    packets: ['Parents Essentials'],
    facts: {
      policy_number: 'HDFC-2309-88412',
      registration_number: 'RJ14-CX-4490',
      idv_inr: '890000',
      ncb_pct: '35%',
    },
    summary: 'Zero-dep + engine protect motor policy for Papa’s Kia Sonet. Renew before expiry.',
    searchKeywords: ['papa', 'ram', 'sonet', 'kia', 'car', 'insurance', 'motor', 'parents'],
    s3Key: 'docs/demo-hh/doc_demo_sonet/papa_kia_sonet_insurance.pdf',
    filename: 'papa_kia_sonet_insurance.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 512_000,
    sensitivity: 'mcp_readable',
    pinnedWallet: false,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:15:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:15:00.000Z`,
  },
  {
    id: 'doc_demo_health_mom',
    ownerId: 'demo-user',
    title: 'Family Floater Health e-Card',
    owner: 'Anuradha Khandelwal',
    category: 'Health',
    taxYear: '2026-27',
    lifecycle: 'expiring_soon',
    issuer: 'Niva Bupa Health Insurance',
    issueDate: isoDaysFromNow(-300),
    expiryDate: isoDaysFromNow(65),
    daysRemaining: 65,
    packets: ['Parents Essentials'],
    facts: {
      policy_number: 'NB-7741-90211',
      tpa_helpline: '1860-500-8888',
      sum_insured_inr: '2500000',
      members: 'Ram, Anuradha, Mataji',
    },
    summary: 'Cashless hospitalisation health e-Card covering Ram, Anuradha, and Mataji.',
    searchKeywords: ['mom', 'anuradha', 'papa', 'mataji', 'health', 'ecard', 'insurance', 'parents'],
    s3Key: 'docs/demo-hh/doc_demo_health_mom/parents_health_ecard.pdf',
    filename: 'parents_health_ecard.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 194_300,
    sensitivity: 'mcp_readable',
    pinnedWallet: true,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:20:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:20:00.000Z`,
  },
  {
    id: 'doc_demo_itr',
    ownerId: 'demo-user',
    title: 'ITR-V Acknowledgement FY 2024-25',
    owner: 'Household',
    category: 'Tax & ITR',
    taxYear: 'FY 2024-25',
    lifecycle: 'active',
    issuer: 'Income Tax Department India',
    issueDate: '2025-07-18',
    expiryDate: null,
    daysRemaining: null,
    packets: ['ITR 2024-25'],
    facts: {
      ack_number: '551982041070725',
      assessment_year: 'AY 2025-26',
      filing_status: 'E-Verified',
    },
    summary: 'Filed and e-verified India income tax return acknowledgement for FY 2024-25.',
    searchKeywords: ['itr', 'tax', 'india', 'fy24-25', 'acknowledgement'],
    s3Key: 'docs/demo-hh/doc_demo_itr/itr_fy24_25.pdf',
    filename: 'itr_fy24_25.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 158_900,
    sensitivity: 'mcp_readable',
    pinnedWallet: false,
    verified: false,
    extractionStatus: 'extracted',
    extractionProvider: 'heuristic',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:25:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:25:00.000Z`,
  },
  {
    id: 'doc_demo_e65',
    ownerId: 'demo-user',
    title: 'E65 Tenancy & Council Tax Agreement',
    owner: 'Household',
    category: 'Housing & Bills',
    taxYear: '2026-27',
    lifecycle: 'active',
    issuer: 'London Borough & Letting Agent',
    issueDate: '2026-04-01',
    expiryDate: isoDaysFromNow(220),
    daysRemaining: 220,
    packets: ['ILR 2028 Pack'],
    facts: {
      council_tax_band: 'Band D',
      account_ref: 'CT-8821049',
      property_code: 'E65',
    },
    summary: 'Proof of UK address & tenancy agreement for ILR cohabitation evidence.',
    searchKeywords: ['e65', 'rent', 'tenancy', 'council', 'address', 'proof', 'ilr'],
    s3Key: 'docs/demo-hh/doc_demo_e65/e65_tenancy_agreement.pdf',
    filename: 'e65_tenancy_agreement.pdf',
    mimeType: 'application/pdf',
    sizeBytes: 640_200,
    sensitivity: 'mcp_readable',
    pinnedWallet: false,
    verified: true,
    extractionStatus: 'extracted',
    extractionProvider: 'gemini',
    previewUrl: null,
    downloadUrl: null,
    createdAt: `${DEMO_TODAY_ISO}T08:30:00.000Z`,
    updatedAt: `${DEMO_TODAY_ISO}T08:30:00.000Z`,
  },
]

