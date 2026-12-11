import { request } from './api'

export type Domain = 'research' | 'work'
export type Status = 'ACTIVE' | 'PAUSED' | 'STALE' | 'IMPACTED' | 'DONE'

export interface Item {
  id: string
  title: string
  content: string
  status: Status
  status_reason: string
  evidence: string
  updated_at: string
  superseded_by?: string
  checkpoint?: { stopped_at: string; next_action: string; estimated_effort: string }
}
export interface Snapshot {
  revision: number
  research: { items: Item[] }
  work: { items: Item[] }
  shared_resource: {
    single_slots: Record<string, { value: string }>
    multi_slots: Record<string, {
      id: string; description: string; status: Status
      source_domain?: Domain; source_item_id?: string
      window?: { start: string; end: string }
    }[]>
  }
}
export interface Turn {
  timestamp: string
  user_msg: string
  decision: { reasoning?: string; ops: unknown[] }
}
export interface Answer {
  query_analysis: {
    target_domain: string
    matched_stale_or_impacted_ids: string[]
    premise_verdict: string
  }
  final_response: string
}
export interface Example {
  turns: (Turn & { snapshot: Snapshot })[]
  queries: { revision: number; timestamp: string; user_query: string; wiki: Answer; baseline: { final_response: string } }[]
}
export interface Personal {
  snapshot: Snapshot
  receipt: Turn | null
  live_available: boolean
}

export interface WriteInput {
  timestamp: string
  turn_id: string
  user_msg: string
}

// Keep local dates like “今天下午” interpretable in the user's time zone.
export function localTimestamp() {
  const now = new Date()
  const offset = -now.getTimezoneOffset()
  const local = new Date(now.getTime() + offset * 60_000).toISOString().slice(0, -1)
  const hours = String(Math.floor(Math.abs(offset) / 60)).padStart(2, '0')
  const minutes = String(Math.abs(offset) % 60).padStart(2, '0')
  return local + (offset < 0 ? '-' : '+') + hours + ':' + minutes
}
export const wikiApi = {
  example: () => request<Example>('/wiki/demo'),
  current: () => request<Personal>('/wiki'),
  write: (input: WriteInput) => request<Personal>('/wiki/turns', 'POST', input),
  ask: (user_query: string, domain: Domain) =>
    request<Answer>('/wiki/query', 'POST', { user_query, domain, timestamp: localTimestamp() }),
}
