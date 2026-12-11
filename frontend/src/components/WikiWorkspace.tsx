import { useEffect, useRef, useState } from 'react'
import { BookOpen, ChevronRight, Clock3, Layers, Plus } from 'lucide-react'
import { localTimestamp, wikiApi, type Answer, type Domain, type Example, type Item, type Personal,
  type Snapshot, type Status, type Turn, type WriteInput } from '../wiki'
import Dialog from './Dialog'
import './wiki.css'

const statuses: Record<Status, string> = {
  ACTIVE: '进行中', PAUSED: '已挂起', IMPACTED: '待重排', STALE: '已失效', DONE: '已完成',
}
const order: Status[] = ['ACTIVE', 'PAUSED', 'IMPACTED', 'STALE', 'DONE']
const domains = { research: '科研', work: '工作' } as const
const verdicts: Record<string, string> = {
  SUPPORTED: '当前前提可用', IMPACTED: '计划需要重排', OUTDATED: '前提已过时', UNRESOLVED: '依据不足',
}
const clock = (value: string) => value.slice(11, 16)

function StateItem({ item }: { item: Item }) {
  return <article className="wiki-item" data-status={item.status}>
    <header><span className="wiki-status">{statuses[item.status]}</span><code>{item.id}</code></header>
    <h3>{item.title}</h3>
    <p>{item.content}</p>
    {item.status_reason && <p className="wiki-reason">{item.status_reason}</p>}
    {item.superseded_by && <small>替代条目 · {item.superseded_by}</small>}
    {item.checkpoint && ['ACTIVE', 'PAUSED'].includes(item.status) && <dl className="checkpoint">
      <dt>停在</dt><dd>{item.checkpoint.stopped_at}</dd>
      <dt>下一步</dt><dd>{item.checkpoint.next_action}</dd>
      {item.checkpoint.estimated_effort && <><dt>预计用时</dt><dd>{item.checkpoint.estimated_effort}</dd></>}
    </dl>}
    <details><summary>查看证据</summary><blockquote>{item.evidence}</blockquote>
      <small>最近更新 · {item.updated_at}</small>
    </details>
  </article>
}

function Resources({ shared }: { shared: Snapshot['shared_resource'] }) {
  const slots = shared.single_slots
  return <section className="wiki-panel">
    <h2><Clock3 size={17} />共享资源</h2>
    <dl className="wiki-resources">
      {([['current_active_domain', '当前领域'], ['remaining_time_window', '可用时间'], ['energy_level', '精力']] as const)
        .map(([key, name]) => {
          const value = slots[key]?.value
          return <div key={key}><dt>{name}</dt><dd>{domains[value as Domain] || value || '待记录'}</dd></div>
        })}
    </dl>
    {Object.entries(shared.multi_slots).map(([slot, blocks]) => blocks.length > 0 &&
      <div className="wiki-blocks" key={slot}><h4>{slot === 'occupied_blocks' ? '时段占用' : '算力与环境'}</h4>
        {blocks.map(block => <p key={block.id}><small>{statuses[block.status]}</small> {block.description}</p>)}
      </div>)}
  </section>
}

function TurnRecord({ turn }: { turn: Turn }) {
  return <section className="wiki-panel">
    <h2>本轮写入 <time>{clock(turn.timestamp)}</time></h2>
    <blockquote>{turn.user_msg}</blockquote>
    <details><summary>裁决依据与操作（{turn.decision.ops.length}）</summary>
      <p>{turn.decision.reasoning}</p><pre>{JSON.stringify(turn.decision.ops, null, 2)}</pre>
    </details>
  </section>
}

