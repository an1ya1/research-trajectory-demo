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
import type { Asset, Paper, Provenance, ResearcherConstraints, Workspace } from '../types'

type Props = {
  workspace: Workspace
  onSaved: () => Promise<void>
  onCollapse: () => void
  report: (s: string) => void
}
const sourceLabels: Record<Provenance, string> = {
  user_reported: '用户填报', imported: '导入', synthetic: '模拟',
}
const assetKinds = { pipeline: '管线', dataset: '数据集', code: '代码', model: '模型' }
// An edit confirms only that field. Other unknown v1 values still need confirmation.
function reported(block: { unknown_fields?: string[] }, field: string) {
  const unknown = block.unknown_fields?.filter((name) => name !== field)
  return { provenance: 'user_reported' as const, unknown_fields: unknown?.length ? unknown : undefined }
}
const paperFields = { problem_rq: '研究问题', method: '方法', evaluation: '评估', limitation: '局限' }
export default function LeftPanel({ workspace, onSaved, onCollapse, report }: Props) {
  const [draft, setDraft] = useState(workspace.researcher_constraints)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [assetsEdit, setAssetsEdit] = useState(false)
  const [tagText, setTagText] = useState(draft.skill_profile.tags.join('，'))
  const [adding, setAdding] = useState(false)
  const [paper, setPaper] = useState({ title: '', authors_year: '', abstract: '' })
  const [impacts, setImpacts] = useState<{ node_id: string; message: string }[]>([])
  const [opened, setOpened] = useState('')
  const { rich, tight } = workspace.constraint_presets
  const { compute, time_budget: budget, skill_profile: skills } = draft
  const same = (preset: ResearcherConstraints) => JSON.stringify(draft) === JSON.stringify(preset)
  function updateAsset(index: number, change: Partial<Asset>) {
    setDraft({ ...draft, existing_assets: draft.existing_assets.map((a, i) =>
      i === index ? { ...a, ...change, provenance: 'user_reported' } : a) })
  }
  async function save(value: ResearcherConstraints) {
    setBusy(true)
    setError('')
    try {
      const response = await api.constraints(value)
      setDraft(response.researcher_constraints)
      setTagText(response.researcher_constraints.skill_profile.tags.join('，'))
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
            <div className="field">
              <div className="field-label">
                <Cpu size={15} /> 算力边界 <small>{sourceLabels[compute.provenance]}</small>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {([
                  ['vram_gb', '每卡显存 (GB)'],
                  ['gpu_count', 'GPU 数量'],
                  ['max_trainable_params_b', '可训练参数上限 (B)'],
                ] as const).map(([key, label]) => {
                  const unknown = compute.unknown_fields?.includes(key)
                  const optional = key === 'max_trainable_params_b'
                  return (
                    <label key={key}>
                      {label}
                      <input type="number" min="0" step={key === 'gpu_count' ? 1 : 'any'}
                        required={!optional && !unknown}
                        value={unknown || !Number.isFinite(compute[key]) ? '' : compute[key] ?? ''}
                        placeholder={unknown ? '待补充' : optional ? '未指定' : undefined}
                        onChange={(e) => setDraft({ ...draft, compute: {
                          ...compute, ...reported(compute, key),
                          [key]: optional && e.target.value === '' ? null : e.target.valueAsNumber,
                        } })}
                      />
                    </label>
                  )
                })}
                <label>
                  可用集群
                  <select value={compute.unknown_fields?.includes('has_cluster') ? '' : String(compute.has_cluster)}
                    onChange={(e) => setDraft({ ...draft, compute: {
                      ...compute, ...reported(compute, 'has_cluster'), has_cluster: e.target.value === 'true',
                    } })}>
                    {compute.unknown_fields?.includes('has_cluster') && <option value="">待补充</option>}
                    <option value="true">有</option>
                    <option value="false">无</option>
                  </select>
                </label>
              </div>
            </div>
            <label className="field">
              <span><CalendarDays size={15} /> 时间窗口（周） <small>{sourceLabels[budget.provenance]}</small></span>
              <input type="number" min="0" step="any" placeholder="待补充"
                required={!budget.unknown_fields?.includes('weeks')}
                value={budget.unknown_fields?.includes('weeks') || !Number.isFinite(budget.weeks) ? '' : budget.weeks}
                onChange={(e) => setDraft({ ...draft, time_budget: {
                  ...budget, ...reported(budget, 'weeks'), weeks: e.target.valueAsNumber,
                } })}
              />
            </label>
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
                <div className="stack">
                  {draft.existing_assets.map((asset, i) => (
                    <fieldset className="stack" key={i}>
                      <legend>资产 {i + 1} · {sourceLabels[asset.provenance]}</legend>
                      <label>编号
                        <input required value={asset.id} onChange={(e) => updateAsset(i, { id: e.target.value })} />
                      </label>
                      <label>名称
                        <input required value={asset.name} onChange={(e) => updateAsset(i, { name: e.target.value })} />
                      </label>
                      <label>类型
                        <select value={asset.kind} onChange={(e) => updateAsset(i, { kind: e.target.value as Asset['kind'] })}>
                          {Object.entries(assetKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                        </select>
                      </label>
                      <button type="button" className="btn secondary" onClick={() => setDraft({
                        ...draft, existing_assets: draft.existing_assets.filter((_, n) => n !== i),
                      })}>移除此资产</button>
                    </fieldset>
                  ))}
                  <button type="button" className="btn secondary" onClick={() => setDraft({
                    ...draft, existing_assets: [...draft.existing_assets, {
                      id: '', name: '', kind: 'code', provenance: 'user_reported',
                    }],
                  })}><Plus size={13} /> 添加资产</button>
                </div>
              ) : (
                <div className="asset-tags">
                  {draft.existing_assets.map((a, i) => (
                    <span key={i} title={a.id + ' · ' + sourceLabels[a.provenance]}>{a.name} · {assetKinds[a.kind]}</span>
                  ))}
                  {!draft.existing_assets.length && <span>暂无资产</span>}
                </div>
              )}
            </div>
            <div className="field">
              <div className="field-label"><UserRound size={15} /> 技能画像 <small>{sourceLabels[skills.provenance]}</small></div>
              <label>技能标签（逗号分隔）
                <input value={tagText} onChange={(e) => {
                  setTagText(e.target.value)
                  const tags = [...new Set(e.target.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean))]
                  setDraft({ ...draft, skill_profile: { ...skills, tags, provenance: 'user_reported' } })
                }} />
              </label>
              <label>自述
                <textarea rows={2} value={skills.self_report} onChange={(e) => setDraft({
                  ...draft, skill_profile: { ...skills, self_report: e.target.value, provenance: 'user_reported' },
                })} />
              </label>
            </div>
            <label className="field">备注
              <textarea rows={2} value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} />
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
