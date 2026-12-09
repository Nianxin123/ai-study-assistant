<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  FileText,
  Focus,
  Info,
  Layers3,
  LoaderCircle,
  Maximize2,
  MessageSquareText,
  Minus,
  Network,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  UploadCloud,
  X,
} from 'lucide-vue-next'
import { api } from '../lib/api'
import { formatNumber } from '../lib/format'

const props = defineProps({
  projectId: { type: String, default: '' },
  documents: { type: Array, default: () => [] },
  settings: { type: Object, default: () => ({}) },
  active: { type: Boolean, default: false },
})

const emit = defineEmits(['toast', 'pick-files', 'open-settings', 'ask-concept'])

const NODE_TYPES = ['概念', '技术', '方法', '应用']
const TYPE_META = {
  概念: { fill: '#b8472d', wash: '#f6e3da', text: '#8f3522' },
  技术: { fill: '#456477', wash: '#e4edf0', text: '#35505f' },
  方法: { fill: '#4d6745', wash: '#e8efe3', text: '#3d5636' },
  应用: { fill: '#a4782f', wash: '#f2e7cf', text: '#855f21' },
}

const graph = ref(null)
const stale = ref(false)
const loading = ref(true)
const generating = ref(false)
const selectedId = ref(null)
const hoverId = ref(null)
const searchQuery = ref('')
const hiddenTypes = ref([])
const focusMode = ref(true)
const expandedSource = ref('')
const stageRef = ref(null)
const svgRef = ref(null)
const size = ref({ width: 900, height: 560 })
const zoom = ref(1)
const pan = ref({ x: 0, y: 0 })
const layoutVersion = ref(0)

let simNodes = []
let simEdges = []
let rafId = 0
let alpha = 0
let lastFrame = 0
let dragging = null
let panning = null
let stageObserver = null
let stageVisible = false

const graphNodes = computed(() => graph.value?.nodes || [])
const graphEdges = computed(() => graph.value?.edges || [])
const nodeById = computed(() => {
  const map = {}
  for (const node of graphNodes.value) map[node.id] = node
  return map
})
const activeTypeSet = computed(
  () => new Set(NODE_TYPES.filter((type) => !hiddenTypes.value.includes(type))),
)
const typeCounts = computed(() => {
  const counts = {}
  for (const type of NODE_TYPES) counts[type] = 0
  for (const node of graphNodes.value) {
    if (counts[node.type] === undefined) counts[node.type] = 0
    counts[node.type] += 1
  }
  return counts
})
const visibleTypes = computed(() =>
  NODE_TYPES.filter((type) => (typeCounts.value[type] || 0) > 0),
)
const stats = computed(() => {
  const fallback = {
    nodes: graphNodes.value.length,
    edges: graphEdges.value.length,
    documents: props.documents.length,
    chars: 0,
  }
  return { ...fallback, ...(graph.value?.stats || {}) }
})
const sourceDocIdSet = computed(() => new Set(graph.value?.source_doc_ids || []))
const documentIdSet = computed(() => new Set(props.documents.map((doc) => doc.id)))
const locallyStale = computed(() => {
  if (!graph.value) return false
  if (sourceDocIdSet.value.size !== documentIdSet.value.size) return true
  for (const id of documentIdSet.value) {
    if (!sourceDocIdSet.value.has(id)) return true
  }
  return false
})
const isStale = computed(() => stale.value || locallyStale.value)
const selectedNode = computed(() =>
  selectedId.value ? nodeById.value[selectedId.value] || null : null,
)
const selectedMeta = computed(
  () => TYPE_META[selectedNode.value?.type] || TYPE_META['概念'],
)
const topNodes = computed(() =>
  [...graphNodes.value]
    .filter((node) => activeTypeSet.value.has(node.type))
    .sort(
      (left, right) =>
        (right.degree || 0) - (left.degree || 0) ||
        String(left.name).localeCompare(String(right.name), 'zh'),
    )
    .slice(0, 7),
)
const relations = computed(() => {
  const node = selectedNode.value
  if (!node) return []
  const result = []
  for (const edge of graphEdges.value) {
    let otherId = ''
    let direction = 'out'
    if (edge.source === node.id) otherId = edge.target
    else if (edge.target === node.id) {
      otherId = edge.source
      direction = 'in'
    }
    if (!otherId) continue
    const other = nodeById.value[otherId]
    if (!other) continue
    result.push({
      id: edge.id,
      relation: edge.relation || '相关',
      direction,
      other,
    })
  }
  return result.sort((left, right) => {
    const order = left.direction === right.direction ? 0 : left.direction === 'out' ? -1 : 1
    return order || String(left.relation).localeCompare(String(right.relation), 'zh')
  })
})
const searchMatches = computed(() => {
  const query = searchQuery.value.trim().toLowerCase()
  if (!query) return null
  const matches = new Set()
  for (const node of graphNodes.value) {
    const haystack = `${node.name || ''} ${node.summary || ''}`.toLowerCase()
    if (haystack.includes(query)) matches.add(node.id)
  }
  return matches
})
const focusAnchor = computed(() => selectedId.value || hoverId.value || '')
const focusSet = computed(() => {
  const anchor = focusAnchor.value
  if (!anchor) return null
  const result = new Set([anchor])
  for (const edge of graphEdges.value) {
    if (edge.source === anchor) result.add(edge.target)
    if (edge.target === anchor) result.add(edge.source)
  }
  return result
})
const dimmedIds = computed(() => {
  const dimmed = new Set()
  if (searchMatches.value) {
    for (const node of graphNodes.value) {
      if (!searchMatches.value.has(node.id)) dimmed.add(node.id)
    }
  }
  if (focusMode.value && focusSet.value) {
    for (const node of graphNodes.value) {
      if (!focusSet.value.has(node.id)) dimmed.add(node.id)
    }
  }
  return dimmed
})
const renderNodes = computed(() => {
  // layoutVersion is the render clock for the hand-written force simulation.
  layoutVersion.value
  const dimmed = dimmedIds.value
  const currentZoom = zoom.value
  const nodes = simNodes
    .filter((node) => activeTypeSet.value.has(node.type))
    .map((node) => ({
      ...node,
      opacity: dimmed.has(node.id) ? 0.2 : 1,
      textOpacity: dimmed.has(node.id) ? 0.28 : 1,
      label: truncateName(node.name),
      labelY: node.radius + 14,
      showLabel:
        (node.degree || 0) >= 2 ||
        currentZoom >= 1.22 ||
        node.id === selectedId.value ||
        node.id === hoverId.value,
    }))

  // A tiny greedy label placer: keep the map readable without a layout library.
  const boxes = []
  const ordered = [...nodes].sort(
    (left, right) => labelPriority(right) - labelPriority(left),
  )
  for (const node of ordered) {
    if (!node.showLabel) continue
    const width = estimateLabelWidth(node.label)
    const options = [node.radius + 14, -node.radius - 7]
    let placed = false
    for (const offset of options) {
      const box = {
        left: node.x - width / 2 - 2,
        right: node.x + width / 2 + 2,
        top: node.y + offset - 10,
        bottom: node.y + offset + 3,
      }
      const inside =
        box.top > 5 &&
        box.bottom < size.value.height - 5 &&
        box.left > -4 &&
        box.right < size.value.width + 4
      const collides = boxes.some(
        (other) =>
          box.left < other.right &&
          box.right > other.left &&
          box.top < other.bottom &&
          box.bottom > other.top,
      )
      if (inside && !collides) {
        node.labelY = offset
        boxes.push(box)
        placed = true
        break
      }
    }
    if (!placed) node.showLabel = false
  }
  return nodes
})
const renderEdges = computed(() => {
  layoutVersion.value
  const dimmed = dimmedIds.value
  const anchor = focusAnchor.value
  const nodeMap = new Map(simNodes.map((node) => [node.id, node]))
  return simEdges
    .filter((edge) => activeTypeSet.value.has(edge.a.type) && activeTypeSet.value.has(edge.b.type))
    .map((edge) => {
      const a = nodeMap.get(edge.a.id)
      const b = nodeMap.get(edge.b.id)
      if (!a || !b) return null
      const dx = b.x - a.x
      const dy = b.y - a.y
      const distance = Math.hypot(dx, dy) || 1
      const ux = dx / distance
      const uy = dy / distance
      const x1 = a.x + ux * (a.radius + 1)
      const y1 = a.y + uy * (a.radius + 1)
      const x2 = b.x - ux * (b.radius + 4)
      const y2 = b.y - uy * (b.radius + 4)
      const active = anchor && (a.id === anchor || b.id === anchor)
      const muted = dimmed.has(a.id) || dimmed.has(b.id)
      const weak = edge.relation === '同主题' || edge.relation === '相关'
      return {
        ...edge,
        a,
        b,
        x1,
        y1,
        x2,
        y2,
        active: Boolean(active),
        weak,
        opacity: muted ? 0.08 : active ? 0.8 : weak ? 0.24 : 0.4,
        width: 0.8 + Math.min(1.7, Math.max(0.5, Number(edge.weight) || 1) * 0.18),
      }
    })
    .filter(Boolean)
})
const edgeLabels = computed(() => {
  const anchor = focusAnchor.value
  if (!anchor) return []
  return renderEdges.value
    .filter((edge) => edge.active)
    .slice(0, 18)
    .map((edge) => ({
      id: edge.id,
      x: (edge.x1 + edge.x2) / 2,
      y: (edge.y1 + edge.y2) / 2 - 5,
      text: edge.relation,
    }))
})
const transform = computed(
  () => `translate(${pan.value.x.toFixed(2)} ${pan.value.y.toFixed(2)}) scale(${zoom.value.toFixed(3)})`,
)
const coreSummary = computed(() => {
  if (!graph.value) return ''
  return graph.value.overview || '从资料与学习计划中抽取知识点，并按语义线索连接成可探索的地图。'
})
const titleParts = computed(() => {
  const title = String(graph.value?.title || '知识地图').trim()
  const match = title.match(/^(.+?)[：:]\s*(.+)$/)
  if (match) return { main: match[1], sub: match[2] }
  return { main: title, sub: '' }
})

