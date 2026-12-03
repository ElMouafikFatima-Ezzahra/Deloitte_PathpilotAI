import { useState } from 'react'
import type { ReactNode } from 'react'
import {
  Activity, Check, ChevronRight, CircleAlert, Database, FileText, FlaskConical, Layers3, Network, ScanLine,
} from 'lucide-react'
import type { ExecutionEvent, Run } from './models'
import { dateLabel, readable, runName } from './models'

export const agents = [
  { key: 'orchestrator', name: 'Orchestrator', description: 'Routes investigative work', icon: Network },
  { key: 'data_context', name: 'Data & Context', description: 'Retrieves Salesforce context', icon: Database },
  { key: 'technical', name: 'Technical Investigation', description: 'Runs Playwright checks', icon: ScanLine },
  { key: 'resolution', name: 'Resolution & Automation', description: 'Prepares reports and actions', icon: FileText },
]

export function Brand({ collapsed = false, light = false }: { collapsed?: boolean; light?: boolean }) {
  const [missing, setMissing] = useState<string[]>([])
  const image = collapsed ? 'icon' : light ? 'logo-light' : 'logo-dark'
  return (
    <span className={`brand ${collapsed ? 'brand-collapsed' : ''}`}>
      {missing.includes(image) ? <span aria-label="PathPilot AI">{collapsed ? 'PP' : <>PathPilot <b>AI</b></>}</span> :
        <img src={`/assets/brand/${image}.png`} alt="PathPilot AI" onError={() => setMissing((list) => [...list, image])} />}
    </span>
  )
}

export function Badge({ tone = 'neutral', children }: { tone?: string; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

export function RunStatus({ run }: { run: Run }) {
  if (run.status === 'failed') return <Badge tone="danger">Failed</Badge>
  if (run.status === 'queued') return <Badge>Queued</Badge>
  if (run.status === 'running') return <Badge tone="success"><i />In progress</Badge>
  if (run.detail.outcome === 'confirmed') return <Badge tone="success">Confirmed defect</Badge>
  if (run.detail.outcome === 'inconclusive') return <Badge tone="warning">Inconclusive</Badge>
  if (run.detail.outcome === 'not_reproduced') return <Badge tone="info">Not reproduced</Badge>
  return <Badge>Completed</Badge>
}

export function Feedback({ children }: { children: ReactNode }) {
  return <div className="feedback" role="status"><CircleAlert size={18} /> <span>{children}</span></div>
}

export function Empty({ title, children, kind = 'runs' }: { title: string; children?: ReactNode; kind?: 'runs' | 'activity' | 'simulation' }) {
  const Icon = kind === 'activity' ? Activity : kind === 'simulation' ? FlaskConical : Layers3
  return <div className="empty"><span className="empty-icon"><Icon size={20} /></span><strong>{title}</strong>{children}</div>
}

export function Loading({ title }: { title: string }) {
  return <div className="empty" role="status"><span className="loading-brand"><Brand collapsed /></span><strong>{title}</strong></div>
}

export function AgentGrid({ events, running, showStatus = true }: { events: ExecutionEvent[]; running: boolean; showStatus?: boolean }) {
  const latestExecution = [...events].reverse().find((item) =>
    ['worker_started', 'worker_completed', 'orchestrator_decision', 'validation_completed'].includes(item.event_type))
  return <div className="agent-grid">{agents.map(({ key, name, description, icon: Icon }) => {
    const active = running && latestExecution?.agent_name === key && latestExecution.event_type === 'worker_started'
    const started = events.some((item) => item.agent_name === key && item.event_type === 'worker_started')
    const done = events.some((item) => item.agent_name === key && ['worker_completed', 'investigation_completed'].includes(item.event_type))
    const label = active ? 'Active' : done ? 'Completed' : started ? 'Ran' : 'Idle'
    return <article className={`agent-card ${active ? 'agent-active' : ''}`} key={key}>
      <span className="agent-icon"><Icon size={19} /></span>
      <div><h3>{name}</h3><p>{description}</p></div>
      {showStatus && <Badge tone={active || done ? 'success' : 'neutral'}>{active ? <i /> : done ? <Check size={12} /> : null}{label}</Badge>}
    </article>
  })}</div>
}

export function RunList({ runs, open, emptyAction, emptyTitle = 'No investigations yet',
  emptyDescription = 'Salesforce anomaly events will appear here.' }: {
  runs: Run[]; open: (id: string) => void; emptyAction?: ReactNode; emptyTitle?: string; emptyDescription?: string
}) {
  if (!runs.length) return <Empty title={emptyTitle}><p>{emptyDescription}</p>{emptyAction}</Empty>
  return <div className="run-list">{runs.map((run) => <button type="button" className="run-row" key={run.id} onClick={() => open(run.id)}>
    <span className="run-icon"><Activity size={17} /></span>
    <span><strong>{runName(run)}</strong><small>{run.anomaly.metric_name}</small></span>
    <span className="row-date">{dateLabel(run.created_at)}</span>
    <RunStatus run={run} /><ChevronRight size={16} />
  </button>)}</div>
}

export function Timeline({ events, state }: { events: ExecutionEvent[]; state: 'connecting' | 'live' | 'reconnecting' }) {
  if (!events.length) return <Empty kind="activity" title={state === 'reconnecting' ? 'Reconnecting to event stream' : 'Connecting to investigation events'} />
  return <ol className="timeline">{[...events].reverse().map((event) => {
    const agent = agents.find(({ key }) => key === event.agent_name)
    return <li key={event.id}>
      <span className="timeline-node" aria-hidden="true" />
      <div><strong>{event.summary}</strong><small>{agent?.name ?? 'System'} · {readable(event.event_type)}</small></div>
      {event.payload.result && <Badge tone={event.payload.result === 'passed' || event.payload.result === 'succeeded' ? 'success' : 'warning'}>{readable(event.payload.result)}</Badge>}
      <time dateTime={event.timestamp}>{new Date(event.timestamp).toLocaleTimeString()}</time>
    </li>
  })}</ol>
}
