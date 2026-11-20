import { useState } from 'react'
import { Download, FileText, LoaderCircle } from 'lucide-react'
import { api } from '../api'
import type { Workspace } from '../types'
import Dialog from './Dialog'

function initialPath(workspace: Workspace, selectedId: string | null) {
  const ids = new Set<string>()
  const visit = (id: string) => {
    if (ids.has(id)) return
    ids.add(id)
    workspace.edges
      .filter((e) => e.target_id === id)
      .flatMap((e) => e.source_ids)
      .forEach((source) => {
        if (workspace.nodes.some((n) => n.id === source && n.type !== 'L')) visit(source)
      })
  }
  const tip =
    selectedId || [...workspace.nodes].reverse().find((n) => n.type === 'I' && n.status === 'active')?.id
  if (tip) visit(tip)
  return ids
}
export default function BriefModal({
  workspace,
  selectedId,
  onClose,
}: {
  workspace: Workspace
  selectedId: string | null
  onClose: () => void
}) {
  const [picked, setPicked] = useState(() => initialPath(workspace, selectedId))
  const [markdown, setMarkdown] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false)
  const nodes = [...workspace.nodes].sort((a, b) => a.temporal_index - b.temporal_index)
  async function generate() {
    setBusy(true)
    setError('')
    try {
      setMarkdown((await api.brief(nodes.filter((n) => picked.has(n.id)).map((n) => n.id))).markdown)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  function download() {
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = '研究简报.md'
    anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1500)
  }
  return (
    <Dialog title="研究简报" onClose={onClose}>
      <div className="dialog-body">
        {markdown ? (
          <article className="brief-preview">
            {markdown.split('\n').map((line, i) => {
              if (/^# /.test(line)) return <h2 key={i}>{line.slice(2)}</h2>
              if (/^#{2,6} /.test(line)) return <h3 key={i}>{line.replace(/^#+ /, '')}</h3>
              return line.trim() ? (
                <p key={i}>{line.replace(/^[-*] /, '• ').replace(/\*\*/g, '')}</p>
              ) : null
            })}
          </article>
        ) : (
          <>
            <h3>选择简报路径</h3>
            <p className="muted mb-3">已勾选当前节点及其上游研究节点。可调整后生成。</p>
            <div className="path-list">
              {nodes.map((n) => (
                <label key={n.id}>
                  <input
                    type="checkbox"
                    checked={picked.has(n.id)}
                    onChange={() => {
                      const next = new Set(picked)
                      if (next.has(n.id)) next.delete(n.id)
                      else next.add(n.id)
                      setPicked(next)
                    }}
                  />
                  <span className="mono">{n.id}</span>
                  <span>{n.title}</span>
                </label>
              ))}
            </div>
          </>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
      <footer className="dialog-foot">
        {markdown ? (
          <>
            <button className="btn secondary" onClick={() => setMarkdown('')}>
              调整路径
            </button>
            <button className="btn primary" onClick={download}>
              <Download size={15} />
              下载 Markdown
            </button>
          </>
        ) : (
          <button className="btn primary" disabled={!picked.size || busy} onClick={generate}>
            {busy ? <LoaderCircle className="spin" size={15} /> : <FileText size={15} />}生成简报 ·{' '}
            {picked.size} 个节点
          </button>
        )}
      </footer>
    </Dialog>
  )
}