watch(
  () => props.projectId,
  () => {
    loadGraph()
  },
  { immediate: true },
)

watch(
  () => graph.value?.id,
  async () => {
    selectedId.value = null
    expandedSource.value = ''
    searchQuery.value = ''
    await nextTick()
    observeStage()
    buildSimulation()
  },
)

watch(
  () => props.active,
  async (active) => {
    if (!active) return
    await nextTick()
    observeStage()
    if (simNodes.length) {
      fitView()
      alpha = Math.max(alpha, 0.18)
      runSimulation()
    }
  },
)

onMounted(async () => {
  await nextTick()
  observeStage()
})

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId)
  rafId = 0
  stageObserver?.disconnect()
  stageObserver = null
})

async function loadGraph() {
  const projectId = props.projectId
  loading.value = true
  try {
    const data = await api.getGraph(projectId || null)
    if (projectId !== props.projectId) return
    graph.value = data.graph || null
    stale.value = Boolean(data.stale)
  } catch (error) {
    if (projectId !== props.projectId) return
    graph.value = null
    stale.value = false
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    if (projectId === props.projectId) loading.value = false
  }
}

async function generateGraph() {
  if (generating.value) return
  if (!props.documents.length) {
    emit('pick-files')
    return
  }
  generating.value = true
  try {
    const data = await api.generateGraph({ projectId: props.projectId || null })
    graph.value = data.graph || null
    stale.value = false
    selectedId.value = null
    emit('toast', {
      message:
        data.graph?.generated_by === 'llm'
          ? '知识图谱已梳理完成。'
          : '知识图谱已生成，可以开始探索了。',
      type: 'success',
    })
    await nextTick()
    observeStage()
  } catch (error) {
    emit('toast', { message: error.message, type: 'error' })
  } finally {
    generating.value = false
  }
}

function observeStage() {
  if (!stageRef.value) return
  const rect = stageRef.value.getBoundingClientRect()
  if (rect.width > 10 && rect.height > 10) {
    stageVisible = true
    applySize(rect.width, rect.height)
  }
  if (stageObserver) stageObserver.disconnect()
  stageObserver = new ResizeObserver((entries) => {
    const box = entries[0]?.contentRect
    if (!box || box.width < 10 || box.height < 10) return
    const wasVisible = stageVisible
    stageVisible = true
    applySize(box.width, box.height)
    if (!wasVisible && simNodes.length) {
      // The stage was measured while its tab was hidden; fit once it appears.
      fitView()
      alpha = Math.max(alpha, 0.2)
      runSimulation()
    }
  })
  stageObserver.observe(stageRef.value)
}

function applySize(width, height) {
  const previous = size.value
  size.value = { width, height }
  if (previous.width > 10 && previous.height > 10 && simNodes.length) {
    const dx = (width - previous.width) / 2
    const dy = (height - previous.height) / 2
    for (const node of simNodes) {
      node.x += dx
      node.y += dy
    }
    layoutVersion.value += 1
  }
}

function radiusFor(node) {
  const degree = Number(node.degree) || 0
  return 8.5 + Math.min(10, Math.sqrt(degree) * 3.2)
}

function initialPositions(nodes) {
  const width = size.value.width || 900
  const height = size.value.height || 560
  const centerX = width / 2
  const centerY = height / 2
  const ring = Math.min(width, height) * 0.31
  nodes.forEach((node, index) => {
    const angle = (index / Math.max(1, nodes.length)) * Math.PI * 2 - Math.PI / 2
    const wobble = ((index % 7) - 3) * 5
    node.x = centerX + Math.cos(angle) * (ring + wobble)
    node.y = centerY + Math.sin(angle) * (ring + wobble)
  })
}

function buildSimulation() {
  if (!graph.value) {
    simNodes = []
    simEdges = []
    layoutVersion.value += 1
    return
  }
  const nodes = graph.value.nodes.map((node, index) => ({
    ...node,
    index,
    radius: radiusFor(node),
    x: 0,
    y: 0,
    vx: 0,
    vy: 0,
    pinned: false,
  }))
  initialPositions(nodes)
  const byId = new Map(nodes.map((node) => [node.id, node]))
  const edges = []
  for (const edge of graph.value.edges) {
    const a = byId.get(edge.source)
    const b = byId.get(edge.target)
    if (!a || !b) continue
    edges.push({ ...edge, a, b })
  }
  simNodes = nodes
  simEdges = edges
  alpha = 1
  layoutVersion.value += 1
  fitView()
  runSimulation()
}

function runSimulation() {
  if (!simNodes.length) return
  if (rafId) cancelAnimationFrame(rafId)
  rafId = 0
  lastFrame = 0
  rafId = requestAnimationFrame(stepSimulation)
}

function stepSimulation(time) {
  rafId = 0
  if (!lastFrame) lastFrame = time
  const dt = Math.min(2.2, Math.max(0.45, (time - lastFrame) / 16.667))
  lastFrame = time
  if (alpha > 0.012 || dragging) {
    tickSimulation(dt)
    alpha *= 0.985
    layoutVersion.value += 1
    rafId = requestAnimationFrame(stepSimulation)
  } else {
    alpha = 0
  }
}