export default function WikiWorkspace() {
  const [personal, setPersonal] = useState<Personal | null>(null)
  const [example, setExample] = useState<Example | null>(null)
  const [step, setStep] = useState(0)
  const [domain, setDomain] = useState<Domain>('research')
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [question, setQuestion] = useState('')
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const pendingTurn = useRef<WriteInput | null>(null)
  useEffect(() => {
    let mounted = true
    async function load() {
      const view = new URLSearchParams(location.search).get('view')
      if (view !== 'demo') {
        const current = await wikiApi.current()
        if (view === 'wiki' || current.snapshot.revision || current.live_available) {
          if (mounted) setPersonal(current)
          return
        }
      }
      const replay = await wikiApi.example()
      if (mounted) {
        setStep(replay.turns.length - 1)
        setExample(replay)
      }
    }
    setError('')
    load().catch(e => { if (mounted) setError(e.message) })
    return () => { mounted = false }
  }, [retry])

  const frame = example?.turns[step]
  const snapshot = frame?.snapshot || personal?.snapshot
  const turn = frame || personal?.receipt
  const items = snapshot?.[domain].items || []
  const comparison = example?.queries.find(q => q.wiki === answer)

  async function write() {
    setBusy(true)
    setError('')
    const input = pendingTurn.current?.user_msg === draft ? pendingTurn.current :
      { turn_id: crypto.randomUUID(), timestamp: localTimestamp(), user_msg: draft }
    pendingTurn.current = input
    try {
      const updated = await wikiApi.write(input)
      setPersonal(updated)
      setEditing(false)
      setDraft('')
      setAnswer(null)
      pendingTurn.current = null
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  async function ask() {
    setBusy(true)
    setAnswer(null)
    setError('')
    try { setAnswer(await wikiApi.ask(question, domain)) }
    catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }

  return <div className="wiki-app">
    <header className="wiki-top">
      <span className="wiki-brand"><Layers size={22} />界记</span>
      <nav aria-label="工作台">
        <a href="?">隔离演示</a>
        <a href="?view=wiki" aria-current={personal ? 'page' : undefined}>我的记忆</a>
        <a href="?view=demo" aria-current={example ? 'page' : undefined}>状态回放</a>
        <a href="?view=trajectory">轨迹示例</a>
      </nav>
    </header>
    <main className="wiki-main">
      <header className="wiki-title">
        <div><h1>{example ? '双身份切换的一天（科研 × 工作示例）' : '我的记忆 · 双身份状态'}</h1>
          {snapshot && <p>{example ? '离线剧本回放' : '个人工作区'} · {turn ? turn.timestamp.slice(0, 10) + ' · ' : ''}版本 {snapshot.revision}</p>}
        </div>
        {personal?.live_available && <button className="wiki-primary" onClick={() => { setEditing(true); setError('') }} disabled={busy}>
          <Plus size={16} />记录进展</button>}
      </header>
      {error && !editing && <div className="error" role="alert">{error} {!snapshot &&
        <button onClick={() => setRetry(v => v + 1)}>重新加载</button>}</div>}
      {!snapshot && !error && <p role="status">正在读取状态…</p>}
      {example && <section className="wiki-timeline" aria-label="选择时间片">
        {example.turns.map((event, i) =>
          <button key={event.snapshot.revision} aria-pressed={step === i}
            onClick={() => { setStep(i); setAnswer(null) }}>
            <time>{clock(event.timestamp)}</time><span>{event.user_msg}</span>
          </button>)}
      </section>}
      {personal && !personal.live_available && <p className="wiki-offline">
        自由记录和提问需要在后端设置 OPENAI_API_KEY。<a href="?view=demo">查看离线回放 →</a>
      </p>}
      {snapshot && <div className="wiki-columns">
        <section className="wiki-ledger">
          <header className="wiki-ledger-head"><h2><BookOpen size={19} />状态条目</h2>
            <div className="wiki-tabs" aria-label="领域">{(['research', 'work'] as const).map(key =>
              <button key={key} aria-pressed={key === domain} disabled={busy}
                onClick={() => { setDomain(key); setAnswer(null) }}>{domains[key]} {snapshot[key].items.length}</button>)}</div>
          </header>
          {items.length === 0 && <p className="wiki-empty">当前还没有{domains[domain]}条目。</p>}
          {order.flatMap(status => items.filter(item => item.status === status)
            .map(item => <StateItem item={item} key={item.id} />))}
        </section>
        <aside className="wiki-aside">
          <Resources shared={snapshot.shared_resource} />
          <section className="wiki-panel">
            <h2>前提校验</h2>
            {example ? <><p className="wiki-hint">选择问题，查看提问时的状态和答复。</p>
              {example.queries.map(q => <button className="wiki-question" key={q.user_query}
                onClick={() => {
                  setStep(example.turns.findIndex(event => event.snapshot.revision === q.revision))
                  setDomain(q.wiki.query_analysis.target_domain === 'work' ? 'work' : 'research')
                  setAnswer(q.wiki)
                }}><span><time>{clock(q.timestamp)}</time> {q.user_query}</span><ChevronRight size={15} /></button>)}</>
              : <form onSubmit={e => { e.preventDefault(); ask() }}>
                <textarea aria-label="针对当前领域提问" placeholder={domain === 'research' ? '接着做实验，我应该从哪一步开始？' : '目前还有哪些交付要跟进？'}
                  value={question} onChange={e => { setQuestion(e.target.value); setAnswer(null) }} disabled={busy || !personal?.live_available} />
                <button className="wiki-primary" disabled={busy || !question.trim() || !personal?.live_available}>查询{domains[domain]}状态</button>
              </form>}
            {answer && <div role="status" className="wiki-answer">
              <strong>{verdicts[answer.query_analysis.premise_verdict] || answer.query_analysis.premise_verdict}</strong>
              <p>{answer.final_response}</p>
              <small>{answer.query_analysis.matched_stale_or_impacted_ids.join(' · ')}</small>
              {comparison && <details><summary>查看全对话基线（脚本回包）</summary>
                <p>{comparison.baseline.final_response}</p></details>}
            </div>}
          </section>
          {turn && <TurnRecord turn={turn} />}
        </aside>
      </div>}
    </main>
    {editing && <Dialog title="记录一轮进展" onClose={() => { if (!busy) setEditing(false) }}>
      <form className="wiki-editor" onSubmit={e => { e.preventDefault(); write() }}>
        <label htmlFor="turn-text">这轮发生了什么变化？</label>
        <textarea id="turn-text" autoFocus rows={5} value={draft} disabled={busy}
          onChange={e => setDraft(e.target.value)} placeholder="记录实验进展、工作插单，或接下来可用的时间。" />
        {error && <p role="alert" className="error">{error}</p>}
        <button className="wiki-primary" disabled={busy || !draft.trim()}>{busy ? '正在裁决…' : '提交并更新状态'}</button>
      </form>
    </Dialog>}
  </div>
}
