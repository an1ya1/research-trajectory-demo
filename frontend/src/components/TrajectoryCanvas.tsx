import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
} from 'react'
import ReactFlow, {
  Background,
  BackgroundVariant,
  BaseEdge,
  EdgeLabelRenderer,
  Handle,
  MarkerType,
  Panel,
  Position,
  getBezierPath,
  useNodesState,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type ReactFlowInstance,
} from 'reactflow'
import {
  Ban,
  BookOpen,
  ChartNoAxesCombined,
  CircleHelp,
  FlaskConical,
  Lightbulb,
  Maximize,
  Minus,
  Paperclip,
  Plus,
  Sparkles,
  TriangleAlert,
  UserRound,
  Zap,
} from 'lucide-react'
import {
  originLabels,
  triggerLabels,
  typeLabels,
  type ResearchNode,
  type Transition,
  type Workspace,
} from '../types'
import 'reactflow/dist/style.css'
import './canvas.css'

interface Props {
  workspace: Workspace
  selectedId: string | null
  selectedEdgeId: string | null
  onSelect: (id: string) => void
  onEdge: (id: string) => void
  onMove: (id: string, position: { x: number; y: number }) => Promise<void>
}

const nodeIcons = {
  RQ: CircleHelp,
  I: Lightbulb,
  IN: Sparkles,
  C: TriangleAlert,
  L: BookOpen,
  R: FlaskConical,
}
const nodeColors = {
  RQ: '#d35462',
  I: '#4776d7',
  IN: '#8f5ac8',
  C: '#dd7939',
  L: '#ae7a20',
  R: '#28966e',
}
const sourceIcons = { user: UserRound, literature: BookOpen, ai_suggestion: Sparkles }
const triggerColors = { evidence: '#30918f', constraint_adaptation: '#cb7830', abandonment: '#939cab' }
const triggerIcons = { evidence: Paperclip, constraint_adaptation: Zap, abandonment: Ban }
const fitOptions = { padding: 0.13, minZoom: 0.2, maxZoom: 1.08 }
const cardWidth = 238
const cardHeight = 127

type CardData = { item: ResearchNode; active: boolean }
type LinkData = { item: Transition; active: boolean; primary: boolean; inspect: Props['onEdge'] }

function IdeaCard({ data }: NodeProps<CardData>) {
  const { item, active } = data
  const Icon = nodeIcons[item.type]
  const Source = sourceIcons[item.source_origin]
  const archived = item.status !== 'active'
  const blocked = item.status === 'blocked_by_constraint'
  const preview = item.summary || item.facets?.proposed_design || item.facets?.problem_rq
  return (
    <article
      className={['trajectory-card', active && 'is-current', archived && 'is-archived']
        .filter(Boolean)
        .join(' ')}
      style={
        { '--node-color': nodeColors[item.type], width: cardWidth, height: cardHeight } as CSSProperties
      }
      title={item.abandon_reason || item.title}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <header className="trajectory-card-head">
        <span className="trajectory-type">
          <Icon size={12} />
          {typeLabels[item.type]}
        </span>
        <span className="trajectory-source">
          <Source size={11} />
          {originLabels[item.source_origin]}
        </span>
        <span className="trajectory-time">#{item.temporal_index}</span>
      </header>
      <h3>{item.title}</h3>
      <div className="trajectory-preview">{preview}</div>
      <footer>
        <span className="trajectory-id">{item.id}</span>
        {archived && (
          <span className="trajectory-status">
            <Ban size={10} />
            {blocked ? '受限于条件' : '已证伪放弃'}
          </span>
        )}
      </footer>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </article>
  )
}