function tickSimulation(dt) {
  const width = size.value.width || 900
  const height = size.value.height || 560
  const padding = 46
  const centerX = width / 2
  const centerY = height / 2

  for (let index = 0; index < simNodes.length; index += 1) {
    const a = simNodes[index]
    for (let other = index + 1; other < simNodes.length; other += 1) {
      const b = simNodes[other]
      let dx = b.x - a.x
      let dy = b.y - a.y
      let distanceSquared = dx * dx + dy * dy
      if (distanceSquared < 0.01) {
        dx = (index % 3) - 1 || 0.5
        dy = (other % 3) - 1 || 0.5
        distanceSquared = dx * dx + dy * dy
      }
      const distance = Math.sqrt(distanceSquared)
      const minDistance = a.radius + b.radius + 9
      const repulsion = (2850 / (distanceSquared + 180)) * dt
      const ux = dx / distance
      const uy = dy / distance
      a.vx -= ux * repulsion
      a.vy -= uy * repulsion
      b.vx += ux * repulsion
      b.vy += uy * repulsion
      if (distance < minDistance) {
        const overlap = ((minDistance - distance) / distance) * 0.2 * dt
        a.x -= dx * overlap
        a.y -= dy * overlap
        b.x += dx * overlap
        b.y += dy * overlap
      }
    }
  }

  for (const edge of simEdges) {
    const a = edge.a
    const b = edge.b
    const dx = b.x - a.x
    const dy = b.y - a.y
    const distance = Math.hypot(dx, dy) || 1
    const weight = Math.max(0.5, Number(edge.weight) || 1)
    const target = 82 + a.radius + b.radius + Math.min(34, weight * 7)
    const pull = ((distance - target) / distance) * 0.019 * dt
    const fx = dx * pull
    const fy = dy * pull
    a.vx += fx
    a.vy += fy
    b.vx -= fx
    b.vy -= fy
  }

  for (const node of simNodes) {
    if (node.pinned) {
      node.vx = 0
      node.vy = 0
      continue
    }
    node.vx += (centerX - node.x) * 0.0017 * dt
    node.vy += (centerY - node.y) * 0.0017 * dt
    node.vx *= 0.86
    node.vy *= 0.86
    const speed = Math.hypot(node.vx, node.vy)
    if (speed > 13) {
      node.vx = (node.vx / speed) * 13
      node.vy = (node.vy / speed) * 13
    }
    node.x += node.vx * dt
    node.y += node.vy * dt
    node.x = Math.min(width - padding, Math.max(padding, node.x))
    node.y = Math.min(height - padding, Math.max(padding, node.y))
  }
}

function fitView() {
  if (!simNodes.length) {
    zoom.value = 1
    pan.value = { x: 0, y: 0 }
    return
  }
  const visible = simNodes.filter((node) => activeTypeSet.value.has(node.type))
  const nodes = visible.length ? visible : simNodes
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const node of nodes) {
    minX = Math.min(minX, node.x - node.radius)
    maxX = Math.max(maxX, node.x + node.radius)
    minY = Math.min(minY, node.y - node.radius - 20)
    maxY = Math.max(maxY, node.y + node.radius + 8)
  }
  const width = size.value.width || 900
  const height = size.value.height || 560
  const boxWidth = Math.max(60, maxX - minX)
  const boxHeight = Math.max(60, maxY - minY)
  // Phones get a slightly tighter “core view” instead of shrinking 48 labels
  // into an unreadable thumbnail; the canvas can still be panned and zoomed.
  const minimumZoom = width < 560 ? 1 : 0.45
  const nextZoom = Math.max(
    minimumZoom,
    Math.min(1.65, Math.min((width - 96) / boxWidth, (height - 96) / boxHeight)),
  )
  zoom.value = Number(nextZoom.toFixed(3))
  pan.value = {
    x: width / 2 - ((minX + maxX) / 2) * nextZoom,
    y: height / 2 - ((minY + maxY) / 2) * nextZoom,
  }
}

function zoomBy(factor) {
  const width = size.value.width || 900
  const height = size.value.height || 560
  const screenX = width / 2
  const screenY = height / 2
  const worldX = (screenX - pan.value.x) / zoom.value
  const worldY = (screenY - pan.value.y) / zoom.value
  const nextZoom = Math.max(0.35, Math.min(2.5, zoom.value * factor))
  zoom.value = Number(nextZoom.toFixed(3))
  pan.value = {
    x: screenX - worldX * nextZoom,
    y: screenY - worldY * nextZoom,
  }
}

function onWheel(event) {
  event.preventDefault()
  const rect = svgRef.value?.getBoundingClientRect()
  if (!rect) return
  const screenX = event.clientX - rect.left
  const screenY = event.clientY - rect.top
  const worldX = (screenX - pan.value.x) / zoom.value
  const worldY = (screenY - pan.value.y) / zoom.value
  const factor = event.deltaY > 0 ? 0.9 : 1.1
  const nextZoom = Math.max(0.35, Math.min(2.5, zoom.value * factor))
  zoom.value = Number(nextZoom.toFixed(3))
  pan.value = {
    x: screenX - worldX * nextZoom,
    y: screenY - worldY * nextZoom,
  }
}

function worldPoint(event) {
  const rect = svgRef.value?.getBoundingClientRect()
  if (!rect) return { x: 0, y: 0 }
  return {
    x: (event.clientX - rect.left - pan.value.x) / zoom.value,
    y: (event.clientY - rect.top - pan.value.y) / zoom.value,
  }
}

function startNodeDrag(event, node) {
  if (event.button !== 0) return
  event.preventDefault()
  event.stopPropagation()
  selectedId.value = node.id
  expandedSource.value = ''
  const point = worldPoint(event)
  dragging = {
    node,
    dx: node.x - point.x,
    dy: node.y - point.y,
  }
  node.pinned = true
  svgRef.value?.setPointerCapture?.(event.pointerId)
  alpha = Math.max(alpha, 0.35)
  runSimulation()
}

function startCanvasPan(event) {
  if (event.button !== 0) return
  panning = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    panX: pan.value.x,
    panY: pan.value.y,
    moved: false,
  }
  svgRef.value?.setPointerCapture?.(event.pointerId)
}

function onPointerMove(event) {
  if (dragging) {
    const point = worldPoint(event)
    dragging.node.x = point.x + dragging.dx
    dragging.node.y = point.y + dragging.dy
    alpha = Math.max(alpha, 0.24)
    layoutVersion.value += 1
    return
  }
  if (panning) {
    const dx = event.clientX - panning.startX
    const dy = event.clientY - panning.startY
    if (Math.abs(dx) + Math.abs(dy) > 3) panning.moved = true
    pan.value = { x: panning.panX + dx, y: panning.panY + dy }
  }
}

function onPointerUp(event) {
  if (dragging || panning) {
    svgRef.value?.releasePointerCapture?.(event.pointerId)
  }
  if (panning && !panning.moved) {
    selectedId.value = null
    expandedSource.value = ''
  }
  dragging = null
  panning = null
}

function toggleType(type) {
  const index = hiddenTypes.value.indexOf(type)
  if (index >= 0) {
    hiddenTypes.value = hiddenTypes.value.filter((item) => item !== type)
  } else {
    hiddenTypes.value = [...hiddenTypes.value, type]
    if (selectedNode.value?.type === type) selectedId.value = null
  }
  layoutVersion.value += 1
}

function selectNodeById(nodeId) {
  selectedId.value = nodeId
  expandedSource.value = ''
  const node = simNodes.find((item) => item.id === nodeId)
  if (!node || !stageVisible) return
  const width = size.value.width || 900
  const height = size.value.height || 560
  const screenX = node.x * zoom.value + pan.value.x
  const screenY = node.y * zoom.value + pan.value.y
  const margin = 70
  if (
    screenX < margin ||
    screenX > width - margin ||
    screenY < margin ||
    screenY > height - margin
  ) {
    pan.value = {
      x: width / 2 - node.x * zoom.value,
      y: height / 2 - node.y * zoom.value,
    }
  }
}

