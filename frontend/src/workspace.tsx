import { useEffect, useState } from 'react'
import { AlertTriangle, Camera, CheckCircle2, Clock3, FileText, FlaskConical, Images, Play, Radio, ShieldCheck, X } from 'lucide-react'
import { AgentGrid, Badge, Brand, Empty, Feedback, Loading, RunStatus, Timeline } from './components'
import { api, dateLabel, errorMessage, readable, runName, salesforceSource } from './models'
import type { Action, Evidence, ExecutionEvent, Integrations, Run, Scenario } from './models'

export type Tab = 'activity' | 'recordings' | 'evidence' | 'report' | 'approvals'
const tabs: Array<{ id: Tab; label: string }> = [
  { id: 'activity', label: 'Agent activity' }, { id: 'recordings', label: 'Recordings' },
  { id: 'evidence', label: 'Evidence' },
  { id: 'report', label: 'Report' }, { id: 'approvals', label: 'Approvals' },
]

function useRun(id: string, onUpdate: () => void) {
  const [run, setRun] = useState<Run | null>(null)
  const [evidence, setEvidence] = useState<Evidence[]>([])
  const [events, setEvents] = useState<ExecutionEvent[]>([])
  const [connection, setConnection] = useState<'connecting' | 'live' | 'reconnecting'>('connecting')
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    let refreshTimer: ReturnType<typeof setTimeout> | undefined
    const refresh = () => {
      Promise.all([api<Run>(`/investigations/${id}`), api<Evidence[]>(`/investigations/${id}/evidence`)])
        .then(([current, records]) => {
          if (alive) { setRun(current); setEvidence(records); setError('') }
        }).catch((reason) => { if (alive) setError(errorMessage(reason)) })
    }
    refresh()
    const stream = new EventSource(`/api/v1/investigations/${id}/events`)
    stream.onopen = () => setConnection('live')
    stream.onerror = () => setConnection('reconnecting')
    stream.onmessage = ({ data }) => {
      const item = JSON.parse(data) as ExecutionEvent
      setEvents((previous) => previous.some(({ id }) => id === item.id) ? previous : [...previous, item])
      clearTimeout(refreshTimer)
      refreshTimer = setTimeout(() => { refresh(); onUpdate() }, 120)
    }
    return () => { alive = false; clearTimeout(refreshTimer); stream.close() }
  }, [id, onUpdate])
  return { run, evidence, events, connection, error, setRun }
}

const evidenceLabel = (kind: string) => kind === 'video' ? 'Video recording' : readable(kind)
const artifactUrl = (item: Evidence) => `/api/v1/artifacts/${item.id}`

function RecordingsPanel({ records, running }: { records: Evidence[]; running: boolean }) {
  if (!records.length) return <Empty title={running ? 'Waiting for the first recording' : 'No recordings saved for this investigation'}>
    <p>{running ? 'Each video appears here when its browser test finishes.' : 'Start a new investigation to capture browser video.'}</p>
  </Empty>
  return <section className="panel section">
    <div className="section-heading"><h2>Browser recordings</h2><Badge>{records.length} {records.length === 1 ? 'recording' : 'recordings'}</Badge></div>
    <div className="recording-grid">{records.map((item) => <article className="evidence-card" key={item.id}>
      <video src={artifactUrl(item)} aria-label={`${item.profile} recording, test ${item.test_id}`}
        controls playsInline preload="none" />
      <div className="evidence-body">
        <strong>{item.scenario ?? item.profile}</strong><code>Test {item.test_id}</code>
        <a className="text-link" href={artifactUrl(item)} download={`pathpilot-${item.test_id}.webm`}>Download recording</a>
      </div>
    </article>)}</div>
  </section>
}

