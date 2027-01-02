import { type GoalMapNode, type GoalNodeTier } from '../data/mockData'

export interface PositionedGoalNode {
  node: GoalMapNode
  x: number
  y: number
  angle: number
  radius: number
  width: number
  height: number
}

export interface PositionedGoalEdge {
  id: string
  sourceId: string
  targetId: string
  path: string
  sourceX: number
  sourceY: number
  targetX: number
  targetY: number
}

export interface GraphBounds {
  minX: number
  maxX: number
  minY: number
  maxY: number
  width: number
  height: number
  centerX: number
  centerY: number
}

export interface GoalMapLayoutResult {
  nodes: PositionedGoalNode[]
  edges: PositionedGoalEdge[]
  bounds: GraphBounds
}

export const TIER_RADII: Record<GoalNodeTier, number> = {
  core: 0,
  pillar: 225,
  milestone: 430,
  leaf: 625,
}

export const TIER_DIMENSIONS: Record<GoalNodeTier, { width: number; height: number }> = {
  core: { width: 224, height: 112 },
  pillar: { width: 176, height: 84 },
  milestone: { width: 196, height: 74 },
  leaf: { width: 176, height: 48 },
}

const TIER_ORDER: Record<GoalNodeTier, number> = {
  core: 0,
  pillar: 1,
  milestone: 2,
  leaf: 3,
}

function sortNodes(a: GoalMapNode, b: GoalMapNode): number {
  if (TIER_ORDER[a.tier] !== TIER_ORDER[b.tier]) {
    return TIER_ORDER[a.tier] - TIER_ORDER[b.tier]
  }
  if (a.sortOrder !== b.sortOrder) return a.sortOrder - b.sortOrder
  return a.title.localeCompare(b.title)
}

export function computeRadialEdgePath(
  sx: number,
  sy: number,
  tx: number,
  ty: number,
): string {
  const dx = tx - sx
  const dy = ty - sy
  // Smooth radial cubic Bezier: extend along source direction, arrive cleanly at target
  const c1x = sx + dx * 0.42
  const c1y = sy + dy * 0.42
  const c2x = tx - dx * 0.32
  const c2y = ty - dy * 0.32
  return `M ${sx.toFixed(1)} ${sy.toFixed(1)} C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${tx.toFixed(1)} ${ty.toFixed(1)}`
}