function selectFirstMatch() {
  if (!searchMatches.value) return
  const first = graphNodes.value.find((node) => searchMatches.value.has(node.id))
  if (first) selectNodeById(first.id)
}

function resetLayout() {
  for (const node of simNodes) node.pinned = false
  buildSimulation()
}

function askAboutSelected() {
  const node = selectedNode.value
  if (!node) return
  emit('ask-concept', {
    name: node.name,
    type: node.type,
    summary: node.summary || '',
  })
}

function toggleSource(key) {
  expandedSource.value = expandedSource.value === key ? '' : key
}

function truncateName(name) {
  const text = String(name || '')
  return text.length > 16 ? `${text.slice(0, 15)}…` : text
}

function labelPriority(node) {
  if (node.id === selectedId.value) return 1000
  if (node.id === hoverId.value) return 900
  return (node.degree || 0) * 10 + node.radius
}

function estimateLabelWidth(text) {
  let width = 0
  for (const char of String(text || '')) {
    if (/[㐀-鿿]/.test(char)) width += 10.4
    else if (char === '…') width += 7
    else if (char === ' ') width += 3
    else width += 5.7
  }
  return width
}

function sourceKey(source, index) {
  return `${selectedId.value}:${source.document_id}:${index}`
}

function typeMeta(type) {
  return TYPE_META[type] || TYPE_META['概念']
}

function relationArrow(relation) {
  return relation.direction === 'in' ? '←' : '→'
}
</script>

