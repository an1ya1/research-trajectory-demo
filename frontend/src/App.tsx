import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  ArrowRight,
  BookOpen,
  Box,
  CheckCircle2,
  ChevronRight,
  FileText,
  GitBranch,
  Network,
  PanelLeftOpen,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Workflow,
} from 'lucide-react'
import { api, modelMode } from './api'
import { facetLabels, triggerLabels, type Workspace, type Transition } from './types'
import LeftPanel from './components/LeftPanel'
import TrajectoryCanvas from './components/TrajectoryCanvas'
import RightInspector from './components/RightInspector'
import BriefModal from './components/BriefModal'
import NewNodeModal from './components/NewNodeModal'
import Dialog from './components/Dialog'

function EdgeDetails({ edge, select }: { edge: Transition; select: (id: string) => void }) {
  return (
    <aside className="panel inspector edge-detail">
      <header className="panel-head">
        <GitBranch size={17} />
        <h2>演化详情</h2>
      </header>
      <div className="panel-content stack">
        <div className="row">
          <span className="badge">{edge.id}</span>
          <span className="mono muted">#{edge.temporal_index}</span>
        </div>
        <h3>{triggerLabels[edge.trigger_type]}</h3>
        <div className="edge-path">
          {edge.source_ids.map((id) => (
            <button className="badge" key={id} onClick={() => select(id)}>
              {id}
            </button>
          ))}
          <ArrowRight size={14} />
          <button className="badge" onClick={() => select(edge.target_id)}>
            {edge.target_id}
          </button>
        </div>
        <div>
          <h4>目标切面</h4>
          <p>{edge.changed_facet === 'none' ? '无切面变更' : facetLabels[edge.changed_facet]}</p>
        </div>
        <div>
          <h4>演化推理</h4>
          <p>{edge.reasoning}</p>
        </div>
      </div>
    </aside>
  )
}
export default function App() {
  const [ws, setWs] = useState<Workspace | null>(null),
    [selectedId, setSelected] = useState<string | null>('I2'),
    [edgeId, setEdge] = useState<string | null>(null)
  const [collapsed, setCollapsed] = useState(false),
    [mobile, setMobile] = useState('graph')
  const [modal, setModal] = useState<'' | 'brief' | 'node' | 'reset'>(''),
    [resetting, setResetting] = useState(false)
  const [error, setError] = useState(''),
    [notice, setNotice] = useState(''),
    [revision, setRevision] = useState(0)
  const fetchSequence = useRef(0)
  const refresh = useCallback(async (newId?: string) => {
    const token = ++fetchSequence.current
    const result = await api.workspace()
    if (token !== fetchSequence.current) return
    setWs(result)
    setError('')
    if (newId) {
      setSelected(newId)
      setEdge(null)
      setMobile('inspect')
    }
  }, [])
  useEffect(() => {
    refresh().catch((e) => setError(e.message))
  }, [refresh])
  useEffect(() => {
    if (notice) {
      const id = setTimeout(() => setNotice(''), 3500)
      return () => clearTimeout(id)
    }
  }, [notice])
  async function reset() {
    setResetting(true)
    try {
      const fresh = await api.reset()
      ++fetchSequence.current
      setWs(fresh)
      setSelected('I2')
      setEdge(null)
      setModal('')
      setMobile('graph')
      setRevision((v) => v + 1)
      setNotice('已恢复演示数据')
      setError('')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setResetting(false)
    }
  }
  const node = ws?.nodes.find((n) => n.id === selectedId)
  const edge = ws?.edges.find((e) => e.id === edgeId)
  const select = (id: string) => {
    setSelected(id)
    setEdge(null)
    setMobile('inspect')
  }
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">
            <Workflow size={22} strokeWidth={2.25} />
          </span>
          <b>界记</b>
        </div>
        <div className="nav-divider" />
        <span className="work-label">轨迹示例 · 科研场景</span>
        <div className="topbar-right">
          <a className="legacy-wiki-link" href="?">隔离演示</a>
          <a className="legacy-wiki-link" href="?view=wiki">我的记忆</a>
          <span className="mode">
            <i />
            {modelMode === 'mock' ? '本地 Mock' : modelMode === 'live' ? '模型服务' : '连接中'}
          </span>
        </div>
      </header>
      {!ws ? (
        <div className="connection">
          <Network size={32} />
          <h2>{error ? '工作区连接失败' : '正在读取工作区…'}</h2>
          {error && (
            <>
              <p>{error}</p>
              <button
                className="btn secondary"
                onClick={() => refresh().catch((e) => setError(e.message))}
              >
                重新连接
              </button>
            </>
          )}
        </div>
      ) : (
        <>
          <section className="project-bar">
            <div className="project-mark">
              <Network size={25} />
            </div>
            <div className="project-title">
              <div className="breadcrumb">
                <Box size={12} /> 我的工作区 <ChevronRight size={12} /> 科研轨迹
              </div>
              <h1>{ws.nodes.find((n) => n.id === 'RQ1')?.title || '科研轨迹图谱'}</h1>
            </div>
            <div className="project-stats">
              <span>
                <Network size={16} />
                <b>{ws.nodes.length}</b> 节点
              </span>
              <span>
                <GitBranch size={16} />
                <b>{ws.edges.length}</b> 次演化
              </span>
              <span>
                <BookOpen size={16} />
                <b>{ws.papers.length}</b> 篇文献
              </span>
            </div>
          </section>
          <nav className="mobile-tabs">
            {(
              [
                ['context', '研究者条件'],
                ['graph', '轨迹画布'],
                ['inspect', '节点详情'],
              ] as const
            ).map(([k, v]) => (
              <button className={mobile === k ? 'active' : ''} key={k} onClick={() => setMobile(k)}>
                {v}
              </button>
            ))}
          </nav>
          <main className={'workspace' + (collapsed ? ' collapsed' : '')} data-view={mobile}>
            <LeftPanel
              key={revision}
              workspace={ws}
              onSaved={refresh}
              onCollapse={() => setCollapsed(true)}
              report={setNotice}
            />
            <section className="graph-column">
              <header className="graph-head">
                <div className="graph-title">
                  {collapsed && (
                    <button
                      className="icon-btn"
                      aria-label="展开左栏"
                      onClick={() => setCollapsed(false)}
                    >
                      <PanelLeftOpen size={18} />
                    </button>
                  )}
                  <Activity size={18} />
                  <h2>轨迹画布</h2>
                </div>
                <div className="graph-actions">
                  <button className="btn primary" onClick={() => setModal('node')}>
                    <Plus size={15} />
                    新建节点
                  </button>
                  <button className="btn secondary" onClick={() => setModal('brief')}>
                    <FileText size={15} />
                    生成研究简报
                  </button>
                  <button
                    className="icon-btn reset"
                    title="重置演示数据"
                    aria-label="重置演示数据"
                    onClick={() => setModal('reset')}
                  >
                    <RotateCcw size={15} />
                  </button>
                </div>
              </header>
              <TrajectoryCanvas
                key={revision}
                workspace={ws}
                selectedId={edge ? null : selectedId}
                selectedEdgeId={edgeId}
                onSelect={select}
                onEdge={(id) => {
                  setEdge(id)
                  setMobile('inspect')
                }}
                onMove={async (id, position) => {
                  try {
                    await api.updateNode(id, { position })
                    await refresh()
                  } catch (e) {
                    setError((e as Error).message)
                    throw e
                  }
                }}
              />
              <div className="graph-footer">
                <span>
                  <i className="ink-line teal" />
                  证据驱动
                </span>
                <span>
                  <i className="ink-line amber" />
                  条件适配
                </span>
                <span>
                  <i className="ink-line dashed" />
                  放弃分支
                </span>
              </div>
            </section>
            {edge ? (
              <EdgeDetails edge={edge} select={select} />
            ) : node ? (
              <RightInspector
                key={revision + ':' + node.id}
                node={node}
                edge={ws.edges.find((e) => e.target_id === node.id)}
                workspace={ws}
                onSaved={refresh}
                report={setNotice}
              />
            ) : (
              <aside className="panel inspector">
                <header className="panel-head">
                  <SlidersHorizontal size={17} />
                  <h2>节点检查器</h2>
                </header>
                <div className="panel-content">
                  <p className="muted">选择节点查看详情。</p>
                </div>
              </aside>
            )}
          </main>
          {modal === 'brief' && (
            <BriefModal
              workspace={ws}
              selectedId={edge?.target_id || selectedId}
              onClose={() => setModal('')}
            />
          )}
          {modal === 'node' && <NewNodeModal onCreated={refresh} onClose={() => setModal('')} />}
          {modal === 'reset' && (
            <Dialog title="重置演示数据" onClose={() => setModal('')}>
              <div className="dialog-body">这会覆盖当前节点、文献与个人约束，并恢复初始演示图谱。</div>
              <footer className="dialog-foot">
                <button className="btn secondary" onClick={() => setModal('')}>
                  取消
                </button>
                <button className="btn danger" disabled={resetting} onClick={reset}>
                  确认重置
                </button>
              </footer>
            </Dialog>
          )}
        </>
      )}
      {ws && error && (
        <div className="toast error" role="alert">
          {error}
          <button onClick={() => setError('')}>关闭</button>
        </div>
      )}
      {notice && (
        <div className="toast" role="status">
          <CheckCircle2 size={16} />
          {notice}
        </div>
      )}
    </div>
  )
}
