import { useState, type FormEvent } from 'react'
import Dialog from './Dialog'
import { api } from '../api'
import { typeLabels, facetLabels, type ResearchNode, type FacetKey } from '../types'
export default function NewNodeModal({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (id: string) => Promise<void>
}) {
  const [kind, setKind] = useState<ResearchNode['type']>('I'),
    [title, setTitle] = useState(''),
    [summary, setSummary] = useState('')
  const [facets, setFacets] = useState({
    problem_rq: '',
    proposed_design: '',
    evaluation_method: '',
    contribution_impact: '',
  })
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await api.createNode({ type: kind, title, ...(kind === 'I' ? { facets } : { summary }) })
      await onCreated(r.node.id)
      onClose()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog title="新建节点" onClose={onClose}>
      <form onSubmit={submit}>
        <div className="dialog-body stack">
          <label className="field">
            <span>节点类型</span>
            <select value={kind} onChange={(e) => setKind(e.target.value as ResearchNode['type'])}>
              {Object.entries(typeLabels).map(([k, v]) => (
                <option key={k} value={k}>
                  {k} · {v}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>节点标题</span>
            <input autoFocus required value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          {kind === 'I' ? (
            (Object.keys(facetLabels) as FacetKey[]).map((k) => (
              <label key={k} className="field">
                <span>{facetLabels[k]}</span>
                <textarea
                  rows={2}
                  value={facets[k]}
                  onChange={(e) => setFacets({ ...facets, [k]: e.target.value })}
                />
              </label>
            ))
          ) : (
            <label className="field">
              <span>正文</span>
              <textarea rows={4} value={summary} onChange={(e) => setSummary(e.target.value)} />
            </label>
          )}
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
        </div>
        <div className="dialog-foot">
          <button className="btn secondary" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn primary" disabled={busy}>
            创建节点
          </button>
        </div>
      </form>
    </Dialog>
  )
}
