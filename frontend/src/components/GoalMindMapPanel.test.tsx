import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { App } from '../App'
import { type GoalMapNode } from '../data/mockData'
import { computeFitTransform, computeGoalMapLayout } from '../lib/goalMapLayout'
import { ArcaProvider } from '../state/arcaStore'
import { GoalMindMapPanel } from './GoalMindMapPanel'

function makeLayoutNode(overrides: Partial<GoalMapNode> & { id: string; tier: GoalMapNode['tier'] }): GoalMapNode {
  return {
    visibility: 'solo',
    parentId: null,
    title: overrides.id,
    description: '',
    status: 'active',
    sortOrder: 0,
    binding: null,
    telemetry: {
      source: 'none',
      resolved: true,
      progressPct: null,
      displayValue: '',
      isCompleted: false,
    },
    health: 'neutral',
    childCount: 0,
    ...overrides,
  }
}

describe('goalMapLayout', () => {
  it('places core at origin and radial tiers outward with smooth Bezier edges', () => {
    const nodes: GoalMapNode[] = [
      makeLayoutNode({ id: 'c1', tier: 'core', title: 'North Star' }),
      makeLayoutNode({ id: 'p1', tier: 'pillar', parentId: 'c1', title: 'Wealth' }),
      makeLayoutNode({ id: 'p2', tier: 'pillar', parentId: 'c1', title: 'Health' }),
      makeLayoutNode({ id: 'm1', tier: 'milestone', parentId: 'p1', title: 'ISA' }),
      makeLayoutNode({ id: 'l1', tier: 'leaf', parentId: 'm1', title: 'Auto-transfer' }),
    ]

    const layout = computeGoalMapLayout(nodes)
    expect(layout.nodes).toHaveLength(5)
    expect(layout.edges).toHaveLength(4)

    const byId = new Map(layout.nodes.map((n) => [n.node.id, n]))
    expect(byId.get('c1')?.x).toBe(0)
    expect(byId.get('c1')?.y).toBe(0)
    expect(byId.get('p1')?.radius).toBe(225)
    expect(byId.get('m1')?.radius).toBe(430)
    expect(byId.get('l1')?.radius).toBe(625)
    expect(layout.edges[0].path).toContain('C ')

    const fit = computeFitTransform(layout.bounds, 800, 600)
    expect(fit.scale).toBeGreaterThanOrEqual(0.35)
    expect(fit.scale).toBeLessThanOrEqual(1.15)
  })

  it('handles empty graphs without NaN bounds', () => {
    const empty = computeGoalMapLayout([])
    expect(empty.nodes).toEqual([])
    expect(empty.edges).toEqual([])
    expect(Number.isFinite(empty.bounds.width)).toBe(true)
  })
})

describe('GoalMindMapPanel & Telemetry Lens', () => {
  afterEach(() => {
    localStorage.clear()
    window.history.replaceState({}, '', '/')
  })

  it('renders 4-tier radial graph, Telemetry Lens rings, pillar health, and faded completed leaves', () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Lens switcher bar: Telemetry active, Focus (Phase 2) enabled, Alignment (Phase 3) disabled
    const telemetryTab = screen.getByRole('tab', { name: /Telemetry/i })
    const focusTab = screen.getByRole('tab', { name: /Focus/i })
    const alignmentTab = screen.getByRole('tab', { name: /Alignment/i })
    expect(telemetryTab).toHaveAttribute('aria-selected', 'true')
    expect(focusTab).not.toBeDisabled()
    expect(alignmentTab).toBeDisabled()

    // Core, Pillars, Milestones, and Leaves render on canvas
    expect(screen.getByTestId('goal-node-gmn_demo_core')).toBeInTheDocument()
    expect(screen.getByTestId('goal-node-gmn_demo_p_wealth')).toHaveAttribute('data-health', 'green')
    expect(screen.getByTestId('goal-node-gmn_demo_m_bench')).toHaveTextContent('72.5 / 80 kg')

    // Completed leaf fades cleanly with opacity-50 + data-completed="true"
    const completedLeaf = screen.getByTestId('goal-node-gmn_demo_l_isa')
    expect(completedLeaf).toHaveAttribute('data-completed', 'true')
    expect(completedLeaf.className).toContain('opacity-50')

    // Active leaf is not faded
    const activeLeaf = screen.getByTestId('goal-node-gmn_demo_l_review')
    expect(activeLeaf).toHaveAttribute('data-completed', 'false')

    // Zoom controls update zoom percentage
    const zoomReadout = screen.getByTestId('goal-map-zoom-level')
    const initialZoom = zoomReadout.textContent
    fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }))
    expect(zoomReadout.textContent).not.toBe(initialZoom)
    fireEvent.click(screen.getByRole('button', { name: 'Reset view' }))
    expect(zoomReadout.textContent).toBe('72%')
  })

  it('supports inspecting, creating with live binding, toggling completion, and deleting nodes', async () => {
    render(
      <ArcaProvider>
        <GoalMindMapPanel />
      </ArcaProvider>,
    )

    // Inspect Wealth pillar and add a new milestone bound to Trading 212 ISA portfolio
    fireEvent.click(screen.getByTestId('goal-node-gmn_demo_p_wealth'))
    fireEvent.click(screen.getByRole('button', { name: /Add Milestone/i }))

    fireEvent.change(screen.getByLabelText('Title'), { target: { value: '£50k ISA Target' } })
    fireEvent.change(screen.getByLabelText('Data Source'), { target: { value: 'portfolio' } })
    fireEvent.change(screen.getByLabelText('Portfolio'), { target: { value: 'port-t212' } })
    fireEvent.change(screen.getByLabelText('Target Value'), { target: { value: '50000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Goal Node' }))

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Milestone: £50k ISA Target/i })).toBeInTheDocument()
    })

    // Select an active leaf and mark complete -> fades cleanly
    const reviewLeaf = screen.getByTestId('goal-node-gmn_demo_l_review')
    expect(reviewLeaf).toHaveAttribute('data-completed', 'false')
    fireEvent.click(reviewLeaf)
    fireEvent.click(screen.getByRole('button', { name: /Mark Complete/i }))
    await waitFor(() => {
      expect(screen.getByTestId('goal-node-gmn_demo_l_review')).toHaveAttribute(
        'data-completed',
        'true',
      )
    })

    // Delete that leaf node via inspector drawer
    fireEvent.click(screen.getByRole('button', { name: 'Delete selected node' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }))
    await waitFor(() => {
      expect(screen.queryByTestId('goal-node-gmn_demo_l_review')).not.toBeInTheDocument()
    })
  })

  it('opens Goal Mind Map from both Brain sub-tab and Hub Financial Goals launcher', () => {
    render(<App />)

    // Launch directly from Hub -> Goal Mind Map
    fireEvent.click(screen.getAllByRole('button', { name: 'Hub' })[0])
    fireEvent.click(screen.getByRole('button', { name: /Goal Mind Map/i }))
    expect(screen.getByTestId('goal-mind-map-panel')).toBeInTheDocument()

    // Switch back to Brain All and re-open via Goal Map sub-tab
    fireEvent.click(screen.getByRole('button', { name: /^All \(/i }))
    expect(screen.queryByTestId('goal-mind-map-panel')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Goal Map/i }))
    expect(screen.getByTestId('goal-mind-map-panel')).toBeInTheDocument()
  })
})
