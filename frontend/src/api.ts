import type {
  Workspace,
  ResearcherConstraints,
  ResearchNode,
  Transition,
  Paper,
  SuggestionResult,
  FacetKey,
} from './types'

export let modelMode = ''
export async function request<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const response = await fetch('/api' + path, {
    method,
    headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  }).catch(() => {
    throw new Error('无法连接 Flask 后端，请检查 5000 端口的服务。')
  })
  const result = await response.json().catch(() => {
    throw new Error('后端没有返回 JSON，请确认 Flask 服务已启动。')
  })
  if (!response.ok) throw new Error(result.error || '请求失败，请重试。')
  modelMode = response.headers.get('X-LLM-Mode') || modelMode
  return result as T
}
const nodePath = (id: string) => '/nodes/' + encodeURIComponent(id)
export const api = {
  workspace: () => request<Workspace>('/workspace'),
  reset: () => request<Workspace>('/workspace/reset', 'POST', {}),
  constraints: (value: ResearcherConstraints) =>
    request<{
      researcher_constraints: ResearcherConstraints
      impacts: { node_id: string; message: string }[]
    }>('/constraints', 'PUT', { ...value, check_impact: true }),
  ingest: (paper: Pick<Paper, 'title' | 'authors_year' | 'abstract'>) =>
    request<{ node: ResearchNode; paper: Paper }>('/papers/ingest', 'POST', paper),
  createNode: (data: Partial<ResearchNode>) => request<{ node: ResearchNode }>('/nodes', 'POST', data),
  updateNode: (id: string, data: Partial<ResearchNode>) =>
    request<{ node: ResearchNode }>(nodePath(id), 'PUT', data),
  suggestions: (id: string) => request<SuggestionResult>(nodePath(id) + '/suggestions', 'POST', {}),
  evolve: (
    id: string,
    data: {
      target_facet: FacetKey
      suggestion_text: string
      user_instruction: string
      mark_parent_blocked: boolean
    }
  ) => request<{ node: ResearchNode; edge: Transition }>(nodePath(id) + '/evolve', 'POST', data),
  brief: (node_ids: string[]) => request<{ markdown: string }>('/brief/generate', 'POST', { node_ids }),
}
