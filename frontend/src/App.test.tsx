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
      expect(screen.getByText('Household Net Worth')).toBeInTheDocument()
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