export function computeGoalMapLayout(nodes: GoalMapNode[]): GoalMapLayoutResult {
  if (nodes.length === 0) {
    return {
      nodes: [],
      edges: [],
      bounds: { minX: -300, maxX: 300, minY: -220, maxY: 220, width: 600, height: 440, centerX: 0, centerY: 0 },
    }
  }

  const byId = new Map<string, GoalMapNode>()
  const childrenMap = new Map<string, GoalMapNode[]>()
  for (const n of nodes) {
    byId.set(n.id, n)
  }

  const roots: GoalMapNode[] = []
  for (const n of nodes) {
    if (n.parentId && byId.has(n.parentId)) {
      const list = childrenMap.get(n.parentId) ?? []
      list.push(n)
      childrenMap.set(n.parentId, list)
    } else {
      roots.push(n)
    }
  }
  roots.sort(sortNodes)
  for (const list of childrenMap.values()) {
    list.sort(sortNodes)
  }

  // Weight each subtree by its leaf/descendant breadth so dense branches receive wider angular sectors
  const weightMemo = new Map<string, number>()
  const subtreeWeight = (id: string, depth = 0): number => {
    if (depth > 8) return 1
    const cached = weightMemo.get(id)
    if (cached !== undefined) return cached
    const kids = childrenMap.get(id) ?? []
    if (kids.length === 0) {
      weightMemo.set(id, 1)
      return 1
    }
    const total = kids.reduce((acc, k) => acc + subtreeWeight(k.id, depth + 1), 0)
    const w = Math.max(1, total)
    weightMemo.set(id, w)
    return w
  }

  const positioned = new Map<string, PositionedGoalNode>()

  const placeSubtree = (
    node: GoalMapNode,
    startAngle: number,
    endAngle: number,
    ringDepth: number,
  ) => {
    const midAngle = (startAngle + endAngle) / 2
    const radius = node.tier === 'core' && ringDepth === 0 ? 0 : TIER_RADII[node.tier]
    const x = radius === 0 ? 0 : Math.cos(midAngle) * radius
    const y = radius === 0 ? 0 : Math.sin(midAngle) * radius
    const dims = TIER_DIMENSIONS[node.tier]
    positioned.set(node.id, {
      node,
      x: Math.round(x * 10) / 10,
      y: Math.round(y * 10) / 10,
      angle: midAngle,
      radius,
      width: dims.width,
      height: dims.height,
    })

    const kids = childrenMap.get(node.id) ?? []
    if (kids.length === 0) return

    const totalWeight = kids.reduce((sum, k) => sum + subtreeWeight(k.id), 0)
    const span = endAngle - startAngle
    let cursor = startAngle
    for (const kid of kids) {
      const share = (subtreeWeight(kid.id) / Math.max(1, totalWeight)) * span
      placeSubtree(kid, cursor, cursor + share, ringDepth + 1)
      cursor += share
    }
  }

  // Start at -90deg (12 o'clock) so primary pillars spread symmetrically around the top/sides
  const fullStart = -Math.PI / 2
  const fullSpan = Math.PI * 2

  const coreRoots = roots.filter((r) => r.tier === 'core')
  const nonCoreRoots = roots.filter((r) => r.tier !== 'core')

  if (coreRoots.length === 1 && nonCoreRoots.length === 0) {
    placeSubtree(coreRoots[0], fullStart, fullStart + fullSpan, 0)
  } else {
    // Multiple roots (e.g. standalone pillars without a core, or core + detached pillars)
    if (coreRoots.length === 1) {
      const core = coreRoots[0]
      const dims = TIER_DIMENSIONS.core
      positioned.set(core.id, {
        node: core,
        x: 0,
        y: 0,
        angle: fullStart,
        radius: 0,
        width: dims.width,
        height: dims.height,
      })
      const topBranchRoots = [...(childrenMap.get(core.id) ?? []), ...nonCoreRoots].sort(sortNodes)
      const totalWeight = topBranchRoots.reduce((s, r) => s + subtreeWeight(r.id), 0)
      let cursor = fullStart
      for (const branch of topBranchRoots) {
        const share = (subtreeWeight(branch.id) / Math.max(1, totalWeight)) * fullSpan
        placeSubtree(branch, cursor, cursor + share, 1)
        cursor += share
      }
    } else {
      const totalWeight = roots.reduce((s, r) => s + subtreeWeight(r.id), 0)
      let cursor = fullStart
      for (const r of roots) {
        const share = (subtreeWeight(r.id) / Math.max(1, totalWeight)) * fullSpan
        placeSubtree(r, cursor, cursor + share, r.tier === 'core' ? 1 : 1)
        cursor += share
      }
    }
  }

  const positionedNodes = [...positioned.values()]
  const positionedEdges: PositionedGoalEdge[] = []

  for (const pn of positionedNodes) {
    const pid = pn.node.parentId
    if (!pid) continue
    const parentPos = positioned.get(pid)
    if (!parentPos) continue
    positionedEdges.push({
      id: `e_${pid}_${pn.node.id}`,
      sourceId: pid,
      targetId: pn.node.id,
      sourceX: parentPos.x,
      sourceY: parentPos.y,
      targetX: pn.x,
      targetY: pn.y,
      path: computeRadialEdgePath(parentPos.x, parentPos.y, pn.x, pn.y),
    })
  }

  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const pn of positionedNodes) {
    minX = Math.min(minX, pn.x - pn.width / 2 - 36)
    maxX = Math.max(maxX, pn.x + pn.width / 2 + 36)
    minY = Math.min(minY, pn.y - pn.height / 2 - 36)
    maxY = Math.max(maxY, pn.y + pn.height / 2 + 36)
  }

  const width = Math.max(320, maxX - minX)
  const height = Math.max(260, maxY - minY)

  return {
    nodes: positionedNodes,
    edges: positionedEdges,
    bounds: {
      minX,
      maxX,
      minY,
      maxY,
      width,
      height,
      centerX: (minX + maxX) / 2,
      centerY: (minY + maxY) / 2,
    },
  }
}

export function computeFitTransform(
  bounds: GraphBounds,
  viewportWidth: number,
  viewportHeight: number,
  padding = 32,
): { scale: number; tx: number; ty: number } {
  const safeW = Math.max(240, viewportWidth - padding * 2)
  const safeH = Math.max(200, viewportHeight - padding * 2)
  const rawScale = Math.min(safeW / bounds.width, safeH / bounds.height)
  const scale = Math.max(0.35, Math.min(1.15, Number(rawScale.toFixed(3))))
  const tx = viewportWidth / 2 - bounds.centerX * scale
  const ty = viewportHeight / 2 - bounds.centerY * scale
  return { scale, tx, ty }
}
