import { useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, Aperture, ChevronRight, CircleHelp, Cloud, FileText, FlaskConical, Images, LayoutGrid,
  ListChecks, Menu, Network, PanelLeftClose, PanelLeftOpen, Radio, ShieldCheck, Workflow,
} from 'lucide-react'
import './styles.css'
import { AgentGrid, Badge, Brand, Feedback, Loading, RunList } from './components'
import { api, dateLabel, errorMessage, readable, salesforceSource } from './models'
import type { Integrations, Run, Scenario } from './models'
import { overviewMetrics, Simulator, Workspace } from './workspace'
import type { Tab } from './workspace'

const navigation = [
  { id: 'overview', label: 'Overview', icon: LayoutGrid },
  { id: 'investigations', label: 'Investigations', icon: Activity },
  { id: 'evidence', label: 'Evidence explorer', icon: Images },
  { id: 'reports', label: 'Reports', icon: FileText },
  { id: 'approvals', label: 'Approvals', icon: ShieldCheck },
  { id: 'simulator', label: 'Scenario simulator', icon: FlaskConical },
] as const
type Section = typeof navigation[number]['id']

function readLocation(): { section: Section; id?: string; tab: Tab } {
  const [name, id, selected] = window.location.hash.replace(/^#\/?/, '').split('/')
  const section = navigation.find((item) => item.id === name)?.id ?? 'overview'
  const tab = (['activity', 'recordings', 'evidence', 'report', 'approvals'] as Tab[]).find((value) => value === selected) ?? 'activity'
  return { section, id: section === 'investigations' && id ? id : undefined, tab }
}

function IntegrationStatus({ integration }: { integration: Integrations | null }) {
  const salesforce = integration?.salesforce
  return <div className="integration-status">
    <span className="section-kicker">INTEGRATIONS</span>
    <div className="integration-info">
      <span className="integration-icon"><Cloud size={19} /></span>
      <div><strong>Salesforce</strong><small><i className={salesforce?.state === 'connected' ? 'online' : ''} />{salesforce ? salesforce.state === 'connected' ? 'Connected' : 'Unavailable' : 'Status unavailable'}</small></div>
      {salesforce && <span className="mode" title={salesforce.message ?? undefined}>{salesforce.mode === 'mock' ? 'Mock' : 'Live'}</span>}
    </div>
  </div>
}

function SalesforceDetails({ salesforce }: { salesforce: Integrations['salesforce'] }) {
  const live = salesforce.mode === 'live'
  const crm = salesforce.state === 'connected'
    ? (live ? 'Salesforce CRM — Live' : 'Mock provider connected') : 'Salesforce source unavailable'
  const items = [
    ['CRM', crm],
    ['OAuth', live ? readable(salesforce.oauth ?? 'unavailable') : 'Mock mode'],
    ['Data 360', salesforce.data360 === 'connected' ? 'Data 360 — Live' : readable(salesforce.data360 ?? 'not_configured')],
    ['Anomaly trigger', readable(salesforce.trigger === 'both' ? 'webhook and polling' : salesforce.trigger ?? 'unavailable')],
    ['Last successful API request', salesforce.last_api_at ? dateLabel(salesforce.last_api_at) : '—'],
    ['Last received event', salesforce.last_event
      ? `${salesforceSource(salesforce.last_event.source)} · ${dateLabel(salesforce.last_event.created_at)}` : '—'],
    ...(live ? [
      ['Webhook authentication', salesforce.webhook_configured ? 'Configured' : 'Inactive'],
      ['Polling', salesforce.polling_state ? readable(salesforce.polling_state) : 'Inactive'],
      ['Campaign mappings', String(salesforce.configured_mappings ?? 0)],
    ] : []),
  ]
  return <section className="panel section">
    <div className="section-heading"><h2>Salesforce integration</h2><Cloud size={18} /></div>
    <dl className="salesforce-details">{items.map(([label, value]) =>
      <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {[salesforce.message, salesforce.data360_message, salesforce.polling_message].map((message, index) =>
      message ? <Feedback key={index}>{message}</Feedback> : null)}
  </section>
}

function Overview({ runs, loaded, integration, open }: {
  runs: Run[]; loaded: boolean; integration: Integrations | null; open: (id: string) => void
}) {
  return <>
    <header className="page-heading"><div><h1>Investigation overview</h1>
      <p>Monitor Salesforce anomalies, agent execution, and technical findings.</p></div>
      {integration?.simulator_enabled && <a href="#/simulator" className="button primary"><FlaskConical size={17} /> Run simulation</a>}
    </header>
    <section className="hero">
      <div className="hero-content"><span className="hero-label"><span /> INVESTIGATION CONTROL CENTER</span>
        <h2>Agentic Customer<br className="hero-break" /> Journey Investigation.</h2>
        <p>Trace Salesforce anomaly signals to browser evidence and actionable reports.</p>
      </div>
      <div className="architecture" aria-hidden="true">
        <div className="architecture-grid" />
        <div className="architecture-source"><Radio size={18} /></div>
        <span className="architecture-entry" />
        <div className="architecture-hub"><Network size={27} /></div>
        <span className="architecture-trunk" />
        <div className="architecture-workers">
          {[Cloud, Aperture, ListChecks].map((Icon, i) => <span key={i}><Icon size={17} /></span>)}
        </div>
      </div>
    </section>
    <section aria-label="Investigation metrics" className="metric-grid">{overviewMetrics.map(({ label, icon: Icon, value, tone }) =>
      <article className="metric-card" key={label}><span className={`metric-icon metric-${tone}`}><Icon size={18} /></span>
        <span className="metric-label">{label}</span><strong>{loaded ? value(runs) : '—'}</strong></article>)}</section>
    {integration && <SalesforceDetails salesforce={integration.salesforce} />}
    <div className="overview-grid">
      <section className="panel"><div className="section panel-header section-heading">
        <div><h2>Recent investigations</h2><p>Latest Salesforce anomaly events</p></div>
        <a className="text-link" href="#/investigations">View all <ChevronRight size={16} /></a>
      </div>
      {loaded ? <RunList runs={runs.slice(0, 5)} open={open} emptyAction={integration?.simulator_enabled &&
        <a className="button secondary" href="#/simulator"><FlaskConical size={15} /> Open simulator</a>} /> :
        <Loading title="Waiting for investigation data" />}
      </section>
      <section className="panel section overview-agents"><div className="section-heading">
        <div><h2>Agent roles</h2><p>Execution status appears inside each investigation.</p></div><Workflow size={19} />
      </div><AgentGrid events={[]} running={false} showStatus={false} /></section>
    </div>
  </>
}

const collection = {
  investigations: { title: 'Investigations', description: 'Review incoming Salesforce anomalies and investigation outcomes.', tab: 'activity',
    empty: 'No investigations yet', next: 'Salesforce anomaly events will appear here.' },
  evidence: { title: 'Evidence explorer', description: 'Select an investigation to inspect browser results and screenshots.', tab: 'evidence',
    empty: 'No investigations to inspect', next: 'Browser evidence becomes available during an investigation.' },
  reports: { title: 'Investigation reports', description: 'Review evidence-linked technical findings and recommendations.', tab: 'report',
    empty: 'No reports available', next: 'Reports appear after an investigation evaluates its evidence.' },
  approvals: { title: 'Approvals', description: 'Review proposed workflow actions and their approval history.', tab: 'approvals',
    empty: 'No actions to review', next: 'Proposed Jira tickets and notifications appear here.' },
} as const

function App() {
  const [location, setLocation] = useState(readLocation)
  const [runs, setRuns] = useState<Run[]>([])
  const [loaded, setLoaded] = useState(false)
  const [integration, setIntegration] = useState<Integrations | null>(null)
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [error, setError] = useState('')
  const [scenarioError, setScenarioError] = useState('')
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const refreshRuns = useCallback(() => {
    api<Run[]>('/investigations').then((result) => { setRuns(result); setLoaded(true); setError('') })
      .catch((reason) => setError(errorMessage(reason)))
  }, [])
  useEffect(() => {
    const handleLocation = () => { setLocation(readLocation()); setMobileOpen(false) }
    window.addEventListener('hashchange', handleLocation)
    const refreshIntegration = () => api<Integrations>('/integrations').then(setIntegration).catch(() => setIntegration(null))
    refreshRuns(); void refreshIntegration()
    const interval = setInterval(() => { refreshRuns(); void refreshIntegration() }, 10000)
    return () => { clearInterval(interval); window.removeEventListener('hashchange', handleLocation) }
  }, [refreshRuns])
  useEffect(() => {
    if (location.section === 'simulator' && integration?.simulator_enabled) {
      api<Scenario[]>('/simulation/scenarios').then((items) => { setScenarios(items); setScenarioError('') })
        .catch((reason) => setScenarioError(errorMessage(reason)))
    }
  }, [location.section, integration?.simulator_enabled, integration?.salesforce.state])
  const open = (id: string, tab: Tab = 'activity') => {
    window.location.hash = `/investigations/${id}/${tab}`
    refreshRuns()
  }
  const group = location.section in collection ? collection[location.section as keyof typeof collection] : null
  const visibleRuns = location.section === 'reports' ? runs.filter((run) => run.detail.report)
    : location.section === 'approvals' ? runs.filter((run) => run.detail.actions?.length) : runs
  const CollapseIcon = collapsed ? PanelLeftOpen : PanelLeftClose
  return <div className={`shell ${collapsed ? 'shell-collapsed' : ''} ${mobileOpen ? 'shell-mobile-open' : ''}`}>
    <a href="#main-content" className="skip-link" onClick={(event) => { event.preventDefault(); document.getElementById('main-content')?.focus() }}>Skip to main content</a>
    {mobileOpen && <button className="nav-overlay" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <aside className="sidebar">
      <a className="sidebar-brand" href="#/overview" aria-label="PathPilot AI overview"><Brand collapsed={collapsed} /></a>
      <nav aria-label="Main navigation">
        <span className="section-kicker">WORKSPACE</span>
        {navigation.map(({ id, label, icon: Icon }) => <div key={id}>
          {id === 'simulator' && <span className="section-kicker tools-label">DEMO TOOLS</span>}
          <a className={location.section === id ? 'active' : ''} aria-current={location.section === id ? 'page' : undefined}
            href={`#/${id}`} title={label}><Icon size={18} /><span>{label}</span></a>
        </div>)}
      </nav>
      <div className="sidebar-bottom"><IntegrationStatus integration={integration} />
        <button type="button" className="collapse-button" onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
          <CollapseIcon size={17} /><span>Collapse sidebar</span></button>
      </div>
    </aside>
    <div className="main-shell">
      <div className="topbar">
        <button type="button" className="icon-button mobile-menu" onClick={() => { setCollapsed(false); setMobileOpen(!mobileOpen) }} aria-label="Open navigation" aria-expanded={mobileOpen}><Menu size={20} /></button>
        <a className="mobile-brand" href="#/overview" aria-label="PathPilot AI overview"><Brand collapsed /></a>
        <div className="breadcrumb"><span>Workspace</span><ChevronRight size={15} /><strong>{navigation.find((item) => item.id === location.section)?.label}</strong>
          {location.id && <><ChevronRight size={15} /><strong>Investigation</strong></>}</div>
        <div className="topbar-right">
          {integration && <Badge tone={integration.salesforce.state === 'connected' ? 'success' : 'warning'}>
            <i /> Salesforce {integration.salesforce.mode === 'mock' ? 'Mock' : 'Live'}
          </Badge>}
          <a href="/docs" className="icon-button api-docs" aria-label="API documentation" title="API documentation" target="_blank" rel="noreferrer"><CircleHelp size={20} /></a>
        </div>
      </div>
      <main id="main-content" className="main-content" tabIndex={-1}>
        {error && <Feedback>{error}</Feedback>}
        {location.id ? <Workspace key={location.id} id={location.id} integration={integration} tab={location.tab}
          setTab={(tab) => open(location.id as string, tab)} onUpdate={refreshRuns} />
          : location.section === 'overview' ? <Overview runs={runs} loaded={loaded} integration={integration} open={open} />
          : location.section === 'simulator' ? <Simulator integration={integration} open={open} scenarios={scenarios} error={scenarioError} />
          : group && <>
            <header className="page-heading"><div><h1>{group.title}</h1><p>{group.description}</p></div></header>
            <section className="panel collection-panel">{loaded ? <RunList runs={visibleRuns} open={(id) => open(id, group.tab)}
              emptyTitle={group.empty} emptyDescription={group.next} />
              : <Loading title="Loading investigations" />}</section>
          </>}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
