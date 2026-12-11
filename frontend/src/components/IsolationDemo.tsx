import { useEffect, useState } from 'react'
import {
  ArrowRight, CheckCircle2, Clock3, Eye, EyeOff, Layers, Lock,
  ShieldCheck, Shuffle, XCircle, Zap,
} from 'lucide-react'
import { wikiApi, type Example, type Snapshot } from '../wiki'
import './isolation.css'

// 产品名与身份标签集中在这里：内部域键 research/work 是存储协议，
// 业务身份文案可按行业替换（后端 MEMORY_DOMAIN_PROFILES 同步配置）。
const BRAND = '界记'
const domainLabels = { research: '身份 A · 科研', work: '身份 B · 工作' } as const
const verdictLabels: Record<string, { text: string; tone: 'ok' | 'warn' | 'bad' }> = {
  SUPPORTED: { text: '前提成立 · 放行', tone: 'ok' },
  IMPACTED: { text: '时段被占 · 拦截', tone: 'warn' },
  OUTDATED: { text: '前提过时 · 拦截', tone: 'bad' },
  UNRESOLVED: { text: '依据不足 · 待确认', tone: 'warn' },
}
const SANITIZED = '占用时段（业务细节见来源域条目）'
const clock = (value: string) => value.slice(11, 16)

interface Probe {
  timestamp: string
  user_query: string
  revision: number
  wiki: Example['queries'][number]['wiki']
  baseline: { final_response: string }
}