function TransitionEdge(props: EdgeProps<LinkData>) {
  const { data, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, style } =
    props
  const [path, x, y] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
  })
  const item = data!.item
  const Icon = triggerIcons[item.trigger_type]
  return (
    <>
      <BaseEdge path={path} markerEnd={markerEnd} style={style} interactionWidth={20} />
      {data!.primary && (
        <EdgeLabelRenderer>
          <button
            className={`trajectory-link nodrag nopan ${item.trigger_type} ${
              data!.active ? 'is-current' : ''
            }`}
            style={{ transform: `translate(-50%, -50%) translate(${x}px, ${y}px)` }}
            title={item.reasoning}
            onClick={(event) => {
              event.stopPropagation()
              data!.inspect(item.id)
            }}
          >
            <Icon size={11} /> {triggerLabels[item.trigger_type]} <span>#{item.temporal_index}</span>
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  )
}

const nodeTypes = { research: IdeaCard }
const edgeTypes = { transition: TransitionEdge }

export default function TrajectoryCanvas({
  workspace,
  selectedId,
  selectedEdgeId,
  onSelect,
  onEdge,
  onMove,
}: Props) {
  const container = useRef<HTMLDivElement>(null)
  const [flow, setFlow] = useState<ReactFlowInstance | null>(null)
  const [zoom, setZoom] = useState(1)
  const [nodes, setNodes, onNodesChange] = useNodesState<CardData>([])
  const previousIds = useRef(new Set(workspace.nodes.map((n) => n.id)))

  useEffect(() => {
    setNodes(
      workspace.nodes.map(
        (item): Node<CardData> => ({
          id: item.id,
          type: 'research',
          position: item.position,
          data: { item, active: selectedId === item.id },
          ariaLabel: `${item.id}，${item.title}，${originLabels[item.source_origin]}`,
        })
      )
    )
  }, [workspace.nodes, selectedId, setNodes])

  useEffect(() => {
    if (!container.current || !flow) return
    const observer = new ResizeObserver(() => flow.fitView(fitOptions))
    observer.observe(container.current)
    return () => observer.disconnect()
  }, [flow])

  useEffect(() => {
    if (!flow) return
    const fresh = workspace.nodes.find((n) => n.id === selectedId && !previousIds.current.has(n.id))
    previousIds.current = new Set(workspace.nodes.map((n) => n.id))
    if (fresh) {
      const { x, y } = fresh.position
      flow.setCenter(x + cardWidth / 2, y + cardHeight / 2, {
        zoom: Math.max(0.8, flow.getZoom()),
        duration: 260,
      })
    }
  }, [flow, selectedId, workspace.nodes])

  const edges = useMemo<Edge<LinkData>[]>(
    () =>
      workspace.edges.flatMap((item) =>
        item.source_ids.map((source, index) => {
          const color = triggerColors[item.trigger_type]
          const active = selectedEdgeId === item.id
          return {
            id: `${item.id}/${source}`,
            source,
            target: item.target_id,
            type: 'transition',
            data: { item, active, primary: index === 0, inspect: onEdge },
            markerEnd: { type: MarkerType.ArrowClosed, color, width: 17, height: 17 },
            style: {
              stroke: color,
              strokeWidth: active ? 3 : 1.6,
              strokeDasharray: item.trigger_type === 'abandonment' ? '5 5' : undefined,
            },
            ariaLabel: `${source} → ${item.target_id}，${triggerLabels[item.trigger_type]}`,
          }
        })
      ),
    [workspace.edges, selectedEdgeId, onEdge]
  )

  const persistPosition = useCallback(
    async (moved: Node<CardData>) => {
      try {
        await onMove(moved.id, moved.position)
      } catch {
        const saved = workspace.nodes.find((n) => n.id === moved.id)
        if (saved)
          setNodes((current) =>
            current.map((n) => (n.id === moved.id ? { ...n, position: saved.position } : n))
          )
      }
    },
    [onMove, setNodes, workspace.nodes]
  )

  function handleGraphKey(event: KeyboardEvent<HTMLDivElement>) {
    const element = event.target as Element
    const id = element.getAttribute('data-id')
    if (!id || !element.classList.contains('react-flow__node')) return
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      event.stopPropagation()
      onSelect(id)
      return
    }
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[
      event.key
    ]
    const current = nodes.find((n) => n.id === id)
    if (!delta || !current) return
    event.preventDefault()
    event.stopPropagation()
    const step = event.shiftKey ? 25 : 5
    const moved = {
      ...current,
      position: { x: current.position.x + delta[0] * step, y: current.position.y + delta[1] * step },
    }
    setNodes((all) => all.map((n) => (n.id === id ? moved : n)))
    void persistPosition(moved)
  }

  return (
    <div className="trajectory-stage" ref={container} onKeyDownCapture={handleGraphKey}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onInit={setFlow}
        onNodesChange={onNodesChange}
        onNodeClick={(_, n) => onSelect(n.id)}
        onEdgeClick={(_, e) => {
          if (e.data) onEdge(e.data.item.id)
        }}
        onNodeDragStop={(_, n) => void persistPosition(n)}
        onMove={(_, viewport) => setZoom(viewport.zoom)}
        fitView
        fitViewOptions={fitOptions}
        minZoom={0.12}
        maxZoom={2}
        nodesConnectable={false}
        edgesUpdatable={false}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
        selectNodesOnDrag={false}
        zoomOnDoubleClick={false}
      >
        <Background variant={BackgroundVariant.Dots} gap={19} size={1.1} color="#ced8e1" />
        <Panel position="bottom-left" className="trajectory-controls">
          <button
            type="button"
            title="缩小"
            aria-label="缩小"
            onClick={() => flow?.zoomOut({ duration: 150 })}
          >
            <Minus size={15} />
          </button>
          <span>{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            title="放大"
            aria-label="放大"
            onClick={() => flow?.zoomIn({ duration: 150 })}
          >
            <Plus size={15} />
          </button>
          <button
            type="button"
            className="trajectory-fit"
            title="适应画布"
            aria-label="适应画布"
            onClick={() => flow?.fitView({ ...fitOptions, duration: 220 })}
          >
            <Maximize size={15} />
          </button>
        </Panel>
        {workspace.nodes.length === 0 && (
          <Panel position="top-center">
            <ChartNoAxesCombined size={20} /> 新建节点开始研究轨迹
          </Panel>
        )}
      </ReactFlow>
    </div>
  )
}
