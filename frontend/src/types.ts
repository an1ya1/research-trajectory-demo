export const facetLabels = {
  problem_rq: '问题与研究问题',
  proposed_design: '设计与方法',
  evaluation_method: '评估与实验',
  contribution_impact: '贡献与影响',
} as const
export type FacetKey = keyof typeof facetLabels
export const typeLabels = {
  RQ: '研究问题',
  I: '想法更新',
  IN: '洞察',
  C: '挑战',
  L: '文献',
  R: '实验结果',
} as const
export const originLabels = { user: '用户', literature: '文献', ai_suggestion: 'AI 建议' } as const
export const triggerLabels = {
  evidence: '证据驱动',
  constraint_adaptation: '条件适配',
  abandonment: '放弃',
} as const
export type Provenance = 'user_reported' | 'imported' | 'synthetic'
export interface Asset {
  id: string
  name: string
  kind: 'pipeline' | 'dataset' | 'code' | 'model'
  provenance: Provenance
}
export interface ResearcherConstraints {
  compute: {
    vram_gb: number
    gpu_count: number
    max_trainable_params_b: number | null
    has_cluster: boolean
    provenance: Provenance
    unknown_fields?: string[]
  }
  time_budget: { weeks: number; provenance: Provenance; unknown_fields?: string[] }
  existing_assets: Asset[]
  skill_profile: { tags: string[]; self_report: string; provenance: Provenance }
  notes: string
}
export interface ResourceEstimate {
  required_vram_gb: number | null
  train_weeks: number | null
  required_assets: string[] | null
  skill_tags: string[] | null
}
export interface ConstraintCheck {
  verdict: 'feasible' | 'needs_adaptation' | 'blocked'
  violated_rules: { rule: string; detail: string }[]
  low_confidence: boolean
}
export interface Paper {
  id: string
  title: string
  authors_year: string
  abstract: string
  facets: { problem_rq: string; method: string; evaluation: string; limitation: string }
}
export interface ResearchNode {
  id: string
  type: keyof typeof typeLabels
  status: 'active' | 'abandoned_epistemic' | 'blocked_by_constraint'
  source_origin: keyof typeof originLabels
  temporal_index: number
  position: { x: number; y: number }
  title: string
  summary: string
  facets: Record<FacetKey, string>
  abandon_reason: string | null
  resource_estimate?: Partial<ResourceEstimate> | null
}
export interface Transition {
  id: string
  source_ids: string[]
  target_id: string
  temporal_index: number
  trigger_type: keyof typeof triggerLabels
  changed_facet: FacetKey | 'none'
  reasoning: string
}
export interface Workspace {
  schema_version: 2
  constraint_presets: { rich: ResearcherConstraints; tight: ResearcherConstraints }
  next_temporal_index: number
  researcher_constraints: ResearcherConstraints
  papers: Paper[]
  nodes: ResearchNode[]
  edges: Transition[]
}
export interface Suggestion {
  target_facet: FacetKey
  checker: ConstraintCheck
  feasibility_source: 'checker' | 'llm_fallback'
  resource_estimate?: Partial<ResourceEstimate> | null
  feasibility_status: 'feasible' | 'needs_adaptation' | 'blocked_by_constraint'
  trigger_type: 'evidence' | 'constraint_adaptation'
  suggestion: string
  constraint_rationale: string
  referenced_paper_ids: string[]
}
export interface SuggestionResult {
  constraint_diagnosis: string
  suggestions: Suggestion[]
}
