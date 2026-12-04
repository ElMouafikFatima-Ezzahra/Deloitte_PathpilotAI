export type Scenario = { key: string; name: string; description: string; segment: string }
export type Integrations = {
  salesforce: {
    mode: 'mock' | 'live'; state: 'connected' | 'unavailable'; message: string | null
    oauth?: string; last_api_at?: string | null; data360?: string; data360_message?: string | null
    configured_mappings?: number; trigger?: string; webhook_configured?: boolean
    last_event?: { created_at: string; source: string } | null
    polling_state?: string | null; polling_message?: string | null; last_poll_at?: string | null
  }
  reasoning_configured: boolean
  simulator_enabled: boolean
  approval_token_required: boolean
  demo_url: string | null
  workflow?: { mode: 'mock' | 'live'; targets: Record<string, string | null> }
  langfuse?: { enabled: boolean; configured: boolean; project_url: string | null }
}
export type Status = 'queued' | 'running' | 'completed' | 'failed'
export type Outcome = 'confirmed' | 'not_reproduced' | 'inconclusive'
export type Hypothesis = { title: string; rationale: string; confidence: number }
export type Report = {
  outcome: Outcome
  executive_summary: string
  probable_cause: string
  findings: Array<{ summary: string; evidence_ids: string[] }>
  remediation: string[]
  limitations: string[]
  evidence_ids: string[]
}
export type Action = {
  id: string
  title: string
  body: string
  status: 'pending' | 'rejected' | 'simulated' | 'sending' | 'sent' | 'partially_sent' | 'failed' | 'delivery_unknown'
  subject?: string
  receipt?: string
  receipt_url?: string
  destination?: string
  error?: string
}
export type Run = {
  id: string
  status: Status
  created_at: string
  anomaly: {
    campaign_id: string
    correlation_id: string
    metric_name: string
    observed_value: number
    baseline_value: number
    affected_step: string | null
    affected_segment: string | null
    source: string
    source_record_id?: string | null
    source_record_url?: string | null
  }
  detail: {
    context?: {
      name: string
      campaign_url?: string | null
      retrieved_at?: string | null
      metrics_source?: string | null
      history_source?: string | null
      provenance: string[]
      missing: string[]
      landing: { steps: string[]; landing_url: string } | null
    }
    context_summary?: string
    hypotheses?: Hypothesis[]
    outcome?: Outcome
    report?: Report
    actions?: Action[]
    trace_id?: string
    error?: string
  }
}
export type ExecutionEvent = {
  id: number
  event_type: string
  agent_name: string
  summary: string
  timestamp: string
  payload: { tool?: string; result?: string; milestone?: string; profile?: string }
}
export type Evidence = {
  scenario?: string | null
  promo?: boolean | null
  loyalty?: boolean | null
  duration_ms?: number | null
  id: string
  test_id: string
  kind: string
  profile: string
  expected: string
  observed: string
  passed: boolean | null
  artifact: string | null
  timestamp: string
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1' + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `API request failed (${response.status}).`)
  }
  return response.json() as Promise<T>
}

export const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Request failed.'
export const runName = (run: Run) => run.detail.context?.name ?? run.anomaly.campaign_id
const sourceLabels: Record<string, string> = {
  mock_salesforce: 'Local simulator',
  salesforce_webhook: 'Salesforce webhook',
  salesforce_polling: 'Salesforce polling',
  salesforce_manual: 'Salesforce manual launch',
}
export const salesforceSource = (source: string) => sourceLabels[source] ?? 'Salesforce anomaly'
export const readable = (value: string) => value.replace(/_/g, ' ').replace(/^./, (first) => first.toUpperCase())
export const dateLabel = (value: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
