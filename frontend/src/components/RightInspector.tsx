import { useEffect, useRef, useState } from 'react'
import './inspector.css'
import {
  Archive,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  CircleDot,
  FileText,
  GitBranch,
  Lightbulb,
  Loader2,
  Pencil,
  ScanLine,
  SlidersHorizontal,
  Sparkles,
  UserRound,
  X,
  Zap,
} from 'lucide-react'
import { api } from '../api'
import { facetLabels, typeLabels } from '../types'
import type {
  FacetKey,
  ResearchNode,
  Suggestion,
  SuggestionResult,
  Transition,
  Workspace,
} from '../types'

interface Props {
  node: ResearchNode
  edge?: Transition
  workspace: Workspace
  onSaved: (id?: string) => Promise<void>
  report: (message: string) => void
}

const facetKeys: FacetKey[] = [
  'problem_rq',
  'proposed_design',
  'evaluation_method',
  'contribution_impact',
]
const facetEnglish = [
  'Problem & RQ',
  'Proposed Design & Solution',
  'Evaluation Method',
  'Contribution & Impact',
]
const facetIcons = [CircleDot, GitBranch, ScanLine, Lightbulb]
const origins = { user: '用户原创', literature: '文献', ai_suggestion: 'AI 建议' }
const feasibility: Record<string, string> = {
  feasible: '可行',
  needs_adaptation: '需适配',
  blocked_by_constraint: '受条件限制',
  blocked: '受条件限制',
}
const statusLabel = {
  active: '活跃',
  blocked_by_constraint: '受限于条件',
  abandoned_epistemic: '已证伪放弃',
}

function FeasibilityBadge({ item }: { item: Suggestion }) {
  const { checker } = item
  const fallback = item.feasibility_source === 'llm_fallback'
  const status = fallback ? item.feasibility_status : checker.verdict
  const details = checker.violated_rules.map(({ rule, detail }) => rule + ' · ' + detail)
  if (fallback) details.push('缺少资源估算，使用模型回退标签')
  return (
    <span className={'badge feasibility ' + status} title={details.join('\n') || '满足已检查的约束'}>
      {feasibility[status]}{checker.low_confidence && ' · 低置信度'}
    </span>
  )
}

