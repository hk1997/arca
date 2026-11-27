import type { ReactNode } from 'react'
import {
  Grid2x2,
  Home,
  Landmark,
  Layers,
  Plus,
  ReceiptText,
  TrendingUp,
  Users,
  User,
} from 'lucide-react'
import { CURRENCY_SYMBOL, type CurrencyCode, type TabId } from '../data/mockData'
import { useArca } from '../state/arcaStore'

const NAV_ITEMS: { id: TabId; label: string; icon: typeof Home }[] = [
  { id: 'home', label: 'Home', icon: Home },
  { id: 'wealth', label: 'Wealth', icon: Landmark },
  { id: 'spend', label: 'Spend', icon: ReceiptText },
  { id: 'invest', label: 'Invest', icon: TrendingUp },
  { id: 'hub', label: 'Hub', icon: Grid2x2 },
]

const CURRENCIES: CurrencyCode[] = ['GBP', 'USD', 'INR']

export function AppShell({ children }: { children: ReactNode }) {
  const { activeTab, setActiveTab, currency, setCurrency, scope, setScope, openQuickAdd } =
    useArca()

  const cycleCurrency = () => {
    const idx = CURRENCIES.indexOf(currency)
    setCurrency(CURRENCIES[(idx + 1) % CURRENCIES.length])
  }

  return (
    <div className="min-h-dvh bg-[#090b0e] text-[#f3f5f7] md:flex">
      {/* Desktop Sidebar */}
      <aside className="hidden md:flex md:w-60 md:flex-col md:border-r md:border-[#1f2733] md:bg-[#0d1015] md:px-4 md:py-5">
        <div className="flex items-center gap-2.5 px-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#22c58b]/15 text-[#22c58b] ring-1 ring-[#22c58b]/30">
            <Layers className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight">Arca</p>
            <p className="text-[11px] text-[#687588]">Daily Automations OS</p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => openQuickAdd('expense')}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-[#22c58b] px-3 py-2 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d]"
        >
          <Plus className="h-4 w-4" />
          Quick Add
        </button>

        <nav aria-label="Primary navigation" className="mt-5 flex flex-col gap-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                aria-current={active ? 'page' : undefined}
                className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                  active
                    ? 'bg-[#171d26] text-[#f3f5f7] ring-1 ring-[#2d3848]'
                    : 'text-[#98a4b5] hover:bg-[#11151b] hover:text-[#f3f5f7]'
                }`}
              >
                <Icon className={`h-4 w-4 ${active ? 'text-[#22c58b]' : 'text-[#687588]'}`} />
                {label}
              </button>
            )
          })}
        </nav>

        <div className="mt-auto rounded-xl border border-[#1f2733] bg-[#11151b] p-3 text-xs">
          <p className="font-medium text-[#f3f5f7]">Interactive Mock</p>
          <p className="mt-1 text-[#98a4b5]">
            Live currency, household toggle &amp; Quick-Add mutations are active.
          </p>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Sticky Top Header */}
        <header className="sticky top-0 z-20 border-b border-[#1f2733] bg-[#090b0e]/92 backdrop-blur">
          <div className="mx-auto flex h-14 max-w-4xl items-center justify-between px-4">
            <div className="flex items-center gap-2 md:hidden">
              <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#22c58b]/15 text-[#22c58b] ring-1 ring-[#22c58b]/30">
                <Layers className="h-4 w-4" />
              </div>
              <span className="text-base font-semibold tracking-tight">Arca</span>
            </div>

            <div className="hidden text-sm font-medium capitalize text-[#98a4b5] md:block">
              {NAV_ITEMS.find((i) => i.id === activeTab)?.label}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setScope(scope === 'household' ? 'solo' : 'household')}
                aria-label={`Switch scope, currently ${scope}`}
                className="inline-flex items-center gap-1.5 rounded-full border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-xs font-medium text-[#f3f5f7] transition hover:border-[#2d3848]"
              >
                {scope === 'household' ? (
                  <Users className="h-3.5 w-3.5 text-[#22c58b]" />
                ) : (
                  <User className="h-3.5 w-3.5 text-[#98a4b5]" />
                )}
                <span className="capitalize">{scope}</span>
              </button>

              <button
                type="button"
                onClick={cycleCurrency}
                aria-label={`Switch display currency, currently ${currency}`}
                className="inline-flex items-center gap-1 rounded-full border border-[#1f2733] bg-[#11151b] px-2.5 py-1 text-xs font-semibold tabular-nums text-[#f3f5f7] transition hover:border-[#2d3848]"
              >
                <span className="text-[#22c58b]">{CURRENCY_SYMBOL[currency]}</span>
                <span>{currency}</span>
              </button>
            </div>
          </div>
        </header>

        {/* Scrollable Content */}
        <main className="mx-auto w-full max-w-4xl flex-1 px-4 pb-28 pt-5 md:pb-10">
          {children}
        </main>
      </div>

      {/* Mobile Floating Quick-Add Button */}
      <button
        type="button"
        onClick={() => openQuickAdd('expense')}
        aria-label="Quick add entry"
        className="fixed bottom-20 right-4 z-30 flex h-12 w-12 items-center justify-center rounded-full bg-[#22c58b] text-[#06130e] shadow-lg shadow-black/40 transition active:scale-95 md:hidden"
      >
        <Plus className="h-6 w-6" />
      </button>

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="safe-bottom fixed inset-x-0 bottom-0 z-20 border-t border-[#1f2733] bg-[#0d1015]/95 backdrop-blur md:hidden"
      >
        <div className="mx-auto grid max-w-md grid-cols-5">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                aria-current={active ? 'page' : undefined}
                className={`flex flex-col items-center justify-center gap-1 py-2 text-[11px] font-medium transition ${
                  active ? 'text-[#22c58b]' : 'text-[#687588]'
                }`}
              >
                <Icon className="h-5 w-5" />
                <span>{label}</span>
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}
