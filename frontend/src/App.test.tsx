import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from './App'

describe('App', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders Arca shell and displays online API status', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        status: 'ok',
        service: 'arca-api',
        env: 'test',
        db: 'active',
        timestamp: '2026-11-27T00:00:00Z',
      }),
    } as Response)

    render(<App />)

    expect(screen.getByText('Arca Infrastructure Ready')).toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByText('API Online (test)')).toBeInTheDocument()
    })
  })
})
