import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { FeatureJobsCard } from './FeatureJobsCard'

describe('FeatureJobsCard', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders mock feature jobs, expands plan, approves, and queues a new feature', () => {
    render(<FeatureJobsCard mode="mock" />)

    expect(screen.getByText('Autonomous Feature Pipeline')).toBeInTheDocument()
    expect(screen.getByText('Mac Worker Online')).toBeInTheDocument()
    expect(screen.getByText('Add recurring bills summary card to Home')).toBeInTheDocument()

    // Expand first job to inspect plan & approve
    fireEvent.click(screen.getByText('Add recurring bills summary card to Home'))
    expect(screen.getByText('Implementation Plan')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Approve & Build/i }))
    expect(screen.getByText('Approved')).toBeInTheDocument()

    // Queue a brand new feature request via inline composer
    fireEvent.click(screen.getByRole('button', { name: /Request Feature/i }))
    fireEvent.change(screen.getByLabelText(/Feature Title/i), {
      target: { value: 'Add dividend yield badge' },
    })
    fireEvent.change(screen.getByLabelText(/Requirements & Behavior/i), {
      target: { value: 'Display trailing dividend yield next to each holding.' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Queue Job/i }))
    expect(screen.getByText('Add dividend yield badge')).toBeInTheDocument()
  })

  it('fetches live jobs, displays worker status, and posts revision feedback', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method || 'GET'
      if (url.includes('/api/v1/dev/jobs?limit=30') && method === 'GET') {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            count: 1,
            worker: {
              runner_id: 'mac-air',
              executor_kind: 'agy_local',
              target_repo: 'hk1997/arca',
              last_seen_at: new Date().toISOString(),
              age_seconds: 15,
              online: true,
            },
            items: [
              {
                id: 'feat_live1',
                title: 'Add goal mind map',
                description: 'Visual mind map for linked goals.',
                scope: ['frontend'],
                mode: 'plan_first',
                priority: 'high',
                status: 'awaiting_approval',
                has_plan: true,
                plan_preview: '## Plan preview',
                issue_url: 'https://github.com/hk1997/arca/issues/14',
                issue_number: 14,
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
            ],
          }),
        } as Response
      }
      if (url.endsWith('/api/v1/dev/jobs/feat_live1') && method === 'GET') {
        return {
          ok: true,
          json: async () => ({
            id: 'feat_live1',
            title: 'Add goal mind map',
            description: 'Visual mind map for linked goals.',
            scope: ['frontend'],
            mode: 'plan_first',
            priority: 'high',
            status: 'awaiting_approval',
            plan_markdown: '## Full Plan\n- Build SVG canvas',
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          }),
        } as Response
      }
      if (url.endsWith('/api/v1/dev/jobs/feat_live1/action') && method === 'POST') {
        return {
          ok: true,
          json: async () => ({
            id: 'feat_live1',
            title: 'Add goal mind map',
            description: 'Visual mind map for linked goals.',
            scope: ['frontend'],
            mode: 'plan_first',
            priority: 'high',
            status: 'needs_revision',
            revision_notes: [{ at: new Date().toISOString(), author: 'owner', message: 'Use canvas' }],
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          }),
        } as Response
      }
      return { ok: true, json: async () => ({}) } as Response
    })

    render(<FeatureJobsCard mode="live" />)

    await waitFor(() => {
      expect(screen.getByText('Add goal mind map')).toBeInTheDocument()
    })
    expect(screen.getByText('Mac Worker Online')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /#14/i })).toHaveAttribute(
      'href',
      'https://github.com/hk1997/arca/issues/14',
    )

    fireEvent.click(screen.getByText('Add goal mind map'))
    await waitFor(() => {
      expect(screen.getByText(/Build SVG canvas/i)).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /Request Revision/i }))
    fireEvent.change(screen.getByLabelText('Revision feedback'), {
      target: { value: 'Use canvas' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => {
      expect(screen.getByText('Revision Queued')).toBeInTheDocument()
    })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/dev/jobs/feat_live1/action',
      expect.objectContaining({ method: 'POST' }),
    )
  })

  it('hides cleanly when API returns 403 for non-owner household members', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: false,
      status: 403,
      text: async () => 'Only the household owner can manage Arca feature development jobs.',
    } as Response)

    const { container } = render(<FeatureJobsCard mode="live" />)

    await waitFor(() => {
      expect(container.firstChild).toBeNull()
    })
  })
})
