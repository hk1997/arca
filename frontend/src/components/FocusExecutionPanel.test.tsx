import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { ArcaProvider } from '../state/arcaStore'
import { GoalMindMapPanel } from './GoalMindMapPanel'

describe('Goal Mind Map Phase 2: Huberman Neuroscience & Focus Execution Layer', () => {
  afterEach(() => {
    localStorage.clear()
    window.history.replaceState({}, '', '/')
  })

  it('activates Foveal Focus Mode on Leaf Node click or Focus Lens toggle, blurs peripheral branches, and runs ultradian timer', () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Initially normal state (no peripheral blurring)
    expect(screen.getByTestId('goal-node-gmn_demo_p_wealth')).toHaveAttribute(
      'data-foveal-state',
      'normal',
    )

    // Clicking a Leaf Node activates Foveal Focus Mode
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_l_review'))

    // Active path (leaf -> milestone -> pillar -> core) stays crisp
    expect(screen.getByTestId('goal-node-gmn_demo_l_review')).toHaveAttribute(
      'data-foveal-state',
      'active',
    )
    expect(screen.getByTestId('goal-node-gmn_demo_m_ship')).toHaveAttribute(
      'data-foveal-state',
      'active',
    )
    expect(screen.getByTestId('goal-node-gmn_demo_p_craft')).toHaveAttribute(
      'data-foveal-state',
      'active',
    )
    expect(screen.getByTestId('goal-node-gmn_demo_core')).toHaveAttribute(
      'data-foveal-state',
      'active',
    )

    // Unrelated branches blur & dim into peripheral state
    const wealthPillar = screen.getByTestId('goal-node-gmn_demo_p_wealth')
    expect(wealthPillar).toHaveAttribute('data-foveal-state', 'peripheral')
    expect(wealthPillar.className).toContain('blur-[2px]')
    expect(wealthPillar.className).toContain('opacity-20')

    // Embedded 90-minute ultradian sprint timer renders with configurable presets
    expect(screen.getByTestId('focus-execution-panel')).toBeInTheDocument()
    expect(screen.getByTestId('ultradian-timer-display')).toHaveTextContent('90:00')

    fireEvent.click(screen.getByRole('button', { name: '45m' }))
    expect(screen.getByTestId('ultradian-timer-display')).toHaveTextContent('45:00')

    fireEvent.click(screen.getByRole('button', { name: 'Start Sprint' }))
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Pause' }))
    expect(screen.getByRole('button', { name: /^(Start|Resume) Sprint$/i })).toBeInTheDocument()

    // Exit Focus Lens restores normal canvas state
    fireEvent.click(screen.getByRole('button', { name: 'Exit Foveal Focus Mode' }))
    expect(screen.getByTestId('goal-node-gmn_demo_p_wealth')).toHaveAttribute(
      'data-foveal-state',
      'normal',
    )

    // Toggling the Focus Lens button in the toolbar re-enters Foveal Focus Mode
    fireEvent.click(screen.getByTestId('focus-lens-toggle'))
    expect(screen.getByTestId('focus-execution-panel')).toBeInTheDocument()
    expect(screen.getByTestId('goal-node-gmn_demo_p_wealth')).toHaveAttribute(
      'data-foveal-state',
      'peripheral',
    )
  })

  it('captures Milestone Pre-Mortem fields on create and surfaces Recovery Rule alert on Amber/Red milestones', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Demo milestone gmn_demo_m_ship is at 50% (Amber) with a saved pre-mortem -> Recovery Rule Triggered alert appears
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_m_ship'))
    const recoveryAlert = screen.getByTestId('premortem-recovery-alert')
    expect(recoveryAlert).toBeInTheDocument()
    expect(recoveryAlert).toHaveTextContent(/Recovery Rule Triggered/i)
    expect(recoveryAlert).toHaveTextContent(/Enable Focus Lens/i)

    // Inline pre-mortem editor persists updated rule
    fireEvent.click(screen.getByRole('button', { name: 'Edit Pre-Mortem' }))
    fireEvent.change(screen.getByLabelText('Immediate recovery rule'), {
      target: { value: 'Take a 2-minute physiological sigh and ship one small PR.' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Pre-Mortem' }))
    await waitFor(() => {
      expect(screen.getByTestId('premortem-recovery-alert')).toHaveTextContent(
        'Take a 2-minute physiological sigh and ship one small PR.',
      )
    })

    // Creating a new Milestone Node includes structured Foreshadowing Failure fields
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_p_craft'))
    fireEvent.click(screen.getByRole('button', { name: /Add Milestone/i }))
    expect(screen.getByTestId('milestone-premortem-form-section')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Publish Design Doc' } })
    fireEvent.change(screen.getByLabelText('What is the most likely point of failure?'), {
      target: { value: 'Perfectionism stalls first draft' },
    })
    fireEvent.change(
      screen.getByLabelText('What is your immediate recovery rule when this happens?'),
      {
        target: { value: 'Write ugly 5-bullet outline in 15 minutes' },
      },
    )
    fireEvent.click(screen.getByRole('button', { name: 'Create Goal Node' }))

    await waitFor(() => {
      expect(screen.getByTestId('milestone-premortem-card')).toHaveTextContent(
        'Perfectionism stalls first draft',
      )
      expect(screen.getByTestId('milestone-premortem-card')).toHaveTextContent(
        'Write ugly 5-bullet outline in 15 minutes',
      )
    })
  })

  it('tracks completed sprints with Dopamine RPE calibration, NSDR break prompt, and Ultradian Guardrail overload nudge', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Demo state starts with 2 completed sprints + 1 high-friction leaf scheduled today = 3 deep bouts (caution)
    const banner = screen.getByTestId('ultradian-guardrail-banner')
    expect(banner).toHaveTextContent(/3\/3 deep bouts/i)
    expect(screen.getByTestId('ultradian-recovery-nudge')).toBeInTheDocument()

    // Select active Leaf Node and complete a sprint with RPE 8 + friction note (not marking leaf done -> adds a 4th bout -> overloaded!)
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_l_gym'))
    fireEvent.click(screen.getByRole('button', { name: /Complete Sprint/i }))

    expect(screen.getByTestId('rpe-calibration-form')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Effort RPE 8' }))
    fireEvent.change(screen.getByLabelText('Friction Overcome Note'), {
      target: { value: 'Low afternoon energy, pushed through first 10 minutes' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Focus Sprint' }))

    await waitFor(() => {
      // 20-minute NSDR recovery break prompt appears
      expect(screen.getByTestId('nsdr-break-prompt')).toBeInTheDocument()
      // Recent sprint history shows logged friction note and RPE 8/10
      expect(
        screen.getByText('Low afternoon energy, pushed through first 10 minutes'),
      ).toBeInTheDocument()
      // Guardrail escalates to overloaded (4/3 deep bouts) with recovery nudge
      expect(screen.getByTestId('ultradian-guardrail-banner')).toHaveAttribute(
        'data-load-status',
        'overloaded',
      )
      expect(screen.getByTestId('ultradian-recovery-nudge')).toHaveTextContent(/NSDR/i)
    })

    // No static streak badges or confetti spam
    expect(screen.queryByText(/streak badge/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/confetti/i)).not.toBeInTheDocument()
  })
})
