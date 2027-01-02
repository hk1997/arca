import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../App'

describe('Arca Document Hub', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    window.history.replaceState({}, '', '/')
  })

  it('navigates to Documents, filters via Person Switcher & Quick-Grab copies fact in 1 tap', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })

    render(<App />)

    fireEvent.click(screen.getAllByRole('button', { name: 'Documents' })[0])
    expect(screen.getByRole('heading', { name: 'Document Hub' })).toBeInTheDocument()

    // Quick-Grab Wallet copy button copies passport number
    const wallet = screen.getByRole('region', { name: 'Quick-Grab Wallet Cards' })
    const copyPassport = within(wallet).getByRole('button', {
      name: /Copy passport number from Indian Passport/i,
    })
    fireEvent.click(copyPassport)
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('Z6284910')
    })

    // Person Switcher: Parents filters to Ram/Anuradha/Mataji docs and shows parent sub-pills
    const switcher = screen.getByRole('group', { name: 'Person Switcher' })
    fireEvent.click(within(switcher).getByRole('button', { name: 'Parents' }))
    expect(
      screen.getByRole('heading', { name: 'Kia Sonet Comprehensive Insurance' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Indian Passport — Hardik' }),
    ).not.toBeInTheDocument()

    const parentGroup = screen.getByRole('group', { name: 'Parent filter' })
    fireEvent.click(within(parentGroup).getByRole('button', { name: 'Anuradha Khandelwal' }))
    expect(
      screen.getByRole('heading', { name: 'Family Floater Health e-Card' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Kia Sonet Comprehensive Insurance' }),
    ).not.toBeInTheDocument()
  })

  it('opens global Cmd+K Fact Finder and copies extracted facts inline without opening files', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })

    render(<App />)

    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const dialog = screen.getByRole('dialog', { name: 'Fact Finder' })
    const input = within(dialog).getByLabelText('Search document facts')
    fireEvent.change(input, { target: { value: 'sonet' } })

    const copyBtn = await within(dialog).findByRole('button', {
      name: /Copy policy number HDFC-2309-88412/i,
    })
    fireEvent.click(copyBtn)
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('HDFC-2309-88412')
    })
  })

  it('creates a Second Brain todo from Expiry Radar and dismisses the banner', async () => {
    window.history.replaceState({}, '', '/?tab=documents&scope=household')
    render(<App />)

    const radar = screen.getByRole('region', { name: 'Expiry Radar' })
    const createBtn = within(radar).getAllByRole('button', { name: /Create Todo/i })[0]
    fireEvent.click(createBtn)

    await waitFor(() => {
      expect(within(radar).getByRole('button', { name: /Todo Added/i })).toBeInTheDocument()
    })

    // Dismiss banner
    fireEvent.click(within(radar).getByRole('button', { name: 'Dismiss Expiry Radar' }))
    expect(screen.queryByRole('region', { name: 'Expiry Radar' })).not.toBeInTheDocument()

    // Verify todo exists in Second Brain
    fireEvent.click(screen.getAllByRole('button', { name: 'Brain' })[0])
    expect(screen.getByText(/Renew Kia Sonet Comprehensive Insurance/i)).toBeInTheDocument()
  })

  it('opens Split Document Inspector to edit facts & toggle MCP sensitivity, and completes Upload -> Verify Queue', async () => {
    window.history.replaceState({}, '', '/?tab=documents')
    render(<App />)

    // Filter by Packet in left rail
    fireEvent.click(screen.getByRole('button', { name: /ILR 2028 Pack/i }))
    expect(
      screen.getByRole('heading', { name: 'Indian Passport — Hardik' }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('heading', { name: 'Kia Sonet Comprehensive Insurance' }),
    ).not.toBeInTheDocument()

    // Open Split Inspector on Indian Passport
    fireEvent.click(screen.getAllByRole('button', { name: /Inspect →/i })[0])
    const drawer = screen.getByRole('dialog', { name: /Inspect Indian Passport/i })
    const sensGroup = within(drawer).getByRole('group', { name: 'MCP sensitivity tier' })
    fireEvent.click(within(sensGroup).getByRole('button', { name: 'MCP: Masked' }))
    fireEvent.click(within(drawer).getByRole('button', { name: 'Save Changes' }))
    fireEvent.click(within(drawer).getByRole('button', { name: 'Close document inspector' }))

    // Upload & Verify Queue flow
    fireEvent.click(screen.getByRole('button', { name: /Upload Docs/i }))
    const modal = screen.getByRole('dialog', { name: 'Upload and Verify Queue' })
    const fileInput = within(modal).getByLabelText('Choose document files')
    const sampleFile = new File(['%PDF-1.4 sample'], 'papa_passport_scan.pdf', {
      type: 'application/pdf',
    })
    fireEvent.change(fileInput, { target: { files: [sampleFile] } })

    await waitFor(() => {
      expect(within(modal).getByDisplayValue('Papa Passport Scan')).toBeInTheDocument()
    })
    fireEvent.click(within(modal).getByRole('button', { name: 'Verify & Index' }))
    fireEvent.click(within(modal).getByRole('button', { name: 'Close upload and verify modal' }))

    // Reset filter to All Documents and confirm newly verified doc appears
    fireEvent.click(screen.getByRole('button', { name: /All Documents/i }))
    expect(screen.getByText('Papa Passport Scan')).toBeInTheDocument()
  })
})