<template>
  <section class="graph-view">
    <div v-if="loading" class="graph-loading">
      <div class="skeleton skeleton-title"></div>
      <div class="skeleton skeleton-toolbar"></div>
      <div class="graph-loading-body">
        <div class="skeleton skeleton-stage"></div>
        <div class="skeleton skeleton-aside"></div>
      </div>
    </div>

    <div v-else-if="!documents.length" class="graph-empty">
      <div class="empty-map" aria-hidden="true">
        <svg viewBox="0 0 280 200">
          <path d="M40 158 L98 92 L152 120 L220 54" />
          <path d="M98 92 L126 42 L220 54" />
          <path d="M152 120 L196 160 L244 132" />
          <path d="M126 42 L152 120" />
          <circle cx="40" cy="158" r="5" />
          <circle cx="98" cy="92" r="8" />
          <circle cx="126" cy="42" r="5" />
          <circle cx="152" cy="120" r="11" />
          <circle cx="220" cy="54" r="6" />
          <circle cx="196" cy="160" r="5" />
          <circle cx="244" cy="132" r="4" />
        </svg>
      </div>
      <span class="eyebrow">YOUR STUDY DESK · KNOWLEDGE MAP</span>
      <h2>先放进一份资料，<br /><em>知识点才有迹可循。</em></h2>
      <p>
        上传课程讲义、论文或幻灯片，知页会从文字里抽取概念，把它们的包含、应用与对比关系画成一张可以漫游的地图。
      </p>
      <button class="primary-button" type="button" @click="emit('pick-files')">
        <UploadCloud :size="16" />
        添加资料
      </button>
    </div>

    <div v-else-if="!graph" class="graph-empty">
      <div class="empty-map" aria-hidden="true">
        <svg viewBox="0 0 280 200">
          <path d="M58 150 L106 102 L168 116 L216 66" />
          <path d="M106 102 L136 54 L216 66" />
          <path d="M168 116 L198 154" />
          <circle cx="58" cy="150" r="5" />
          <circle cx="106" cy="102" r="9" />
          <circle cx="136" cy="54" r="5" />
          <circle cx="168" cy="116" r="12" />
          <circle cx="216" cy="66" r="6" />
          <circle cx="198" cy="154" r="4" />
        </svg>
      </div>
      <span class="eyebrow">KNOWLEDGE MAP · NOT YET BUILT</span>
      <h2>把零散的知识点，<br /><em>连成一张可读的地图。</em></h2>
      <p>
        知页会从 {{ documents.length }} 份资料与学习计划中抽取概念，标出它们之间的包含、应用、对比等关系，并保留每一处原文出处。
      </p>
      <button class="primary-button" type="button" :disabled="generating" @click="generateGraph">
        <LoaderCircle v-if="generating" class="spin" :size="16" />
        <Sparkles v-else :size="16" />
        {{ generating ? '正在梳理…' : '生成知识图谱' }}
      </button>
      <small v-if="generating">正在阅读资料、整理概念与关系，通常需要半分钟左右。</small>
      <small v-else-if="settings.configured" class="ai-note">
        <Sparkles :size="11" />
        已连接模型，生成时会自动做一次 AI 增强。
      </small>
    </div>

    <template v-else>
      <div class="graph-toolbar">
        <label class="graph-search">
          <Search :size="14" />
          <input
            v-model="searchQuery"
            type="search"
            placeholder="搜索知识点…"
            aria-label="搜索知识点"
            @keydown.enter.prevent="selectFirstMatch"
          />
          <button
            v-if="searchQuery"
            class="search-clear"
            type="button"
            aria-label="清空搜索"
            @click="searchQuery = ''"
          >
            <X :size="13" />
          </button>
        </label>

        <div class="type-filters" aria-label="按类型筛选">
          <button
            v-for="type in visibleTypes"
            :key="type"
            class="type-filter"
            :class="{ off: hiddenTypes.includes(type) }"
            type="button"
            :title="hiddenTypes.includes(type) ? `显示${type}` : `隐藏${type}`"
            @click="toggleType(type)"
          >
            <i :style="{ background: TYPE_META[type].fill }"></i>
            {{ type }}
            <span>{{ typeCounts[type] || 0 }}</span>
          </button>
        </div>

        <button
          class="focus-toggle"
          :class="{ active: focusMode }"
          type="button"
          :title="focusMode ? '关闭邻接聚焦' : '开启邻接聚焦'"
          @click="focusMode = !focusMode"
        >
          <Focus :size="14" />
          聚焦邻接
        </button>

        <button
          class="rebuild-button"
          type="button"
          :disabled="generating"
          title="重新抽取资料中的知识点"
          @click="generateGraph"
        >
          <LoaderCircle v-if="generating" class="spin" :size="14" />
          <RefreshCw v-else :size="14" />
          <span>{{ generating ? '构建中' : '重建' }}</span>
        </button>
      </div>

      <div v-if="isStale" class="stale-banner">
        <Info :size="14" />
        <span>资料库有变动，这张图基于旧资料生成，新资料还没有进入图谱。</span>
        <button type="button" :disabled="generating" @click="generateGraph">重新构建</button>
      </div>

      <div class="graph-body">
        <div ref="stageRef" class="graph-stage">
          <div class="stage-tint" aria-hidden="true"></div>
          <svg
            ref="svgRef"
            class="graph-svg"
            :viewBox="`0 0 ${size.width} ${size.height}`"
            role="img"
            :aria-label="`知识图谱：${stats.nodes} 个知识点，${stats.edges} 条关系`"
            @pointerdown="startCanvasPan"
            @pointermove="onPointerMove"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
            @lostpointercapture="onPointerUp"
            @wheel.prevent="onWheel"
          >
            <defs>
              <marker
                id="graph-arrow"
                markerWidth="6"
                markerHeight="6"
                refX="5"
                refY="3"
                orient="auto"
                markerUnits="userSpaceOnUse"
              >
                <path d="M0,0 L6,3 L0,6 Z" fill="rgba(70, 78, 66, 0.55)" />
              </marker>
              <radialGradient id="graph-vignette" cx="50%" cy="46%" r="72%">
                <stop offset="0%" stop-color="rgba(255, 253, 247, 0)" />
                <stop offset="100%" stop-color="rgba(54, 62, 51, 0.055)" />
              </radialGradient>
            </defs>

            <rect width="100%" height="100%" fill="url(#graph-vignette)" pointer-events="none" />

            <g :transform="transform">
              <g class="edge-layer">
                <line
                  v-for="edge in renderEdges"
                  :key="edge.id"
                  :x1="edge.x1"
                  :y1="edge.y1"
                  :x2="edge.x2"
                  :y2="edge.y2"
                  :stroke="edge.active ? '#8c4634' : '#66705f'"
                  :stroke-opacity="edge.opacity"
                  :stroke-width="edge.active ? edge.width + 0.6 : edge.width"
                  :stroke-dasharray="edge.weak ? '4 4' : ''"
                  marker-end="url(#graph-arrow)"
                  class="graph-edge"
                />
              </g>

              <g class="edge-label-layer">
                <g
                  v-for="label in edgeLabels"
                  :key="label.id"
                  :transform="`translate(${label.x} ${label.y})`"
                  class="edge-label"
                >
                  <rect x="-21" y="-9" width="42" height="15" rx="7.5" />
                  <text text-anchor="middle" y="2">{{ label.text }}</text>
                </g>
              </g>

              <g class="node-layer">
                <g
                  v-for="node in renderNodes"
                  :key="node.id"
                  class="graph-node"
                  :class="{
                    selected: selectedId === node.id,
                    hovered: hoverId === node.id,
                    pinned: node.pinned,
                  }"
                  :transform="`translate(${node.x} ${node.y})`"
                  :opacity="node.opacity"
                  @pointerdown="startNodeDrag($event, node)"
                  @pointerenter="hoverId = node.id"
                  @pointerleave="hoverId = ''"
                >
                  <circle
                    v-if="selectedId === node.id || hoverId === node.id"
                    class="node-halo"
                    :r="node.radius + 7"
                    :fill="typeMeta(node.type).fill"
                    opacity="0.13"
                  />
                  <circle
                    class="node-body"
                    :r="node.radius"
                    :fill="typeMeta(node.type).wash"
                    :stroke="typeMeta(node.type).fill"
                    :stroke-width="selectedId === node.id ? 2.6 : 1.35"
                  />
                  <circle
                    class="node-core"
                    :r="Math.max(2.2, node.radius * 0.2)"
                    :fill="typeMeta(node.type).fill"
                    opacity="0.82"
                  />
                  <text
                    v-if="node.showLabel"
                    class="node-label"
                    text-anchor="middle"
                    :y="node.labelY"
                    :font-size="node.degree >= 7 ? 11.5 : 10.5"
                    :font-weight="node.degree >= 7 || selectedId === node.id ? 600 : 500"
                    :opacity="node.textOpacity"
                    :fill="selectedId === node.id ? typeMeta(node.type).text : '#3f473d'"
                  >
                    {{ node.label }}
                  </text>
                  <title>{{ node.name }} · {{ node.type }} · {{ node.degree }} 条连接</title>
                </g>
              </g>
            </g>
          </svg>

          <div class="stage-hint">
            <span class="hint-desktop">拖拽节点</span>
            <i class="hint-desktop"></i>
            <span class="hint-desktop">滚轮缩放</span>
            <i class="hint-desktop"></i>
            <span class="hint-desktop">拖动空白处平移</span>
            <span class="hint-mobile">拖动平移 · 右下角缩放</span>
          </div>

          <div class="stage-controls">
            <button type="button" aria-label="放大" title="放大" @click="zoomBy(1.18)">
              <Plus :size="15" />
            </button>
            <span class="zoom-value">{{ Math.round(zoom * 100) }}%</span>
            <button type="button" aria-label="缩小" title="缩小" @click="zoomBy(0.85)">
              <Minus :size="15" />
            </button>
            <i class="control-divider"></i>
            <button type="button" aria-label="适应画布" title="适应画布" @click="fitView">
              <Maximize2 :size="14" />
            </button>
            <button type="button" aria-label="重新布局" title="重新布局" @click="resetLayout">
              <RotateCcw :size="14" />
            </button>
          </div>

          <div v-if="generating" class="generating-veil">
            <div class="generating-card">
              <LoaderCircle class="spin" :size="20" />
              <strong>正在梳理知识点与关系…</strong>
              <span>先读资料，再沿着语义线索连线。</span>
            </div>
          </div>
        </div>

        <aside class="graph-aside">
          <div class="aside-scroll">
            <template v-if="selectedNode">
              <div class="detail-head">
                <span
                  class="type-chip"
                  :style="{
                    color: selectedMeta.text,
                    background: selectedMeta.wash,
                    borderColor: selectedMeta.fill + '33',
                  }"
                >
                  {{ selectedNode.type }}
                </span>
                <button
                  class="detail-close"
                  type="button"
                  aria-label="关闭详情"
                  @click="selectedId = null"
                >
                  <X :size="15" />
                </button>
              </div>

              <h2 class="detail-name">{{ selectedNode.name }}</h2>
              <p v-if="selectedNode.summary" class="detail-summary">{{ selectedNode.summary }}</p>
              <p v-else class="detail-summary muted">这张网里还没有为它写下摘要。</p>

              <div class="detail-stats">
                <span><Network :size="13" />{{ selectedNode.degree || 0 }} 条连接</span>
                <span><BookOpen :size="13" />{{ selectedNode.sources?.length || 0 }} 处原文</span>
              </div>

              <button class="ask-button" type="button" @click="askAboutSelected">
                <MessageSquareText :size="15" />
                去问答追问
                <ArrowUpRight :size="14" />
              </button>

              <section class="detail-section">
                <div class="section-head">
                  <span>关联知识点</span>
                  <em>{{ relations.length }}</em>
                </div>
                <div v-if="relations.length" class="relation-list">
                  <button
                    v-for="relation in relations"
                    :key="relation.id"
                    type="button"
                    @click="selectNodeById(relation.other.id)"
                  >
                    <span class="relation-arrow">{{ relationArrow(relation) }}</span>
                    <span class="relation-tag">{{ relation.relation }}</span>
                    <span class="relation-name">{{ relation.other.name }}</span>
                    <ChevronRight :size="13" />
                  </button>
                </div>
                <p v-else class="muted-note">这个知识点暂时没有连线。</p>
              </section>

              <section class="detail-section">
                <div class="section-head">
                  <span>原文出处</span>
                  <em>{{ selectedNode.sources?.length || 0 }}</em>
                </div>
                <article
                  v-for="(source, index) in selectedNode.sources || []"
                  :key="sourceKey(source, index)"
                  class="source-card"
                >
                  <div class="source-meta">
                    <FileText :size="13" />
                    <strong>{{ source.document_title }}</strong>
                  </div>
                  <span class="source-location">{{ source.location }}</span>
                  <p>{{ source.snippet }}</p>
                  <button
                    v-if="source.content && source.content !== source.snippet"
                    class="source-toggle"
                    type="button"
                    @click="toggleSource(sourceKey(source, index))"
                  >
                    {{ expandedSource === sourceKey(source, index) ? '收起原文' : '展开原文' }}
                  </button>
                  <p
                    v-if="expandedSource === sourceKey(source, index)"
                    class="source-full"
                  >
                    {{ source.content }}
                  </p>
                </article>
                <p v-if="!selectedNode.sources?.length" class="muted-note">
                  这份资料里暂时没有定位到原文段落。
                </p>
              </section>
            </template>

            <template v-else>
              <div class="aside-overview">
                <span class="eyebrow">MAP AT A GLANCE</span>
                <h2>{{ titleParts.main }}</h2>
                <p v-if="titleParts.sub" class="overview-subtitle">{{ titleParts.sub }}</p>
                <p class="overview-copy">{{ coreSummary }}</p>

                <div class="metric-grid">
                  <div>
                    <strong>{{ formatNumber(stats.nodes) }}</strong>
                    <span>知识点</span>
                  </div>
                  <div>
                    <strong>{{ formatNumber(stats.edges) }}</strong>
                    <span>关系</span>
                  </div>
                  <div>
                    <strong>{{ formatNumber(stats.documents) }}</strong>
                    <span>份资料</span>
                  </div>
                  <div>
                    <strong>{{ formatNumber(stats.chars) }}</strong>
                    <span>字原文</span>
                  </div>
                </div>

                <div class="distribution">
                  <div v-for="type in visibleTypes" :key="type" class="distribution-row">
                    <span>{{ type }}</span>
                    <i><b :style="{ width: `${Math.round(((typeCounts[type] || 0) / Math.max(1, stats.nodes)) * 100)}%`, background: TYPE_META[type].fill }"></b></i>
                    <em>{{ typeCounts[type] || 0 }}</em>
                  </div>
                </div>

                <div class="aside-subhead">
                  <h3>核心概念</h3>
                  <span>按连接数</span>
                </div>
                <div class="core-list">
                  <button
                    v-for="(node, index) in topNodes"
                    :key="node.id"
                    type="button"
                    @click="selectNodeById(node.id)"
                  >
                    <span class="core-rank">{{ String(index + 1).padStart(2, '0') }}</span>
                    <i class="core-dot" :style="{ background: TYPE_META[node.type]?.fill || '#b8472d' }"></i>
                    <span class="core-name">{{ node.name }}</span>
                    <span class="core-degree">{{ node.degree || 0 }}</span>
                  </button>
                </div>

                <div class="reading-tip">
                  <Info :size="14" />
                  <p>
                    先读章节骨架，再沿连线走进具体知识点。虚线表示同一学习日的主题关联，或资料中较弱的共现；点击节点可以查看原文出处。
                  </p>
                </div>

                <div class="graph-foot">
                  <Layers3 :size="13" />
                  <span>{{ graph.generated_by === 'llm' ? 'AI 增强编排' : '本地编排' }}</span>
                  <i></i>
                  <span v-if="stats.chars">{{ formatNumber(stats.chars) }} 字资料</span>
                </div>
              </div>
            </template>
          </div>
        </aside>
      </div>
    </template>
  </section>