function EvidencePanel({ records, selected }: { records: Evidence[]; selected?: string }) {
  const [preview, setPreview] = useState<Evidence | null>(null)
  const [filter, setFilter] = useState('all')
  const kinds = [...new Set(records.map(({ kind }) => kind))]
  const ordered = [...records.filter(({ kind }) => kind === 'video'), ...records.filter(({ kind }) => kind !== 'video')]
  const screenshots = new Map(records.filter(({ kind }) => kind === 'screenshot').map((item) => [item.test_id, item]))
  useEffect(() => {
    if (!selected) return
    const item = records.find(({ id }) => id === selected)
    if (item?.artifact) setPreview(item)
    const element = document.getElementById(`evidence-${selected}`)
    element?.scrollIntoView({ block: 'nearest' })
    element?.focus({ preventScroll: true })
  }, [records, selected])

  if (!records.length) return <Empty title="No evidence collected yet"><p>Browser results appear here as they are recorded.</p></Empty>
  return <div className="evidence-panel">
    <label className="field">Evidence type
      <select value={filter} onChange={({ target }) => setFilter(target.value)}>
        <option value="all">All types</option>{kinds.map((kind) => <option key={kind} value={kind}>{evidenceLabel(kind)}</option>)}
      </select>
    </label>
    <div className="evidence-grid">{ordered.filter(({ kind }) => filter === 'all' || kind === filter).map((item) => {
      const isVideo = item.kind === 'video'
      const thumbnail = isVideo ? screenshots.get(item.test_id) : item
      return <article className={`evidence-card ${selected === item.id ? 'evidence-highlight' : ''}`} key={item.id} id={`evidence-${item.id}`} tabIndex={-1}>
        {item.artifact && <button className="evidence-thumb" type="button" onClick={() => setPreview(item)}
          aria-label={isVideo ? `Watch ${item.profile} recording` : `Preview ${item.profile} screenshot`}>
          {thumbnail?.artifact && <img loading="lazy" src={artifactUrl(thumbnail)} alt={isVideo ? '' : `Playwright screenshot from ${item.profile}`} />}
          {isVideo ? <span><Play size={15} /> Watch recording</span> : <span><Camera size={15} /> View screenshot</span>}
        </button>}
        <div className="evidence-body">
          <div className="evidence-top"><Badge>{evidenceLabel(item.kind)}</Badge><small>{item.profile}</small></div>
          <strong>{item.observed}</strong><p>Expected: {item.expected}</p><code>Test {item.test_id}</code><code>Evidence {item.id}</code>
        </div>
      </article>})}</div>
    {preview && <dialog className="image-dialog" aria-labelledby="evidence-preview-title" ref={(node) => { if (node && !node.open) node.showModal() }} onClose={() => setPreview(null)}>
      <div className="dialog-title">
        <strong id="evidence-preview-title">{preview.profile} {preview.kind === 'video' ? 'recording' : 'screenshot'}</strong>
        <button className="icon-button" aria-label={preview.kind === 'video' ? 'Close recording' : 'Close screenshot'} onClick={() => setPreview(null)}><X size={18} /></button>
      </div>
      {preview.kind === 'video' ? <>
        <video key={preview.id} src={artifactUrl(preview)} aria-label={`Playwright recording from ${preview.profile}`}
          controls playsInline preload="metadata" />
        <div className="dialog-footer"><small>Test {preview.test_id}</small>
          <a className="text-link" href={artifactUrl(preview)} download={`pathpilot-${preview.test_id}.webm`}>Download recording</a>
        </div>
      </> : <img src={artifactUrl(preview)} alt={preview.observed} />}
    </dialog>}
  </div>
}