function ProbeCard({ probe }: { probe: Probe }) {
  const verdict = verdictLabels[probe.wiki.query_analysis.premise_verdict]
    || { text: probe.wiki.query_analysis.premise_verdict, tone: 'warn' as const }
  return (
    <article className="iso-probe">
      <header>
        <time>{clock(probe.timestamp)}</time>
        <span className={`iso-verdict ${verdict.tone}`}>
          {verdict.tone === 'ok' ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
          {verdict.text}
        </span>
      </header>
      <p className="iso-question">{probe.user_query}</p>
      <div className="iso-arms">
        <section className="iso-arm baseline">
          <h4><Eye size={14} />全对话基线 · 无隔离</h4>
          <p>{probe.baseline.final_response}</p>
          <small>模型看到截至该时点的完整对话，两个身份的细节混在同一上下文里。</small>
        </section>
        <section className="iso-arm guarded">
          <h4><ShieldCheck size={14} />{BRAND} · 不对称隔离</h4>
          <p>{probe.wiki.final_response}</p>
          <small>只读身份 A 的状态与共享资源约束；回答引用的条目 ID：
            {probe.wiki.query_analysis.matched_stale_or_impacted_ids.join(' · ') || '无'}</small>
        </section>
      </div>
    </article>
  )
}

export default function IsolationDemo() {
  const [example, setExample] = useState<Example | null>(null)
  const [step, setStep] = useState(0)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let mounted = true
    wikiApi.example()
      .then(result => { if (mounted) { setExample(result); setStep(result.turns.length - 1); setError('') } })
      .catch(e => { if (mounted) setError((e as Error).message) })
    return () => { mounted = false }
  }, [retry])

  const frame = example?.turns[step]
  const snapshot: Snapshot | undefined = frame?.snapshot
  const blocks = snapshot?.shared_resource.multi_slots.occupied_blocks || []
  const activeDomain = snapshot?.shared_resource.single_slots.current_active_domain?.value
  const probes = example?.queries || []
  const visibleProbes = probes.filter(q => q.revision <= (snapshot?.revision ?? 0))

  return (
    <div className="iso-app">
      <header className="iso-top">
        <span className="iso-brand"><Layers size={22} />{BRAND}</span>
        <span className="iso-tagline">多身份智能体记忆隔离中间件</span>
        <nav aria-label="页面导航">
          <a href="?" aria-current="page">隔离演示</a>
          <a href="?view=wiki">我的记忆</a>
          <a href="?view=demo">状态回放</a>
          <a href="?view=trajectory">轨迹示例</a>
        </nav>
      </header>

      <main className="iso-main">
        <section className="iso-hero">
          <h1>一个用户，多个身份。<br />业务细节互相隔离，资源约束照常穿透。</h1>
          <p>
            {BRAND} 是智能体的记忆中间件：私事、工作、科研各自成域，写入时裁决、读取时校验。
            时间窗与精力等资源约束跨域可见，让排程不失真；业务原话只留在来源域，
            跨域描述自动脱敏。身份档案可配置，同一套内核适配任意两个业务身份。
          </p>
          <ul className="iso-pillars">
            <li><Lock size={17} /><b>域内隔离</b><span>身份 B 的客户细节，身份 A 的读取上下文里根本不出现。</span></li>
            <li><Zap size={17} /><b>约束穿透</b><span>占用时段、可用时间、精力水平跨域生效，计划失效会被主动拦截。</span></li>
            <li><EyeOff size={17} /><b>共享层脱敏</b><span>跨域可见的占用描述只保留中性占位，原文完整留在审计回执。</span></li>
            <li><Shuffle size={17} /><b>行业无关</b><span>科研/工作只是默认示例；换成客户经理/合规等任意双身份，内核不变。</span></li>
          </ul>
        </section>

        {error && <div className="iso-error" role="alert">
          {error} <button onClick={() => setRetry(v => v + 1)}>重新加载</button>
        </div>}
        {!example && !error && <p className="iso-loading" role="status">正在加载演示数据…</p>}

        {example && snapshot && <>
          <section className="iso-card">
            <header className="iso-card-head">
              <h2><Clock3 size={18} />一天里的身份切换</h2>
              <span className="iso-mode">离线剧本回放 · 流程验证（模型效果以在线对照为准）</span>
            </header>
            <div className="iso-timeline" role="tablist" aria-label="选择时间片">
              {example.turns.map((event, i) => (
                <button key={event.snapshot.revision} role="tab" aria-selected={step === i}
                  onClick={() => setStep(i)}>
                  <time>{clock(event.timestamp)}</time>
                  <span>{event.user_msg}</span>
                </button>
              ))}
            </div>
            <div className="iso-now">
              <span className="iso-domain-chip" data-domain={activeDomain}>
                当前活跃 · {domainLabels[activeDomain as keyof typeof domainLabels] || activeDomain || '待记录'}
              </span>
              <span className="iso-revision">状态版本 {snapshot.revision}</span>
            </div>
          </section>

          <section className="iso-card">
            <header className="iso-card-head">
              <h2><ShieldCheck size={18} />同一时刻，两个身份各自看到什么</h2>
            </header>
            <div className="iso-lanes">
              {(['research', 'work'] as const).map(domain => (
                <section className="iso-lane" key={domain} data-domain={domain}>
                  <header>
                    <b>{domainLabels[domain]}</b>
                    <span>{snapshot[domain].items.length} 条状态</span>
                  </header>
                  {snapshot[domain].items.length === 0 &&
                    <p className="iso-lane-empty">此刻还没有本身份的业务条目。</p>}
                  {snapshot[domain].items.map(item => (
                    <article className="iso-item" key={item.id} data-status={item.status}>
                      <span className="iso-status">{item.status}</span>
                      <h3>{item.title}</h3>
                      <p>{item.content}</p>
                    </article>
                  ))}
                </section>
              ))}
            </div>
            <div className="iso-shared">
              <h3><Zap size={15} />共享资源层 · 两个身份都可见</h3>
              {blocks.length === 0 && <p className="iso-lane-empty">当前没有跨域占用记录。</p>}
              {blocks.map(block => (
                <div className="iso-block" key={block.id}
                  data-sanitized={block.description === SANITIZED ? 'yes' : 'no'}>
                  <span className="iso-block-source">
                    来源 · {domainLabels[block.source_domain as keyof typeof domainLabels] || block.source_domain || '未知'}
                  </span>
                  <p>{block.description}</p>
                  {block.description === SANITIZED
                    ? <small><EyeOff size={13} />已脱敏：业务原话只保留在来源域条目与审计回执中</small>
                    : <small><Eye size={13} />中性描述：不含来源域业务细节</small>}
                </div>
              ))}
            </div>
          </section>

          <section className="iso-card">
            <header className="iso-card-head">
              <h2><ArrowRight size={18} />探针实测 · 隔离如何改变回答</h2>
              <span className="iso-mode">截至版本 {snapshot.revision} 的已提问探针</span>
            </header>
            {visibleProbes.length === 0 &&
              <p className="iso-lane-empty">这个时间点还没有探针提问，向后切换时间片查看。</p>}
            {visibleProbes.map(probe => <ProbeCard key={probe.timestamp} probe={probe} />)}
          </section>
        </>}

        <footer className="iso-foot">
          <p>{BRAND} · 记忆即服务：HTTP API（Bearer 鉴权）与 MCP server（stdio）双接入，
            版本化快照、幂等写入、写入时裁决与查询硬锁。演示数据为离线剧本，仅验证流程与隔离边界。</p>
        </footer>
      </main>
    </div>
  )
}