</template>

<style scoped>
.graph-view {
  position: relative;
  display: flex;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow: hidden;
  background:
    radial-gradient(circle at 82% 4%, rgba(255, 252, 243, 0.9), transparent 30%),
    linear-gradient(180deg, rgba(250, 247, 239, 0.3), transparent 36%);
}

/* loading */
.graph-loading {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 14px;
  padding: 26px clamp(20px, 3.6vw, 46px) 30px;
}

.skeleton {
  position: relative;
  overflow: hidden;
  border-radius: 12px;
  background: rgba(89, 82, 62, 0.08);
}

.skeleton::after {
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgba(255, 253, 247, 0.55), transparent);
  content: '';
  transform: translateX(-100%);
  animation: shimmer 1.6s infinite;
}

.skeleton-title {
  width: 220px;
  height: 26px;
}

.skeleton-toolbar {
  width: 100%;
  height: 44px;
}

.graph-loading-body {
  display: grid;
  flex: 1;
  min-height: 0;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 16px;
}

.skeleton-stage,
.skeleton-aside {
  height: 100%;
  min-height: 320px;
  border-radius: 16px;
}

@keyframes shimmer {
  to {
    transform: translateX(100%);
  }
}

/* empty states */
.graph-empty {
  position: relative;
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 15px;
  padding: 50px 28px 64px;
  text-align: center;
  overflow: hidden;
}

.graph-empty::before,
.graph-empty::after {
  position: absolute;
  border: 1px solid rgba(65, 71, 58, 0.07);
  border-radius: 50%;
  content: '';
  pointer-events: none;
}

.graph-empty::before {
  top: 7%;
  right: 9%;
  width: min(340px, 32vw);
  height: min(340px, 32vw);
}

.graph-empty::after {
  top: 13%;
  right: 15%;
  width: min(220px, 21vw);
  height: min(220px, 21vw);
  border-color: rgba(184, 71, 45, 0.08);
}

.empty-map {
  width: min(270px, 64vw);
  margin-bottom: 4px;
  animation: float-map 7s ease-in-out infinite;
}

.empty-map svg {
  width: 100%;
  overflow: visible;
}

.empty-map path {
  fill: none;
  stroke: rgba(70, 82, 65, 0.24);
  stroke-dasharray: 4 5;
  stroke-width: 1.2;
}

.empty-map circle {
  fill: var(--surface);
  stroke: rgba(70, 82, 65, 0.42);
  stroke-width: 1.2;
}

.empty-map circle:nth-of-type(4) {
  fill: rgba(184, 71, 45, 0.16);
  stroke: var(--accent);
}

@keyframes float-map {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-5px);
  }
}

.graph-empty .eyebrow {
  margin-bottom: 2px;
}

.graph-empty h2 {
  margin: 0;
  font-family: var(--serif);
  font-size: clamp(28px, 3.6vw, 42px);
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: -0.02em;
}

.graph-empty h2 em {
  color: var(--accent-deep);
  font-style: normal;
}

.graph-empty > p {
  max-width: 560px;
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.9;
}

.graph-empty .primary-button {
  margin-top: 8px;
}

.graph-empty small {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 11px;
}

.graph-empty small.ai-note {
  color: var(--forest);
  opacity: 0.82;
}

/* toolbar */
.graph-toolbar {
  display: flex;
  flex: none;
  align-items: center;
  gap: 12px;
  padding: 13px clamp(16px, 3vw, 34px);
  border-bottom: 1px solid rgba(63, 60, 46, 0.11);
  background: rgba(251, 248, 240, 0.74);
  backdrop-filter: blur(8px);
}

.graph-search {
  display: flex;
  width: min(240px, 26vw);
  flex: none;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: 1px solid rgba(63, 60, 46, 0.16);
  border-radius: 9px;
  background: rgba(255, 253, 247, 0.7);
  color: var(--muted);
  transition: border-color 160ms ease, background 160ms ease;
}

.graph-search:focus-within {
  border-color: rgba(184, 71, 45, 0.5);
  background: var(--surface);
}

.graph-search input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--ink);
  font: inherit;
  font-size: 12px;
}

.graph-search input::-webkit-search-cancel-button {
  display: none;
}

.search-clear {
  display: grid;
  flex: none;
  width: 18px;
  height: 18px;
  place-items: center;
  border: 0;
  border-radius: 50%;
  background: rgba(63, 60, 46, 0.08);
  color: var(--muted);
  cursor: pointer;
}

.type-filters {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  scrollbar-width: none;
}

.type-filters::-webkit-scrollbar {
  display: none;
}

.type-filter {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 6px;
  padding: 6px 9px;
  border: 1px solid rgba(63, 60, 46, 0.13);
  border-radius: 999px;
  background: transparent;
  color: var(--ink-soft);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
  transition: opacity 160ms ease, background 160ms ease, border-color 160ms ease;
}

.type-filter:hover {
  border-color: rgba(63, 60, 46, 0.28);
  background: rgba(255, 253, 247, 0.7);
}

