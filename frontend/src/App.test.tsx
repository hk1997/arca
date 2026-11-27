import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { App } from './App'

describe('Arca Interactive Mock', () => {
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

    const triageShoppingBtn = screen.getAllByRole('button', { name: 'Shopping' })[0]
    fireEvent.click(triageShoppingBtn)
    expect(screen.getByText('AMZN MKTP UK*8F21')).toBeInTheDocument()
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
})
