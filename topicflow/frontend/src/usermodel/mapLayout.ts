// Layout of the profile's interest map (pure, unit-tested). Built only from profile data:
//   clusters = the fixed five categories (always all five, in their fixed order around the centre)
//   nodes    = interests, area ~ support days (legacy: evidence count), placed on a sunflower inside their cluster
//   edges    = a Cultural-Affinity roll-up -> each interest it includes (by name / alias), nothing else
// No relation is inferred here; an interest without a roll-up has no edges.

import type { Category, UserInterest } from '../api/client.ts'
import { CATEGORY_ORDER } from './view.ts'

export interface MapNode { id: string; x: number; y: number; r: number; category: Category; label: boolean }
export interface MapEdge { from: string; to: string }
export interface MapCluster { category: Category; x: number; y: number; r: number; count: number }
export interface MapLayout { width: number; height: number; viewBox: [number, number, number, number]; clusters: MapCluster[]; nodes: MapNode[]; edges: MapEdge[] }

const GOLDEN = Math.PI * (3 - Math.sqrt(5))
const LABELS_PER_CLUSTER = 5

function weight(i: UserInterest): number {
  return i.support_days ?? i.evidence_count
}

export function nodeRadius(i: UserInterest): number {
  return Math.max(7, Math.min(24, 6 + 3 * Math.sqrt(Math.max(0, weight(i)))))
}

export function layoutMap(interests: UserInterest[], width = 900, height = 560): MapLayout {
  const cx = width / 2
  const cy = height / 2
  const rx = width * 0.31
  const ry = height * 0.3
  const clusters: MapCluster[] = []
  const nodes: MapNode[] = []
  CATEGORY_ORDER.forEach((category, k) => {
    const angle = -Math.PI / 2 + (k * 2 * Math.PI) / CATEGORY_ORDER.length
    const x = cx + rx * Math.cos(angle)
    const y = cy + ry * Math.sin(angle)
    const members = interests.filter((i) => i.categories[0] === category).sort((a, b) => weight(b) - weight(a) || a.canonical_name.localeCompare(b.canonical_name))
    let extent = 34
    // sunflower spacing from the cluster's largest node, so neighbours (and their labels) never overlap
    const step = Math.max(...members.map(nodeRadius), 7) * 1.7 + 14
    members.forEach((i, n) => {
      const r = nodeRadius(i)
      const dist = n === 0 ? 0 : step * Math.sqrt(n)
      const a = n * GOLDEN
      nodes.push({ id: i.interest_id, x: x + dist * Math.cos(a), y: y + dist * Math.sin(a), r, category, label: n < LABELS_PER_CLUSTER })
      extent = Math.max(extent, dist + r + 10)
    })
    clusters.push({ category, x, y, r: extent, count: members.length })
  })
  const byName = new Map<string, string>()
  const key = (s: string) => s.toLowerCase().replace(/[\s\-·_]+/g, '')
  for (const i of interests) for (const n of [i.canonical_name, ...(i.aliases ?? [])]) if (!byName.has(key(n))) byName.set(key(n), i.interest_id)
  const edges: MapEdge[] = []
  for (const i of interests) {
    for (const member of i.includes ?? []) {
      const to = byName.get(key(member))
      if (to && to !== i.interest_id) edges.push({ from: i.interest_id, to })
    }
  }
  // the drawing grows with the profile: fit every cluster (with its label above) and every node label (below)
  const xs = clusters.flatMap((c) => [c.x - c.r, c.x + c.r]).concat(nodes.flatMap((n) => [n.x - n.r - 40, n.x + n.r + 40]))
  const ys = clusters.flatMap((c) => [c.y - c.r - 26, c.y + c.r]).concat(nodes.flatMap((n) => [n.y - n.r, n.y + n.r + 20]))
  const x0 = Math.min(0, ...xs) - 8
  const y0 = Math.min(0, ...ys) - 8
  const viewBox: [number, number, number, number] = [x0, y0, Math.max(width, ...xs) + 8 - x0, Math.max(height, ...ys) + 8 - y0]
  return { width, height, viewBox, clusters, nodes, edges }
}
