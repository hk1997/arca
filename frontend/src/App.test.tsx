import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'
import { HomeView } from './views/HomeView'
import { ArcaProvider } from './state/arcaStore'

describe('Arca Interactive Mock', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
  })

  it('renders Home dashboard and switches display currency live', () => {
    render(<App />)

    expect(screen.getByText('Household Net Worth')).toBeInTheDocument()
    const currencyBtn = screen.getByRole('button', { name: /Switch display currency/i })
    expect(currencyBtn).toHaveTextContent('GBP')

    fireEvent.click(currencyBtn)
    expect(currencyBtn).toHaveTextContent('USD')
  })

  it('navigates across tabs and triages uncategorized expenses', () => {
    render(<App />)

    fireEvent.click(screen.getAllByRole('button', { name: 'Spend' })[0])
    expect(screen.getByText(/Uncategorized Triage/i)).toBeInTheDocument()
    expect(screen.getByText(/Joint Spend Split/i)).toBeInTheDocument()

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
      expect(screen.getByText('Household Net Worth')).toBeInTheDocument()
    })
  })
})