export default function RightInspector({ node, edge, workspace, onSaved, report }: Props) {
  const [title, setTitle] = useState(node.title)
  const [editTitle, setEditTitle] = useState(false)
  const [facets, setFacets] = useState({ ...node.facets })
  const [summary, setSummary] = useState(node.summary)
  const [expanded, setExpanded] = useState<FacetKey[]>([
    edge?.changed_facet && edge.changed_facet !== 'none' ? edge.changed_facet : 'proposed_design',
  ])
  const [response, setResponse] = useState<{ context: string; advice: SuggestionResult } | null>(null)
  const [instruction, setInstruction] = useState('')
  const [blockParent, setBlockParent] = useState(false)
  const [showArchive, setShowArchive] = useState(false)
  const [status, setStatus] = useState<'blocked_by_constraint' | 'abandoned_epistemic'>(
    'blocked_by_constraint'
  )
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const alive = useRef(true)
  const inFlight = useRef<{ action: string; context: string } | null>(null)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const isIdea = node.type === 'I'
  // Position-only changes preserve both the editor draft and applicable advice.
  const context = JSON.stringify([
    node.id,
    node.title,
    node.facets,
    workspace.researcher_constraints,
    workspace.papers,
    workspace.nodes
      .filter((n) => n.status !== 'active')
      .map((n) => [n.id, n.title, n.summary, n.facets, n.status, n.abandon_reason]),
  ])
  const advice = response?.context === context ? response.advice : null
  useEffect(() => {
    const request = inFlight.current
    if (request?.action === 'advice' && request.context !== context) {
      inFlight.current = null
      setBusy('')
    }
  }, [context])
  const touched =
    title !== node.title ||
    summary !== node.summary ||
    facetKeys.some((k) => facets[k] !== node.facets?.[k])
  const Origin =
    node.source_origin === 'user' ? UserRound : node.source_origin === 'literature' ? BookOpen : Sparkles
  const changed = edge?.changed_facet
  const paper = workspace.papers.find((p) => p.id === node.id)
  const paperLabels = { problem_rq: '研究问题', method: '方法', evaluation: '评估', limitation: '局限' }

  async function run(action: string, task: (isCurrent: () => boolean) => Promise<void>) {
    if (inFlight.current) return
    const request = { action, context }
    inFlight.current = request
    setBusy(action)
    setError('')
    try {
      await task(() => alive.current && inFlight.current === request)
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : '操作失败，请重试。'
      if (inFlight.current === request) {
        if (alive.current) setError(message)
        else report(message)
      }
    } finally {
      if (inFlight.current === request) {
        inFlight.current = null
        if (alive.current) setBusy('')
      }
    }
  }

  function save() {
    void run('save', async () => {
      await api.updateNode(
        node.id,
        isIdea ? { title: title.trim(), facets } : { title: title.trim(), summary }
      )
      setTitle(title.trim())
      setResponse(null)
      setEditTitle(false)
      await onSaved()
      report('节点编辑已保存')
    })
  }

  function getAdvice() {
    void run('advice', async (isCurrent) => {
      const result = await api.suggestions(node.id)
      if (isCurrent()) setResponse({ context, advice: result })
    })
  }

  function evolve(suggestion: Suggestion, index: number) {
    void run('evolve-' + index, async () => {
      const result = await api.evolve(node.id, {
        target_facet: suggestion.target_facet,
        suggestion_text: suggestion.suggestion,
        user_instruction: instruction,
        mark_parent_blocked: blockParent,
      })
      await onSaved(alive.current ? result.node.id : undefined)
      report('已新增演化节点 ' + result.node.id)
    })
  }

  function archive() {
    void run('archive', async () => {
      await api.updateNode(node.id, { status, abandon_reason: reason.trim() })
      setShowArchive(false)
      setResponse(null)
      await onSaved()
      report('已将该分支记录为负向记忆')
    })
  }

  function toggleFacet(key: FacetKey) {
    setExpanded((keys) => (keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key]))
  }

  return (
    <aside className="panel inspector" aria-label="节点检查器" aria-busy={Boolean(busy)}>
      <div className="panel-head">
        <SlidersHorizontal size={17} />
        <h2>节点检查器</h2>
      </div>
      <div className="panel-content inspector-content">
        {error && (
          <p role="alert" className="error-message">
            {error}
          </p>
        )}
        <section className="node-overview">
          <div className="row inspector-meta">
            <span className="badge inspector-type">
              {node.id} · {typeLabels[node.type]}
            </span>
            <span className="inspector-time">#{node.temporal_index}</span>
            <span className="badge inspector-origin">
              <Origin size={12} />
              {origins[node.source_origin]}
            </span>
          </div>
          <div className="row inspector-title">
            {editTitle ? (
              <input
                className="input"
                aria-label="节点标题"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                autoFocus
              />
            ) : (
              <h3>{title}</h3>
            )}
            <button
              className="icon-btn"
              aria-label={editTitle ? '结束编辑标题' : '编辑节点标题'}
              onClick={() => setEditTitle(!editTitle)}
            >
              {editTitle ? <Check size={15} /> : <Pencil size={14} />}
            </button>
          </div>
          {node.status !== 'active' && (
            <div className="archived-reason">
              <Archive size={14} />
              <div>
                <strong>{statusLabel[node.status]}</strong>
                <p>{node.abandon_reason}</p>
              </div>
            </div>
          )}
        </section>

        {isIdea ? (
          <section className="inspector-section">
            <div className="section-heading">
              <FileText size={15} />
              <h3>想法切面</h3>
            </div>
            <div className="facet-list">
              {facetKeys.map((key, index) => {
                const opened = expanded.includes(key)
                const Icon = facetIcons[index]
                return (
                  <div key={key} className={'facet-card' + (changed === key ? ' facet-changed' : '')}>
                    <button
                      className="facet-toggle"
                      onClick={() => toggleFacet(key)}
                      aria-expanded={opened}
                    >
                      <Icon size={15} />
                      <span className="facet-name">
                        {facetLabels[key]}
                        <small>{facetEnglish[index]}</small>
                      </span>
                      {changed === key && <span className="facet-change-flag">本次修改</span>}
                      {opened ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    </button>
                    {opened && (
                      <textarea
                        className="facet-input input"
                        aria-label={facetLabels[key]}
                        rows={4}
                        value={facets[key] ?? ''}
                        onChange={(e) => setFacets({ ...facets, [key]: e.target.value })}
                      />
                    )}
                  </div>
                )
              })}
            </div>
          </section>
        ) : (
          <section className="inspector-section">
            <label className="field">
              <span className="section-heading">节点内容</span>
              <textarea
                className="input"
                rows={4}
                value={summary}
                onChange={(e) => setSummary(e.target.value)}
              />
            </label>
            {paper && (
              <div className="paper-details">
                <p>
                  <strong>{paper.title}</strong>
                  <br />
                  {paper.authors_year}
                </p>
                {Object.entries(paperLabels).map(([key, label]) => (
                  <p key={key}>
                    <strong>{label}</strong>
                    <br />
                    {paper.facets[key as keyof typeof paper.facets]}
                  </p>
                ))}
              </div>
            )}
          </section>
        )}

        {touched && (
          <button className="btn primary save-node" disabled={!!busy || !title.trim()} onClick={save}>
            <Check size={15} />
            {busy === 'save' ? '保存中…' : '保存节点编辑'}
          </button>
        )}

        {isIdea && (
          <section className="inspector-section advisor">
            <div className="section-heading">
              <Sparkles size={16} />
              <h3>情境化建议</h3>
            </div>
            <button
              className="btn primary advice-button"
              disabled={!!busy || touched}
              onClick={getAdvice}
            >
              {busy === 'advice' ? (
                <Loader2 size={15} className="animate-spin" />
              ) : (
                <Sparkles size={15} />
              )}
              {busy === 'advice' ? '正在分析…' : advice ? '重新获取情境化建议' : '获取情境化建议'}
            </button>
            {touched && <small className="muted">保存节点编辑后即可获取建议。</small>}
            {advice && (
              <>
                <div className="diagnosis">
                  <strong>条件诊断</strong>
                  <p>{advice.constraint_diagnosis}</p>
                </div>
                {advice.suggestions.length > 0 && (
                  <details className="evolve-options">
                    <summary>演化选项</summary>
                    <label className="field">
                      补充指令
                      <input
                        className="input"
                        value={instruction}
                        onChange={(e) => setInstruction(e.target.value)}
                        placeholder="选填"
                      />
                    </label>
                    <label className="row">
                      <input
                        type="checkbox"
                        checked={blockParent}
                        onChange={(e) => setBlockParent(e.target.checked)}
                      />
                      同时将父节点标记为受限
                    </label>
                  </details>
                )}
                {advice.suggestions.map((item, i) => (
                  <article className="suggestion-card" key={i}>
                    <div className="row">
                      <FeasibilityBadge item={item} />
                      <small className="muted">{facetLabels[item.target_facet]}</small>
                    </div>
                    <p>{item.suggestion}</p>
                    <div className="row citation-list">
                      {item.referenced_paper_ids.map((id) => (
                        <span
                          key={id}
                          className="badge paper-ref"
                          title={workspace.papers.find((p) => p.id === id)?.title}
                        >
                          @ref[{id}]
                        </span>
                      ))}
                    </div>
                    <p className="constraint-rationale">
                      <strong>约束适配</strong> {item.constraint_rationale}
                    </p>
                    <button
                      className="btn secondary evolve-button"
                      disabled={!!busy || touched}
                      onClick={() => evolve(item, i)}
                    >
                      <Zap size={14} />
                      {busy === 'evolve-' + i ? '正在生成…' : '采纳并局部演化'}
                    </button>
                  </article>
                ))}
                {!advice.suggestions.length && <p className="muted">当前没有避开已归档路线的建议。</p>}
              </>
            )}
          </section>
        )}

        <section className="inspector-section archive-section">
          {node.status === 'active' && !showArchive && (
            <button
              className="archive-toggle"
              disabled={!!busy || touched}
              onClick={() => setShowArchive(true)}
            >
              <Archive size={14} />
              标记为受限 / 放弃
            </button>
          )}
          {showArchive && (
            <div className="stack archive-form">
              <div className="row">
                <strong>记录负向记忆</strong>
                <button className="icon-btn" aria-label="取消归档" onClick={() => setShowArchive(false)}>
                  <X size={14} />
                </button>
              </div>
              <label className="field">
                分支状态
                <select
                  className="input"
                  value={status}
                  onChange={(e) => setStatus(e.target.value as typeof status)}
                >
                  <option value="blocked_by_constraint">受个人条件限制</option>
                  <option value="abandoned_epistemic">已被科学或实验证伪</option>
                </select>
              </label>
              <label className="field">
                原因
                <textarea
                  className="input"
                  rows={2}
                  value={reason}
                  required
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <button className="btn secondary" disabled={!!busy || !reason.trim()} onClick={archive}>
                保存分支状态
              </button>
            </div>
          )}
        </section>
      </div>
    </aside>
  )
}
