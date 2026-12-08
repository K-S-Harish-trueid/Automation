import { Link } from 'react-router-dom'
import { FilePlus2 } from 'lucide-react'
import type { Overview as O } from '../types'
import { DemoTag, Empty, PageHead, StatusChip, View, kg, ms, useApi, when } from '../ui'

export function AiServiceList({ services }: { services: O['ai']['services'] }) {
  return (
    <ul className="svc-list">
      {services.map((s) => {
        const state = !s.enabled ? 'off' : s.problem ? 'missing' : s.loaded ? 'loaded' : 'ready'
        const label = { off: 'Switched off', missing: 'Not available', loaded: `Loaded · ${s.device ?? ''}`, ready: 'Ready (loads on first use)' }[state]
        return (
          <li key={s.name}>
            <span className={`dot ${state}`} />
            <div>
              <b>{s.title}</b>
              <div className="mute small">
                {label}
                {s.median_infer_ms !== null && ` · median ${ms(s.median_infer_ms)}`}
              </div>
              {state === 'missing' && <div className="small warn-text">{s.problem}</div>}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

export default function Overview() {
  const q = useApi<O>('/api/overview', 30000)
  return (
    <>
      <PageHead
        title="Overview"
        sub="Today's receiving at a glance. Quantities are what receivers entered; nothing is estimated from photos."
        actions={
          <Link className="btn primary" to="/new">
            <FilePlus2 size={18} /> New delivery
          </Link>
        }
      />
      <View q={q}>
        {(d) => {
          const ob = d.rms_outbox
          return (
            <>
              <div className="kpis">
                <div className="kpi"><span>GRNs today</span><b>{d.today_grns}</b></div>
                <div className="kpi"><span>Accepted today</span><b>{kg(d.today_accepted_kg)}</b></div>
                <div className="kpi"><span>Rejected today</span><b>{kg(d.today_rejected_kg)}</b></div>
                <div className="kpi"><span>Open drafts</span><b>{d.drafts}</b></div>
                <div className="kpi"><span>Open quality issues</span><b>{d.open_quality_issues}</b></div>
                <div className="kpi">
                  <span>RMS outbox</span>
                  <b>{ob.sent ?? 0} sent</b>
                  <small className={(ob.pending || ob.failed) ? 'warn-text' : 'mute'}>
                    {ob.pending ?? 0} pending · {ob.failed ?? 0} failed
                  </small>
                </div>
              </div>
              <div className="grid2">
                <section className="card">
                  <h2>Recent deliveries</h2>
                  {d.recent.length === 0 ? (
                    <Empty title="No deliveries yet">Start one from New delivery, or try the demo delivery.</Empty>
                  ) : (
                    <table className="tbl stack">
                      <thead><tr><th>Vendor</th><th>Type</th><th>Status</th><th>Lines</th><th>Updated</th></tr></thead>
                      <tbody>
                        {d.recent.map((r) => (
                          <tr key={r.id}>
                            <td>
                              <Link to={r.grn_no ? `/grns/${r.grn_no}` : `/deliveries/${r.id}`}>{r.vendor_name || 'No vendor yet'}</Link>{' '}
                              <DemoTag show={r.demo} />
                              {r.grn_no && <div className="mute small">{r.grn_no}</div>}
                            </td>
                            <td>{r.mode === 'receipt' ? 'With receipt' : 'Without receipt'}</td>
                            <td><StatusChip s={r.status} /></td>
                            <td className="num">{r.n_lines}</td>
                            <td className="nowrap">{when(r.updated)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </section>
                <section className="card">
                  <h2>AI services</h2>
                  <AiServiceList services={d.ai.services} />
                  <Link to="/ai" className="small">AI model settings →</Link>
                </section>
              </div>
            </>
          )
        }}
      </View>
    </>
  )
}
