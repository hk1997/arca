import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { ArcaProvider } from '../state/arcaStore'
import { GoalMindMapPanel } from './GoalMindMapPanel'

describe('Goal Mind Map Phase 3: HBR Strategy, Alignment Lens & Executive Reviews', () => {
  afterEach(() => {
    localStorage.clear()
    window.history.replaceState({}, '', '/')
  })

  it('toggles Alignment Lens, glows unwired lagging milestones in Amber, and clears Amber once a leading leaf is wired', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Enable Alignment Lens
    fireEvent.click(screen.getByTestId('alignment-lens-toggle'))
    expect(screen.getByTestId('alignment-lens-banner')).toBeInTheDocument()
    expect(screen.getByTestId('alignment-lens-banner')).toHaveTextContent(
      /1 unwired lagging goal/i,
    )

    // Demo milestone gmn_demo_m_buffer is lagging with 0 leading leaves -> glows Amber
    const unwiredNode = screen.getByTestId('goal-node-gmn_demo_m_buffer')
    expect(unwiredNode).toHaveAttribute('data-unwired-lagging', 'true')
    expect(unwiredNode).toHaveTextContent('Amber · Unwired Lagging')

    // Click the unwired milestone -> inspector shows Amber alert with 1-click Add Leading Leaf CTA
    fireEvent.click(unwiredNode)
    const alertBox = screen.getByTestId('unwired-lagging-alert')
    expect(alertBox).toBeInTheDocument()
    fireEvent.click(within(alertBox).getByRole('button', { name: /Add Leading Leaf/i }))

    // Add a controllable leading Leaf Node under the milestone
    fireEvent.change(screen.getByLabelText('Title'), {
      target: { value: 'Auto-transfer £500/mo into HSBC buffer' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create Goal Node' }))

    await waitFor(() => {
      expect(screen.getByTestId('goal-node-gmn_demo_m_buffer')).toHaveAttribute(
        'data-unwired-lagging',
        'false',
      )
      expect(screen.getByTestId('alignment-lens-banner')).toHaveTextContent(
        /0 unwired lagging goals/i,
      )
    })
  })

  it('triggers Porter Strategic Trade-Off Gate on 4th active Primary Branch and supports swap-to-maintenance & explicit override', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Demo already has 3 active pillars (Wealth, Health, Craft). Attempt to add a 4th active pillar.
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_core'))
    fireEvent.click(screen.getByRole('button', { name: /Add Pillar/i }))
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Relationships' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Goal Node' }))

    // Trade-Off Gate Modal opens with exact Porter prompt
    const modal = await screen.findByTestId('tradeoff-gate-modal')
    expect(modal).toHaveTextContent(
      'Capacity is fixed. Which existing branch moves to maintenance mode to fund this one?',
    )

    // Choose Craft to move to maintenance mode and confirm swap
    fireEvent.click(within(modal).getByLabelText(/Craft/i))
    fireEvent.click(within(modal).getByRole('button', { name: /Swap & Activate Branch/i }))

    await waitFor(() => {
      expect(screen.queryByTestId('tradeoff-gate-modal')).not.toBeInTheDocument()
      expect(screen.getByTestId('goal-node-gmn_demo_p_craft')).toHaveAttribute(
        'data-pillar-state',
        'maintenance',
      )
      expect(screen.getByRole('button', { name: /Pillar: Relationships/i })).toBeInTheDocument()
    })

    // Now try to reactivate Craft (4th active branch) -> triggers gate again -> choose Explicit Override
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_p_craft'))
    const stateControls = screen.getByTestId('pillar-state-controls')
    fireEvent.click(within(stateControls).getByRole('button', { name: 'active' }))

    const modal2 = await screen.findByTestId('tradeoff-gate-modal')
    fireEvent.click(within(modal2).getByRole('button', { name: /Explicit Override/i }))
    fireEvent.change(within(modal2).getByLabelText(/explicit strategic rationale/i), {
      target: { value: 'Short 3-week Arca launch push before returning to 3 pillars' },
    })
    fireEvent.click(within(modal2).getByRole('button', { name: /Log Override & Activate/i }))

    await waitFor(() => {
      expect(screen.queryByTestId('tradeoff-gate-modal')).not.toBeInTheDocument()
      expect(screen.getByTestId('goal-node-gmn_demo_p_craft')).toHaveAttribute(
        'data-pillar-state',
        'active',
      )
    })
  })

  it('opens Orphan Work Drawer to surface unlinked Second Brain todos and supports defer, link, archive & sweep', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    fireEvent.click(screen.getByTestId('open-orphan-drawer-btn'))
    const drawer = screen.getByTestId('orphan-work-drawer')
    expect(drawer).toBeInTheDocument()

    // Demo solo unlinked todo appears in drawer
    const orphanCard = within(drawer).getByTestId('orphan-todo-br_demo_todo3')
    expect(orphanCard).toHaveTextContent('Sort old desk cables & archive paper receipts')

    // Run Sweep updates sweep timestamp
    fireEvent.click(within(drawer).getByRole('button', { name: /Run Sweep/i }))
    await waitFor(() => {
      expect(drawer).toHaveTextContent(/Last sweep:/i)
    })

    // Defer +7d increments deferral badge (2 -> 3)
    fireEvent.click(within(orphanCard).getByRole('button', { name: /Defer \+7d/i }))
    await waitFor(() => {
      expect(orphanCard).toHaveTextContent('Deferred ×3')
    })

    // Link todo to a goal node -> orphan list clears to 0
    fireEvent.click(within(orphanCard).getByRole('button', { name: /^Link$/i }))
    await waitFor(() => {
      expect(within(drawer).getByText(/Zero Orphan Busywork Detected/i)).toBeInTheDocument()
    })
  })

  it('synthesizes a Quarterly Double-Loop Executive Review memo and saves it to Second Brain', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    fireEvent.click(screen.getByTestId('open-executive-review-btn'))
    const modal = screen.getByTestId('executive-review-modal')
    expect(modal).toBeInTheDocument()

    fireEvent.click(within(modal).getByRole('button', { name: /Generate Memo/i }))

    await waitFor(() => {
      expect(within(modal).getByTestId('double-loop-questions')).toHaveTextContent(
        /still the right target/i,
      )
      expect(within(modal).getByTestId('flagged-milestones-section')).toHaveTextContent(
        'HSBC £20k Safety Buffer',
      )
    })

    // Toggle Markdown memo preview
    fireEvent.click(within(modal).getByRole('button', { name: /View Markdown Memo/i }))
    expect(within(modal).getByTestId('executive-review-markdown')).toHaveTextContent(
      /Quarterly Double-Loop Executive Review/i,
    )

    // Save to Second Brain
    fireEvent.click(within(modal).getByRole('button', { name: /Save to Second Brain/i }))
    await waitFor(() => {
      expect(within(modal).getByTestId('review-saved-to-brain-badge')).toBeInTheDocument()
    })
  })
})