.type-filter i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.type-filter span {
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.type-filter.off {
  opacity: 0.42;
  border-style: dashed;
}

.type-filter.off i {
  background: transparent !important;
  box-shadow: inset 0 0 0 1px var(--muted);
}

.focus-toggle,
.rebuild-button {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 6px;
  padding: 7px 10px;
  border: 1px solid rgba(63, 60, 46, 0.14);
  border-radius: 8px;
  background: transparent;
  color: var(--ink-soft);
  font: inherit;
  font-size: 11px;
  white-space: nowrap;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.focus-toggle:hover,
.rebuild-button:hover {
  border-color: rgba(63, 60, 46, 0.3);
  background: rgba(255, 253, 247, 0.75);
}

.focus-toggle.active {
  border-color: rgba(51, 76, 60, 0.32);
  background: rgba(51, 76, 60, 0.09);
  color: var(--forest);
}

.rebuild-button {
  margin-left: auto;
}

.rebuild-button:disabled {
  opacity: 0.6;
  cursor: default;
}

.stale-banner {
  display: flex;
  flex: none;
  align-items: center;
  gap: 9px;
  padding: 9px clamp(16px, 3vw, 34px);
  border-bottom: 1px solid rgba(172, 133, 72, 0.22);
  background: rgba(242, 231, 207, 0.6);
  color: #725623;
  font-size: 11.5px;
}

.stale-banner span {
  min-width: 0;
  flex: 1;
}

.stale-banner button {
  flex: none;
  padding: 4px 10px;
  border: 1px solid rgba(114, 86, 35, 0.28);
  border-radius: 6px;
  background: rgba(255, 253, 247, 0.65);
  color: #725623;
  font: inherit;
  font-size: 11px;
  cursor: pointer;
}

.stale-banner button:disabled {
  opacity: 0.55;
  cursor: default;
}

/* graph layout */
.graph-body {
  display: grid;
  flex: 1;
  min-height: 0;
  grid-template-columns: minmax(0, 1fr) 326px;
}

.graph-stage {
  position: relative;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  background-color: #f5f0e4;
  background-image:
    linear-gradient(rgba(80, 82, 66, 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(80, 82, 66, 0.045) 1px, transparent 1px),
    radial-gradient(circle at 48% 46%, rgba(255, 253, 247, 0.92), rgba(245, 240, 228, 0.4) 68%);
  background-size: 26px 26px, 26px 26px, 100% 100%;
}

.stage-tint {
  position: absolute;
  inset: 0;
  background:
    radial-gradient(circle at 12% 0%, rgba(184, 71, 45, 0.05), transparent 30%),
    radial-gradient(circle at 92% 100%, rgba(51, 76, 60, 0.05), transparent 34%);
  pointer-events: none;
}

.graph-svg {
  position: relative;
  z-index: 1;
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
  touch-action: none;
  user-select: none;
}

.graph-svg:active {
  cursor: grabbing;
}

.graph-edge {
  transition: stroke-opacity 140ms ease, stroke-width 140ms ease;
}

.edge-label {
  pointer-events: none;
}

.edge-label rect {
  fill: rgba(251, 248, 240, 0.92);
  stroke: rgba(140, 70, 52, 0.16);
}

.edge-label text {
  fill: #8c4634;
  font-size: 8.5px;
  letter-spacing: 0.03em;
}

.graph-node {
  cursor: grab;
  transition: opacity 140ms ease;
}

.graph-node:active {
  cursor: grabbing;
}

.node-body {
  transition: stroke-width 140ms ease, filter 140ms ease;
}

.graph-node.selected .node-body {
  filter: drop-shadow(0 2px 4px rgba(80, 50, 36, 0.18));
}

.graph-node.pinned .node-body {
  stroke-dasharray: 2 2;
}

.node-halo {
  pointer-events: none;
}

.node-label {
  paint-order: stroke;
  stroke: rgba(245, 240, 228, 0.92);
  stroke-linejoin: round;
  stroke-width: 3px;
  pointer-events: none;
  letter-spacing: 0.01em;
}

.stage-hint {
  position: absolute;
  bottom: 16px;
  left: 18px;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 7px;
  color: rgba(79, 82, 68, 0.55);
  font-size: 10px;
  pointer-events: none;
}

.stage-hint i {
  width: 2px;
  height: 2px;
  border-radius: 50%;
  background: currentColor;
}

.hint-mobile {
  display: none;
}

.stage-controls {
  position: absolute;
  right: 16px;
  bottom: 14px;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px;
  border: 1px solid rgba(63, 60, 46, 0.14);
  border-radius: 9px;
  background: rgba(251, 248, 240, 0.86);
  box-shadow: 0 8px 22px rgba(52, 54, 43, 0.08);
  backdrop-filter: blur(8px);
}

.stage-controls button {
  display: grid;
  width: 27px;
  height: 27px;
  place-items: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink-soft);
  cursor: pointer;
}

.stage-controls button:hover {
  background: rgba(63, 60, 46, 0.08);
}

.zoom-value {
  min-width: 37px;
  color: var(--muted);
  font-size: 9.5px;
  font-variant-numeric: tabular-nums;
  text-align: center;
}

.control-divider {
  width: 1px;
  height: 15px;
  margin: 0 3px;
  background: rgba(63, 60, 46, 0.14);
}

.generating-veil {
  position: absolute;
  inset: 0;
  z-index: 5;
  display: grid;
  place-items: center;
  background: rgba(245, 240, 228, 0.62);
  backdrop-filter: blur(3px);
}

.generating-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 22px 30px;
  border: 1px solid rgba(63, 60, 46, 0.13);
  border-radius: 14px;
  background: rgba(251, 248, 240, 0.93);
  box-shadow: var(--shadow-sm);
  color: var(--forest);
  text-align: center;
}

.generating-card strong {
  font-family: var(--serif);
  font-size: 15px;
  font-weight: 600;
}

.generating-card span {
  color: var(--muted);
  font-size: 11px;
}

/* aside */
.graph-aside {
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border-left: 1px solid rgba(63, 60, 46, 0.12);
  background:
    linear-gradient(180deg, rgba(255, 253, 247, 0.62), rgba(245, 240, 228, 0.24)),
    var(--surface);
}

.aside-scroll {
  height: 100%;
  padding: 24px 22px 30px;
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(63, 60, 46, 0.2) transparent;
}

.eyebrow {
  margin-bottom: 10px;
}

.aside-overview h2 {
  margin: 0;
  font-family: var(--serif);
  font-size: 18.5px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: -0.01em;
  text-wrap: balance;
}

.overview-subtitle {
  margin: 4px 0 0;
  color: var(--accent-deep);
  font-family: var(--serif);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.overview-copy {
  margin: 11px 0 0;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.8;
}

.metric-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1px;
  margin: 20px 0 18px;
  overflow: hidden;
  border: 1px solid rgba(63, 60, 46, 0.11);
  border-radius: 11px;
  background: rgba(63, 60, 46, 0.1);
}

.metric-grid div {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 11px 13px;
  background: rgba(251, 248, 240, 0.78);
}

.metric-grid strong {
  font-family: var(--serif);
  font-size: 20px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1;
}

.metric-grid span {
  color: var(--muted);
  font-size: 9.5px;
  letter-spacing: 0.06em;
}

.distribution {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 13px 0 17px;
  border-bottom: 1px solid rgba(63, 60, 46, 0.1);
}

.distribution-row {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) 20px;
  align-items: center;
  gap: 8px;
  color: var(--ink-soft);
  font-size: 10px;
}

.distribution-row i {
  height: 4px;
  overflow: hidden;
  border-radius: 2px;
  background: rgba(63, 60, 46, 0.07);
}

.distribution-row b {
  display: block;
  height: 100%;
  border-radius: 2px;
  opacity: 0.75;
  transition: width 400ms ease;
}

