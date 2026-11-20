import { useState, type FormEvent } from 'react'
import {
  BookOpen,
  Boxes,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronsLeft,
  Cpu,
  Layers3,
  Library,
  Pencil,
  Plus,
  Save,
  SlidersHorizontal,
  UserRound,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { Workspace, ResearcherConstraints, Paper } from '../types'

type Props = {
  workspace: Workspace
  onSaved: () => Promise<void>
  onCollapse: () => void
  report: (s: string) => void
}
const tight: ResearcherConstraints = {
  compute: '单卡 RTX 4090（24G 显存），无法全量微调 7B 多模态模型',
  time_budget: '3 周，完成可复现的 MVP 实验',
  existing_assets: ['PyTorch 音频特征提取脚本', '500 条已清洗的音频与文本情感标注'],
  skill_profile: '擅长 PyTorch 实验和系统原型，能独立实现轻量训练与消融实验',
}
const rich: ResearcherConstraints = {
  compute: '8xA100 集群，每卡 80G 显存',
  time_budget: '6 个月长文周期',
  existing_assets: ['多模态训练集群', '完整训练和评测管线', '跨语料情感标注集'],
  skill_profile: '完整团队覆盖模型训练、数据工程、统计分析与系统实现',
}
const paperFields = { problem_rq: '研究问题', method: '方法', evaluation: '评估', limitation: '局限' }
export default function LeftPanel({ workspace, onSaved, onCollapse, report }: Props) {
  const [draft, setDraft] = useState(workspace.researcher_constraints)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [assetsEdit, setAssetsEdit] = useState(false)
  const [assetsText, setAssetsText] = useState(draft.existing_assets.join('\n'))
  const [adding, setAdding] = useState(false)
  const [paper, setPaper] = useState({ title: '', authors_year: '', abstract: '' })
  const [impacts, setImpacts] = useState<{ node_id: string; message: string }[]>([])
  const [opened, setOpened] = useState('')
  const same = (preset: ResearcherConstraints) =>
    JSON.stringify(draft.existing_assets) === JSON.stringify(preset.existing_assets) &&
    draft.compute === preset.compute &&
    draft.time_budget === preset.time_budget &&
    draft.skill_profile === preset.skill_profile
  async function save(value: ResearcherConstraints) {
    setBusy(true)
    setError('')
    try {
      const response = await api.constraints(value)
      setDraft(response.researcher_constraints)
      setAssetsText(response.researcher_constraints.existing_assets.join('\n'))
      setAssetsEdit(false)
      setImpacts(response.impacts)
      await onSaved()
      report('研究者条件已保存')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function ingest(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { paper: created } = await api.ingest(paper)
      await onSaved()
      setAdding(false)
      setOpened(created.id)
      setPaper({ title: '', authors_year: '', abstract: '' })
      report('文献已解析并加入画布')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <aside className="left-panel panel">
      <header className="panel-head">
        <span className="heading-icon">
          <SlidersHorizontal size={17} />
        </span>
        <h2>研究者条件</h2>
        <button className="icon-btn ml-auto" title="折叠左栏" aria-label="折叠左栏" onClick={onCollapse}>
          <ChevronsLeft size={16} />
        </button>
      </header>
      <div className="panel-content">
        <section className="constraint-zone">
          <div className="section-heading">
            <span>场景预设</span>
          </div>
          <div className="presets">
            <button
              disabled={busy}
              className={same(rich) ? 'chosen rich' : 'rich'}
              onClick={() => save(rich)}
            >
              <span className="preset-dot" />
              资源充裕模式{same(rich) && <Check size={13} />}
            </button>
            <button
              disabled={busy}
              className={same(tight) ? 'chosen tight' : 'tight'}
              onClick={() => save(tight)}
            >
              <span className="preset-dot" />
              单卡 3 周极限模式{same(tight) && <Check size={13} />}
            </button>
          </div>
          <form
            className="constraint-form"
            onSubmit={(e) => {
              e.preventDefault()
              void save(draft)
            }}
          >
            {(
              [
                ['compute', '算力边界', Cpu],
                ['time_budget', '时间窗口', CalendarDays],
              ] as const
            ).map(([key, label, Icon]) => (
              <label className="field" key={key}>
                <span>
                  <Icon size={15} />
                  {label}
                </span>
                <textarea
                  required
                  rows={key === 'compute' ? 2 : 1}
                  value={draft[key]}
                  onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
                />
              </label>
            ))}
            <div className="field">
              <div className="field-label">
                <Boxes size={15} />
                已有资产
                <button
                  className="icon-btn ml-auto"
                  type="button"
                  aria-label="编辑已有资产"
                  title="编辑已有资产"
                  onClick={() => setAssetsEdit(!assetsEdit)}
                >
                  <Pencil size={12} />
                </button>
              </div>
              {assetsEdit ? (
                <label>
                  <span className="muted">每行一项</span>
                  <textarea
                    aria-label="已有资产"
                    value={assetsText}
                    rows={3}
                    onChange={(e) => {
                      setAssetsText(e.target.value)
                      setDraft({
                        ...draft,
                        existing_assets: e.target.value
                          .split('\n')
                          .map((s) => s.trim())
                          .filter(Boolean),
                      })
                    }}
                  />
                </label>
              ) : (
                <div className="asset-tags">
                  {draft.existing_assets.map((a, i) => (
                    <span key={i}>{a}</span>
                  ))}
                  {!draft.existing_assets.length && <span>暂无资产</span>}
                </div>
              )}
            </div>
            <label className="field">
              <span>
                <UserRound size={15} />
                技能画像
              </span>
              <textarea
                required
                rows={2}
                value={draft.skill_profile}
                onChange={(e) => setDraft({ ...draft, skill_profile: e.target.value })}
              />
            </label>
            <button className="btn secondary wide" disabled={busy}>
              <Save size={15} />
              保存约束
            </button>
          </form>
          {impacts.length > 0 && (
            <details className="impact">
              <summary>查看条件影响 · {impacts.length}</summary>
              {impacts.map((i) => (
                <p key={i.node_id}>
                  <b>{i.node_id}</b> {i.message}
                </p>
              ))}
            </details>
          )}
        </section>
        <section className="papers-zone">
          <div className="section-title">
            <Library size={18} />
            <h2>文献托盘</h2>
            <span className="count">{workspace.papers.length}</span>
            <button
              title={adding ? '关闭表单' : '添加论文'}
              aria-label={adding ? '关闭表单' : '添加论文'}
              className="icon-btn ml-auto"
              onClick={() => setAdding(!adding)}
            >
              {adding ? <X size={17} /> : <Plus size={17} />}
            </button>
          </div>
          {adding && (
            <form className="paper-form stack" onSubmit={ingest}>
              {(
                [
                  ['title', '论文标题'],
                  ['authors_year', '作者与年份'],
                  ['abstract', '摘要'],
                ] as const
              ).map(([key, label]) => (
                <label className="field" key={key}>
                  <span>{label}</span>
                  {key === 'abstract' ? (
                    <textarea
                      required
                      rows={4}
                      value={paper[key]}
                      onChange={(e) => setPaper({ ...paper, [key]: e.target.value })}
                    />
                  ) : (
                    <input
                      required
                      value={paper[key]}
                      onChange={(e) => setPaper({ ...paper, [key]: e.target.value })}
                    />
                  )}
                </label>
              ))}
              <button disabled={busy} className="btn primary">
                <Layers3 size={14} />
                {busy ? '正在处理…' : '解析并添加'}
              </button>
            </form>
          )}
          {workspace.papers.map((p) => (
            <article className="paper-item" key={p.id}>
              <button
                aria-expanded={opened === p.id}
                onClick={() => setOpened(opened === p.id ? '' : p.id)}
              >
                <span className="paper-meta">
                  <BookOpen size={14} />
                  <b>{p.id}</b>
                  <span>{p.authors_year}</span>
                  <ChevronDown size={14} className="ml-auto" />
                </span>
                <strong>{p.title}</strong>
              </button>
              {opened === p.id && (
                <dl>
                  {(Object.keys(paperFields) as (keyof Paper['facets'])[]).map((k) => (
                    <div key={k}>
                      <dt>{paperFields[k]}</dt>
                      <dd>{p.facets[k]}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </article>
          ))}
        </section>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
    </aside>
  )
}
