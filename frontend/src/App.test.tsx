import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import * as cognito from './lib/cognito'
import { HomeView } from './views/HomeView'
import { ArcaProvider } from './state/arcaStore'

describe('Arca Interactive Mock', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    window.history.replaceState({}, '', '/')
  })

  it('renders Home dashboard in Solo scope by default and switches display currency live', () => {
    render(<App />)

    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
    const scopeGroup = screen.getByRole('group', { name: 'View scope' })
    expect(within(scopeGroup).getByRole('button', { name: 'Solo' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(within(scopeGroup).getByRole('button', { name: 'Household' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )

    const currencyBtn = screen.getByRole('button', { name: /Switch display currency/i })
    expect(currencyBtn).toHaveTextContent('GBP')

    fireEvent.click(currencyBtn)
    expect(currencyBtn).toHaveTextContent('USD')
  })

  it('navigates across tabs and triages uncategorized expenses', () => {
    render(<App />)

    fireEvent.click(screen.getAllByRole('button', { name: 'Spend' })[0])
    expect(screen.getByText(/Uncategorized Triage/i)).toBeInTheDocument()
    expect(screen.getByText(/Joint vs Individual Payments/i)).toBeInTheDocument()

    const triageShoppingBtn = screen.getAllByRole('button', { name: 'Shopping' })[0]
    fireEvent.click(triageShoppingBtn)
    expect(screen.getByText('AMZN MKTP UK*8F21')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Trends/i }))
    expect(screen.getByText(/Avg Monthly Burn/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Recurring/i }))
    expect(screen.getByText(/Fixed Monthly Bills/i)).toBeInTheDocument()
  })

  it('opens Quick Add sheet and saves a new expense', () => {
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: 'Quick add entry' }))
    fireEvent.change(screen.getByLabelText(/Amount/i), { target: { value: '24.50' } })
    fireEvent.change(screen.getByLabelText(/Merchant/i), { target: { value: 'Blue Bottle Coffee' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Expense' }))

    fireEvent.click(screen.getAllByRole('button', { name: 'Spend' })[0])
    expect(screen.getByText('Blue Bottle Coffee')).toBeInTheDocument()
  })

  it('logs a refund via Quick Add, renders Refund badge, and subtracts from net spend', () => {
    render(<App />)

    // First log a £100 expense in Travel so current month exists cleanly
    fireEvent.click(screen.getByRole('button', { name: 'Quick add entry' }))
    fireEvent.change(screen.getByLabelText(/Amount/i), { target: { value: '100' } })
    fireEvent.change(screen.getByLabelText(/Merchant/i), { target: { value: 'British Airways' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Expense' }))

    // Now log a £35 refund in the same category via the Refund / Credit toggle
    fireEvent.click(screen.getByRole('button', { name: 'Quick add entry' }))
    fireEvent.click(screen.getByRole('button', { name: 'Refund / Credit' }))
    fireEvent.change(screen.getByLabelText(/Refund Amount/i), { target: { value: '35' } })
    fireEvent.change(screen.getByLabelText(/Merchant/i), { target: { value: 'BA Seat Refund' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Refund' }))

    fireEvent.click(screen.getAllByRole('button', { name: 'Spend' })[0])
    expect(screen.getByText('BA Seat Refund')).toBeInTheDocument()
    expect(screen.getByText('Refund')).toBeInTheDocument()
    expect(screen.getByText('-£35')).toBeInTheDocument()
    // Net month total & joint total should both be £100 - £35 = £65
    expect(screen.getAllByText('£65').length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('£65 · 100%')).toBeInTheDocument()
  })

  it('opens Quick Add directly in Transfer mode from Wealth and links portfolios in Hub goals', () => {
    window.history.replaceState({}, '', '/?tab=wealth')
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: /Transfer/i }))
    expect(screen.getByLabelText(/From Account/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Close quick add/i }))

    fireEvent.click(screen.getAllByRole('button', { name: 'Hub' })[0])
    expect(screen.getAllByText(/Live Linked/i).length).toBeGreaterThan(0)
    fireEvent.click(screen.getByRole('button', { name: /New Goal/i }))
    expect(screen.getByText(/Auto-Link Portfolios & Accounts/i)).toBeInTheDocument()
  })

  it('renders cleanly with empty live API data (brand-new user regression test)', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.includes('/portfolios/unified')) {
        return { ok: true, json: async () => ({ portfolios: [], holdings: [] }) } as Response
      }
      return { ok: true, json: async () => [] } as Response
    })

    render(
      <ArcaProvider>
        <HomeView />
      </ArcaProvider>,
    )

    await waitFor(() => {
      expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
    })
  })

  it('filters partner/household items in Solo mode across all views and toggles seamlessly', () => {
    render(<App />)
    const scopeGroup = screen.getByRole('group', { name: 'View scope' })
    const soloBtn = within(scopeGroup).getByRole('button', { name: 'Solo' })
    const householdBtn = within(scopeGroup).getByRole('button', { name: 'Household' })

    // Home: Personal Net Worth, household-only todo hidden in Solo
    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
    expect(screen.queryByText('Check-in EasyJet Winter Trip')).not.toBeInTheDocument()
    expect(screen.getByText('Renew gym locker & order whey protein')).toBeInTheDocument()

    // Wealth / Accounts: partner account & partner portfolio hidden in Solo
    fireEvent.click(screen.getAllByRole('button', { name: 'Wealth' })[0])
    expect(screen.queryByText('Workplace Pension')).not.toBeInTheDocument()
    expect(screen.queryByText('India Core')).not.toBeInTheDocument()
    expect(screen.getByText('HSBC Savings')).toBeInTheDocument()

    // Toggle to Household on Wealth
    fireEvent.click(householdBtn)
    expect(householdBtn).toHaveAttribute('aria-pressed', 'true')
    expect(soloBtn).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByText('Workplace Pension')).toBeInTheDocument()
    expect(screen.getByText('India Core')).toBeInTheDocument()

    // Spend: partner expense visible in Household, hidden when toggled back to Solo
    fireEvent.click(screen.getAllByRole('button', { name: 'Spend' })[0])
    expect(screen.getByText('Dishoom Shoreditch')).toBeInTheDocument()
    fireEvent.click(soloBtn)
    expect(screen.queryByText('Dishoom Shoreditch')).not.toBeInTheDocument()

    // Invest: partner portfolio hidden in Solo, visible in Household
    fireEvent.click(screen.getAllByRole('button', { name: 'Invest' })[0])
    expect(screen.queryByRole('button', { name: /India Core/i })).not.toBeInTheDocument()
    fireEvent.click(householdBtn)
    expect(screen.getByRole('button', { name: /India Core/i })).toBeInTheDocument()

    // Brain: household memory visible in Household, hidden in Solo
    fireEvent.click(screen.getAllByRole('button', { name: 'Brain' })[0])
    expect(screen.getAllByText('Boiler & Utility Info').length).toBeGreaterThan(0)
    fireEvent.click(soloBtn)
    expect(screen.queryByText('Boiler & Utility Info')).not.toBeInTheDocument()
    expect(screen.getAllByText('UK Passport & Travel Docs').length).toBeGreaterThan(0)

    // Back to Home: Personal Net Worth restored
    fireEvent.click(screen.getAllByRole('button', { name: 'Home' })[0])
    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
  })

  it('respects explicit ?scope= URL overrides, falls back to solo on invalid values, and cleans URL on toggle', () => {
    window.history.replaceState({}, '', '/?scope=household')
    const { unmount } = render(<App />)

    expect(screen.getByText('Household Net Worth')).toBeInTheDocument()
    const scopeGroup = screen.getByRole('group', { name: 'View scope' })
    expect(within(scopeGroup).getByRole('button', { name: 'Household' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )

    // Toggling to Solo removes the stale ?scope=household URL override
    fireEvent.click(within(scopeGroup).getByRole('button', { name: 'Solo' }))
    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
    expect(new URLSearchParams(window.location.search).get('scope')).toBeNull()
    unmount()

    // Explicit ?scope=solo initializes Solo and toggling to Household updates query param
    window.history.replaceState({}, '', '/?scope=solo')
    const second = render(<App />)
    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
    fireEvent.click(
      within(screen.getByRole('group', { name: 'View scope' })).getByRole('button', {
        name: 'Household',
      }),
    )
    expect(screen.getByText('Household Net Worth')).toBeInTheDocument()
    expect(new URLSearchParams(window.location.search).get('scope')).toBe('household')
    second.unmount()

    // Invalid ?scope= value falls back to solo
    window.history.replaceState({}, '', '/?scope=invalid')
    render(<App />)
    expect(screen.getByText('Personal Net Worth')).toBeInTheDocument()
  })

  it('sends scope=solo on live Invest, UK Tax, and Brain API requests and filters bootstrap brain items', async () => {
    vi.spyOn(cognito, 'isCognitoConfigured').mockReturnValue(true)
    localStorage.setItem(
      'arca.auth.session',
      JSON.stringify({
        email: 'me@arca.app',
        idToken: 'test-id-token',
        accessToken: 'test-access-token',
        refreshToken: 'test-refresh-token',
        expiresAt: Date.now() + 3600_000,
      }),
    )

    const requestedUrls: string[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      requestedUrls.push(url)

      if (url.includes('/api/v1/bootstrap')) {
        return {
          ok: true,
          json: async () => ({
            me: {
              user_id: 'user-1',
              name: 'Hardik',
              email: 'me@arca.app',
              members: [
                { user_id: 'user-1', name: 'Hardik', email: 'me@arca.app' },
                { user_id: 'partner-1', name: 'Partner', email: 'partner@arca.app' },
              ],
            },
            accounts: [],
            expenses: [],
            rules: [],
            unified: {
              portfolios: [
                {
                  id: 'p-1',
                  name: 'Solo ISA',
                  broker: 'Trading 212',
                  owner_id: 'user-1',
                  realized_pnl_gbp: 0,
                  dividends_ytd_gbp: 0,
                },
              ],
              holdings: [],
            },
            goals: [],
            automations: [],
            net_worth_history: [],
            brain_briefing: {
              pinned_memories: [],
              open_todos: [
                {
                  id: 'br-my-shared',
                  type: 'todo',
                  title: 'My Shared Todo',
                  status: 'open',
                  visibility: 'household',
                  owner_id: 'user-1',
                },
                {
                  id: 'br-partner-shared',
                  type: 'todo',
                  title: 'Partner Shared Todo',
                  status: 'open',
                  visibility: 'household',
                  owner_id: 'partner-1',
                },
              ],
              recent_workouts: [],
              workout_stats: {
                total_workouts: 0,
                workouts_7d: 0,
                workouts_30d: 0,
                current_streak_days: 0,
                best_streak_days: 0,
                exercise_prs: [],
              },
            },
          }),
        } as Response
      }

      if (url.includes('/api/v1/portfolios/unified/analytics')) {
        return {
          ok: true,
          json: async () => ({
            has_data: false,
            metrics: {
              return_1y_pct: 0,
              sp500_return_1y_pct: 0,
              nasdaq_return_1y_pct: 0,
              ftse100_return_1y_pct: 0,
              sharpe_ratio: 0,
              sortino_ratio: 0,
              volatility_pct: 0,
              max_drawdown_pct: 0,
              beta: 1,
              beta_nasdaq: 1,
              alpha_pct: 0,
              top3_weight_pct: 0,
            },
            series: { labels: [], portfolio: [], sp500: [], nasdaq: [], ftse100: [] },
            realized: {
              currency: 'GBP',
              all_time_pnl: 0,
              ytd_pnl: 0,
              all_time_dividends: 0,
              ytd_dividends: 0,
              closed_trades_count: 0,
              win_rate_pct: 0,
              recent_sells: [],
            },
          }),
        } as Response
      }

      if (url.includes('/api/v1/portfolios/unified/trades')) {
        return {
          ok: true,
          json: async () => ({
            currency: 'GBP',
            page: 1,
            page_size: 25,
            total: 0,
            total_pages: 1,
            summary: {
              buy_count: 0,
              sell_count: 0,
              dividend_count: 0,
              total_bought: 0,
              total_sold: 0,
            },
            items: [],
          }),
        } as Response
      }

      if (url.includes('/api/v1/brain/items')) {
        return { ok: true, json: async () => ({ count: 0, items: [] }) } as Response
      }

      if (url.includes('/api/v1/brain/briefing')) {
        return {
          ok: true,
          json: async () => ({
            workout_stats: {
              total_workouts: 0,
              workouts_7d: 0,
              workouts_30d: 0,
              current_streak_days: 0,
              best_streak_days: 0,
              exercise_prs: [],
            },
          }),
        } as Response
      }

      return { ok: true, json: async () => ({}) } as Response
    })

    render(<App />)

    // HomeView filters bootstrap brain_briefing to Solo owner_id on initial load
    await waitFor(() => {
      expect(screen.getByText('My Shared Todo')).toBeInTheDocument()
    })
    expect(screen.queryByText('Partner Shared Todo')).not.toBeInTheDocument()

    // Invest -> Analytics & Trades send scope=solo
    fireEvent.click(screen.getAllByRole('button', { name: 'Invest' })[0])
    fireEvent.click(screen.getByRole('button', { name: 'Analytics' }))
    await waitFor(() => {
      expect(
        requestedUrls.some(
          (u) => u.includes('/api/v1/portfolios/unified/analytics') && u.includes('scope=solo'),
        ),
      ).toBe(true)
    })

    fireEvent.click(screen.getByRole('button', { name: 'Trades' }))
    await waitFor(() => {
      expect(
        requestedUrls.some(
          (u) => u.includes('/api/v1/portfolios/unified/trades') && u.includes('scope=solo'),
        ),
      ).toBe(true)
    })

    // Brain -> items, briefing, and archived Raw Refs send scope=solo
    fireEvent.click(screen.getAllByRole('button', { name: 'Brain' })[0])
    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes('/api/v1/brain/items?scope=solo&limit=200')),
      ).toBe(true)
      expect(requestedUrls.some((u) => u.includes('/api/v1/brain/briefing?scope=solo'))).toBe(true)
    })

    fireEvent.click(screen.getByRole('button', { name: /Raw Refs/i }))
    await waitFor(() => {
      expect(
        requestedUrls.some((u) =>
          u.includes('/api/v1/brain/items?include_archived=true&status=archived&scope=solo&limit=100'),
        ),
      ).toBe(true)
    })

    // Switching to Household triggers scope=household for Brain items, briefing, and open Raw Refs
    const scopeGroup = screen.getByRole('group', { name: 'View scope' })
    fireEvent.click(within(scopeGroup).getByRole('button', { name: 'Household' }))
    await waitFor(() => {
      expect(
        requestedUrls.some((u) => u.includes('/api/v1/brain/items?scope=household&limit=200')),
      ).toBe(true)
      expect(
        requestedUrls.some((u) => u.includes('/api/v1/brain/briefing?scope=household')),
      ).toBe(true)
      expect(
        requestedUrls.some((u) =>
          u.includes(
            '/api/v1/brain/items?include_archived=true&status=archived&scope=household&limit=100',
          ),
        ),
      ).toBe(true)
    })
  })

  it('navigates to Second Brain, searches by recall keyword, and adds a todo', () => {
    render(<App />)

    fireEvent.click(screen.getAllByRole('button', { name: 'Brain' })[0])
    expect(screen.getByText('Second Brain')).toBeInTheDocument()
    expect(screen.getByText('Push Day (Chest & Shoulders)')).toBeInTheDocument()

    // Search via hidden recall keyword ("flights" -> UK Passport & Travel Docs)
    fireEvent.change(screen.getByLabelText('Search Second Brain'), {
      target: { value: 'flights' },
    })
    expect(screen.getByText('UK Passport & Travel Docs')).toBeInTheDocument()
    expect(screen.queryByText('Push Day (Chest & Shoulders)')).not.toBeInTheDocument()

    // Clear search and add a new todo via modal
    fireEvent.change(screen.getByLabelText('Search Second Brain'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: /New Entry/i }))
    fireEvent.click(screen.getByRole('button', { name: 'todo' }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Pack winter jacket' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save to Second Brain' }))

    expect(screen.getByText('Pack winter jacket')).toBeInTheDocument()
  })
})