function ReportPanel({ run, evidenceLink }: { run: Run; evidenceLink: (id: string) => void }) {
  const report = run.detail.report
  if (!report) return <Empty title="Report pending"><p>Reports appear after the evidence has been evaluated.</p></Empty>
  return <article className="report">
    <div className="report-header"><div><Brand light /><h2>{runName(run)}</h2><p>Investigation report · {dateLabel(run.created_at)}</p></div><RunStatus run={run} /></div>
    <h3>Executive summary</h3><p>{report.executive_summary}</p>
    <h3>Business observation</h3><p>{run.anomaly.metric_name} changed from {run.anomaly.baseline_value}% to {run.anomaly.observed_value}%.
      These are synthetic demonstration observations stored in Salesforce. Browser comparisons establish reproducible technical behavior, while commercial causality remains unverified.</p>
    {run.anomaly.affected_step?.toLowerCase() === 'checkout' && <>
      <h3>Investigation method and reproduction</h3><p>Independent browser contexts opened the campaign catalog, added a product, entered checkout, selected the inputs shown in the comparison table, and submitted Place order. Screenshots, recordings and HTTP responses document each outcome.</p>
      <h3>Validation after correction</h3><p>Repeat every controlled checkout condition and confirm order completion, successful API responses, and no regression in the independent promotion and loyalty controls.</p>
    </>}
    <h3>Probable technical cause</h3><p>{report.probable_cause}</p>
    <h3>Technical findings</h3>
    {report.findings.length ? <ul className="findings">{report.findings.map((finding, index) => <li key={index}>{finding.summary}
      <div>{finding.evidence_ids.map((id) => <button title={id} key={id} className="evidence-link" onClick={() => evidenceLink(id)}>Evidence {id.slice(0, 8)}</button>)}</div>
    </li>)}</ul> : <p>No specific technical findings were recorded.</p>}
    <h3>Recommended next steps</h3><ul>{report.remediation.map((item, index) => <li key={index}>{item}</li>)}</ul>
    <h3>Limitations</h3><ul>{report.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
  </article>
}

function ActionsPanel({ run, integration, decide }: {
  run: Run; integration: Integrations | null
  decide: (action: Action, decision: 'approve' | 'reject', token: string, destination?: string) => Promise<void>
}) {
  const [token, setToken] = useState('')
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  const actions = run.detail.actions ?? []
  if (!actions.length) return <Empty title="No actions awaiting review"><p>Proposed Jira tickets and notifications appear here.</p></Empty>
  async function submit(action: Action, decision: 'approve' | 'reject', destination?: string) {
    setPending(action.id)
    setError('')
    try { await decide(action, decision, token, destination) } catch (reason) { setError(errorMessage(reason)) }
    finally { setPending('') }
  }
  return <div className="actions-panel">
    <p className="helper"><ShieldCheck size={17} />
      {integration?.workflow?.mode === 'live' ? 'Review each destination and message before approving delivery.' : 'Approved actions are recorded as simulations.'}
    </p>
    {integration?.approval_token_required && <label className="field">Reviewer token
      <input type="password" value={token} onChange={({ target }) => setToken(target.value)} />
    </label>}
    {error && <Feedback>{error}</Feedback>}
    {actions.map((action) => {
      const live = integration?.workflow?.mode === 'live' && action.id !== 'notification'
      const destination = integration?.workflow?.targets[action.id]
      return <article className="action-card" key={action.id}>
      <div className="section-heading"><h3>{action.title}</h3><Badge tone={action.status === 'pending' ? 'warning' : 'neutral'}>{readable(action.status)}</Badge></div>
      {(action.destination || (live && action.status === 'pending')) &&
        <p><small>{action.destination || destination || 'Delivery channel unconfigured'}</small></p>}
      {action.subject && <strong>{action.subject}</strong>}
      <p className="action-body">{action.body}</p>
      {action.error && <Feedback>{action.error}</Feedback>}
      {action.receipt && <small>{action.status === 'simulated' ? 'Simulation receipt ' : 'Delivery receipt '}
        {action.receipt_url ? <a className="text-link" href={action.receipt_url} target="_blank" rel="noreferrer">{action.receipt}</a> : action.receipt}
      </small>}
      {action.status === 'pending' && <div className="action-buttons">
        <button className="button secondary" disabled={!!pending} onClick={() => void submit(action, 'reject')}>Reject</button>
        <button className="button primary" disabled={!!pending || !integration || (live && !destination)}
          onClick={() => void submit(action, 'approve', live ? destination ?? undefined : undefined)}>
          {live ? (action.id === 'jira' ? 'Approve and create' : 'Approve and send') : 'Approve simulation'}
        </button>
      </div>}
    </article>})}
  </div>
}

export function Workspace({ id, integration, tab, setTab, onUpdate }: {
  id: string; integration: Integrations | null; tab: Tab; setTab: (tab: Tab) => void; onUpdate: () => void
}) {
  const { run, evidence, events, connection, error, setRun } = useRun(id, onUpdate)
  const [selectedEvidence, setSelectedEvidence] = useState<string>()
  if (!run) return error ? <Feedback>{error}</Feedback> : <Loading title="Loading investigation" />
  const milestones = new Set(events.flatMap(({ payload }) => payload.milestone ? [payload.milestone] : []))
  const recordings = evidence.filter(({ kind }) => kind === 'video')
  const context = run.detail.context
  const withPercent = run.anomaly.metric_name.toLowerCase().includes('abandonment')
  const metric = (value: number) => `${value}${withPercent ? '%' : ''}`
  async function decide(action: Action, decision: 'approve' | 'reject', token: string, destination?: string) {
    const result = await api<Action>(`/investigations/${id}/${decision}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Approval-Token': token },
      body: JSON.stringify({ action_id: action.id, destination }),
    })
    setRun((previous) => previous && ({
      ...previous, detail: { ...previous.detail, actions: previous.detail.actions?.map((item) => item.id === result.id ? result : item) },
    }))
    onUpdate()
  }
  return <>
    <header className="page-heading detail-heading">
      <div><div className="eyebrow"><Radio size={14} /> {salesforceSource(run.anomaly.source)}</div>
        <h1>{runName(run)}</h1><p>{run.anomaly.metric_name} · {dateLabel(run.created_at)}</p></div>
      <RunStatus run={run} />
    </header>
    {(error || run.detail.error) && <Feedback>{error || run.detail.error}</Feedback>}
    {run.detail.trace_id && <p className="helper"><small>Langfuse trace {integration?.langfuse?.project_url
      ? <a className="text-link" href={`${integration.langfuse.project_url}/traces/${run.detail.trace_id}`}
        target="_blank" rel="noreferrer">{run.detail.trace_id}</a>
      : <code>{run.detail.trace_id}</code>}</small></p>}
    <div className="detail-metrics">
      <div><small>Observed metric</small><strong>{metric(run.anomaly.observed_value)}</strong></div>
      <div><small>Baseline</small><strong>{metric(run.anomaly.baseline_value)}</strong></div>
      <div><small>Affected segment</small><strong>{run.anomaly.affected_segment ?? 'Unavailable'}</strong></div>
      <div><small>Journey step</small><strong>{run.anomaly.affected_step ?? 'Unavailable'}</strong></div>
    </div>
    <section className="panel section">
      <div className="section-heading"><h2>Salesforce provenance</h2></div>
      <dl className="salesforce-details">
        <div><dt>Campaign ID</dt><dd>{context?.campaign_url
          ? <a className="text-link" href={context.campaign_url} target="_blank" rel="noreferrer">{run.anomaly.campaign_id}</a>
          : run.anomaly.campaign_id}</dd></div>
        <div><dt>Anomaly source</dt><dd>{run.anomaly.source_record_url
          ? <a className="text-link" href={run.anomaly.source_record_url} target="_blank" rel="noreferrer">{salesforceSource(run.anomaly.source)}</a>
          : salesforceSource(run.anomaly.source)}</dd></div>
        <div><dt>Metric source</dt><dd>{context?.metrics_source ??
          (run.anomaly.source === 'mock_salesforce' ? 'Salesforce Mock' : 'Awaiting campaign retrieval')}</dd></div>
        {context?.history_source && <div><dt>Metric history source</dt><dd>{context.history_source}</dd></div>}
        {context?.retrieved_at && <div><dt>Retrieved</dt><dd>{dateLabel(context.retrieved_at)}</dd></div>}
      </dl>
      {context?.provenance.length ? <ul className="salesforce-provenance">{context.provenance.map((item) => <li key={item}>{item}</li>)}</ul> : null}
      {context?.missing.map((item) => <p className="helper" key={item}>{item}</p>)}
    </section>
    {evidence.some(item => item.scenario) && <section className="panel section">
      <h2>Controlled checkout comparison</h2><p>Synthetic Salesforce observations. Change +{run.anomaly.observed_value - run.anomaly.baseline_value} percentage points</p>
      <table className="checkout-comparison"><thead><tr><th>Test</th><th>Promo</th><th>Loyalty</th><th>Observed result</th><th>Duration</th></tr></thead>
      <tbody>{evidence.filter(item => item.kind === 'assertion' && item.scenario).map(item =>
        <tr key={item.id}><td>{item.scenario}</td><td>{item.promo ? 'WINTER20' : 'No'}</td><td>{item.loyalty ? 'Yes' : 'No'}</td>
        <td><Badge tone={item.passed ? 'success' : 'warning'}>{item.passed ? 'Order confirmed' : 'Checkout failed'}</Badge></td><td>{((item.duration_ms ?? 0) / 1000).toFixed(1)}s</td></tr>)}</tbody></table>
    </section>}
    <div className="tabs" role="group" aria-label="Investigation views">{tabs.map(({ id: target, label }) =>
      <button key={target} type="button" aria-pressed={tab === target} className={tab === target ? 'selected' : ''} onClick={() => { setSelectedEvidence(undefined); setTab(target) }}>{label}</button>)}</div>
    {tab === 'activity' && <>
      <section className="panel section">
        <div className="section-heading"><div><h2>Agent execution</h2><p>{milestones.size} of 4 investigation milestones recorded</p></div>
          {recordings.length > 0 && <button className="button secondary" onClick={() => setTab('recordings')}><Play size={16} /> Test recordings</button>}
          {run.status === 'running' && <Badge tone={connection === 'live' ? 'success' : 'warning'}>{connection === 'live' && <i />}{readable(connection)}</Badge>}
        </div>
        <progress max={4} value={milestones.size} aria-label="Recorded investigation milestones" />
        <AgentGrid events={events} running={run.status === 'running'} />
      </section>
      {(run.detail.hypotheses?.length || run.detail.context_summary) && <section className="panel section hypotheses">
        {run.detail.context_summary && <><h2>Campaign context</h2><p>{run.detail.context_summary}</p></>}
        {run.detail.hypotheses?.length ? <><h2>Root cause hypotheses</h2>{run.detail.hypotheses.map((hypothesis, index) => <article key={index}>
          <div className="section-heading"><strong>{hypothesis.title}</strong><Badge>{Math.round(hypothesis.confidence * 100)}% initial confidence</Badge></div>
          <p>{hypothesis.rationale}</p>
        </article>)}</> : null}
      </section>}
      <section className="panel section"><div className="section-heading"><h2>Execution timeline</h2><Badge>{events.length} events</Badge></div>
        <Timeline events={events} state={connection} />
      </section>
    </>}
    {tab === 'recordings' && <RecordingsPanel records={recordings} running={run.status === 'queued' || run.status === 'running'} />}
    {tab === 'evidence' && <EvidencePanel records={evidence} selected={selectedEvidence} />}
    {tab === 'report' && <ReportPanel run={run} evidenceLink={(id) => { setSelectedEvidence(id); setTab('evidence') }} />}
    {tab === 'approvals' && <ActionsPanel run={run} integration={integration} decide={decide} />}
  </>
}

export function Simulator({ integration, open, scenarios, error }: {
  integration: Integrations | null; open: (id: string) => void; scenarios: Scenario[]; error: string
}) {
  const [pending, setPending] = useState('')
  const [submitError, setSubmitError] = useState('')
  async function emit(key: string) {
    setPending(key)
    setSubmitError('')
    try {
      const result = await api<{ investigation_id: string }>(`/simulation/scenarios/${key}`, { method: 'POST' })
      open(result.investigation_id)
    } catch (reason) { setSubmitError(errorMessage(reason)) }
    finally { setPending('') }
  }
  return <>
    <header className="page-heading"><div><div className="eyebrow"><FlaskConical size={15} /> Demo environment</div>
      <h1>Scenario simulator</h1><p>Send a synthetic anomaly through the Salesforce webhook to start an investigation.</p></div></header>
    {integration?.demo_url && <a className="button secondary demo-link" href={integration.demo_url} target="_blank" rel="noreferrer">Open campaign test site</a>}
    {(error || submitError) && <Feedback>{error || submitError}</Feedback>}
    {integration && !integration.simulator_enabled && <Feedback>Switch Salesforce to Mock mode to access the simulator.</Feedback>}
    {integration?.simulator_enabled && !integration.reasoning_configured && <Feedback>Configure OPENAI_API_KEY before launching a scenario.</Feedback>}
    <div className="scenario-grid">{scenarios.map((scenario) => <article className="panel section scenario-card" key={scenario.key}>
      <span className="agent-icon"><FlaskConical size={20} /></span><h2>{scenario.name}</h2><p>{scenario.description}</p>
      <span className="scenario-segment">{scenario.segment}</span>
      <button className="button primary" disabled={!!pending || !integration?.reasoning_configured} onClick={() => void emit(scenario.key)}>
        {pending === scenario.key ? 'Sending event…' : 'Emit anomaly'}
      </button>
    </article>)}</div>
  </>
}

export const overviewMetrics = [
  { label: 'Total investigations', icon: FileText, value: (runs: Run[]) => runs.length, tone: 'green' },
  { label: 'In progress', icon: Clock3, value: (runs: Run[]) => runs.filter((run) => run.status === 'running').length, tone: 'blue' },
  { label: 'Confirmed defects', icon: CheckCircle2, value: (runs: Run[]) => runs.filter((run) => run.status === 'completed' && run.detail.outcome === 'confirmed').length, tone: 'lime' },
  { label: 'Inconclusive', icon: AlertTriangle, value: (runs: Run[]) => runs.filter((run) => run.status === 'completed' && run.detail.outcome === 'inconclusive').length, tone: 'amber' },
]

export const collectionIcons = { evidence: Images, report: FileText, approvals: ShieldCheck }