.distribution-row em {
  color: var(--muted);
  font-size: 9.5px;
  font-style: normal;
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.aside-subhead {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: 19px 0 9px;
}

.aside-subhead h3 {
  margin: 0;
  font-family: var(--serif);
  font-size: 13px;
  font-weight: 600;
}

.aside-subhead span {
  color: var(--muted);
  font-size: 9.5px;
}

.core-list {
  display: flex;
  flex-direction: column;
}

.core-list button {
  display: grid;
  grid-template-columns: 19px 7px minmax(0, 1fr) auto;
  align-items: center;
  gap: 7px;
  padding: 7px 4px;
  border: 0;
  border-bottom: 1px solid rgba(63, 60, 46, 0.07);
  background: transparent;
  color: var(--ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 150ms ease;
}

.core-list button:hover {
  background: rgba(63, 60, 46, 0.04);
}

.core-rank {
  color: rgba(63, 60, 46, 0.35);
  font-size: 8.5px;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.04em;
}

.core-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.core-name {
  overflow: hidden;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.core-degree {
  color: var(--muted);
  font-size: 9.5px;
  font-variant-numeric: tabular-nums;
}

.reading-tip {
  display: flex;
  gap: 8px;
  margin-top: 18px;
  padding: 11px 12px;
  border: 1px solid rgba(63, 60, 46, 0.09);
  border-radius: 9px;
  background: rgba(255, 253, 247, 0.48);
  color: var(--muted);
}

.reading-tip svg {
  flex: none;
  margin-top: 1px;
}

.reading-tip p {
  margin: 0;
  font-size: 10px;
  line-height: 1.75;
}

.graph-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 20px;
  color: rgba(63, 60, 46, 0.4);
  font-size: 9px;
  letter-spacing: 0.04em;
}

.graph-foot i {
  width: 2px;
  height: 2px;
  border-radius: 50%;
  background: currentColor;
}

/* node detail */
.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.type-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 10px;
  letter-spacing: 0.08em;
}

.detail-close {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.detail-close:hover {
  background: rgba(63, 60, 46, 0.08);
  color: var(--ink);
}

.detail-name {
  margin: 13px 0 0;
  font-family: var(--serif);
  font-size: 23px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.015em;
  overflow-wrap: anywhere;
}

.detail-summary {
  margin: 9px 0 0;
  color: var(--ink-soft);
  font-size: 11.5px;
  line-height: 1.85;
}

.muted {
  color: var(--muted);
}

.detail-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 13px;
  margin-top: 13px;
  padding-bottom: 15px;
  border-bottom: 1px solid rgba(63, 60, 46, 0.1);
  color: var(--muted);
  font-size: 10px;
}

.detail-stats span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.detail-section {
  margin-top: 18px;
}

.section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 8px;
}

.section-head span {
  font-family: var(--serif);
  font-size: 12.5px;
  font-weight: 600;
}

.section-head em {
  color: var(--muted);
  font-size: 9.5px;
  font-style: normal;
  font-variant-numeric: tabular-nums;
}

.relation-list {
  display: flex;
  flex-direction: column;
}

.relation-list button {
  display: grid;
  grid-template-columns: 12px auto minmax(0, 1fr) 14px;
  align-items: center;
  gap: 6px;
  padding: 7px 3px;
  border: 0;
  border-bottom: 1px solid rgba(63, 60, 46, 0.07);
  background: transparent;
  color: var(--ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.relation-list button:hover {
  background: rgba(63, 60, 46, 0.04);
}

.relation-list button:hover .relation-name {
  color: var(--accent-deep);
}

.relation-arrow {
  color: rgba(63, 60, 46, 0.35);
  font-size: 10px;
}

.relation-tag {
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(51, 76, 60, 0.08);
  color: var(--forest);
  font-size: 8.5px;
  white-space: nowrap;
}

.relation-name {
  overflow: hidden;
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: color 140ms ease;
}

.relation-list svg {
  color: rgba(63, 60, 46, 0.32);
}

.source-card {
  padding: 10px 11px;
  border: 1px solid rgba(63, 60, 46, 0.1);
  border-radius: 9px;
  background: rgba(255, 253, 247, 0.5);
}

.source-card + .source-card {
  margin-top: 7px;
}

.source-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--ink-soft);
  font-size: 9.5px;
}

.source-meta strong {
  overflow: hidden;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-location {
  display: block;
  margin-top: 3px;
  color: rgba(63, 60, 46, 0.45);
  font-size: 8.5px;
}

.source-card p {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.75;
}

.source-toggle {
  margin-top: 5px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--accent-deep);
  font: inherit;
  font-size: 9.5px;
  cursor: pointer;
}

.source-full {
  padding-top: 6px;
  border-top: 1px dashed rgba(63, 60, 46, 0.12);
}

.muted-note {
  margin: 2px 0 0;
  color: var(--muted);
  font-size: 10px;
  line-height: 1.7;
}

.ask-button {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: center;
  gap: 7px;
  margin-top: 14px;
  padding: 10px 12px;
  border: 1px solid rgba(51, 76, 60, 0.2);
  border-radius: 9px;
  background: rgba(51, 76, 60, 0.07);
  color: var(--forest);
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.ask-button:hover {
  border-color: rgba(51, 76, 60, 0.35);
  background: rgba(51, 76, 60, 0.12);
}

.ask-button svg:last-child {
  margin-left: auto;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1080px) {
  .graph-body {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr) auto;
  }

  .graph-stage {
    min-height: 320px;
  }

  .graph-aside {
    max-height: 300px;
    border-top: 1px solid rgba(63, 60, 46, 0.12);
    border-left: 0;
  }

  .aside-scroll {
    padding: 20px clamp(18px, 3.6vw, 30px) 24px;
  }

  .aside-overview {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(230px, 0.8fr);
    column-gap: 28px;
  }

  .aside-overview .eyebrow,
  .aside-overview > h2,
  .overview-copy,
  .metric-grid {
    grid-column: 1;
  }

  .distribution {
    grid-column: 2;
    grid-row: 1 / span 3;
    border-bottom: 0;
  }

  .aside-subhead,
  .core-list,
  .reading-tip,
  .graph-foot {
    grid-column: 2;
  }

  .aside-subhead {
    margin-top: 0;
  }

  .reading-tip,
  .graph-foot {
    display: none;
  }
}

@media (max-width: 720px) {
  .graph-toolbar {
    flex-wrap: wrap;
    gap: 8px;
    padding: 10px 14px;
  }

  .graph-search {
    width: 100%;
    order: -1;
  }

  .type-filters {
    flex: 1;
  }

  .focus-toggle span,
  .rebuild-button span {
    display: none;
  }

  .focus-toggle,
  .rebuild-button {
    padding: 7px;
  }

  .rebuild-button {
    margin-left: 0;
  }

  .stale-banner {
    align-items: flex-start;
    font-size: 10.5px;
  }

  .graph-body {
    grid-template-rows: minmax(0, 1fr) auto;
  }

  .graph-aside {
    max-height: 280px;
  }

  .aside-overview {
    display: block;
  }

  .aside-overview .distribution,
  .aside-overview .aside-subhead,
  .aside-overview .core-list {
    display: none;
  }

  .stage-hint {
    bottom: 13px;
    left: 12px;
    font-size: 9px;
  }

  .stage-hint .hint-desktop {
    display: none;
  }

  .hint-mobile {
    display: inline;
  }

  .stage-controls {
    right: 10px;
    bottom: 10px;
  }

  .graph-empty {
    padding: 36px 20px 48px;
  }

  .graph-empty h2 {
    font-size: 28px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .empty-map,
  .skeleton::after,
  .spin {
    animation: none;
  }
}
</style>
