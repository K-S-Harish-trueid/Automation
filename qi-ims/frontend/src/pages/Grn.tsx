import { Link, useParams } from 'react-router-dom'
import { Printer } from 'lucide-react'
import type { Grn } from '../types'
import { CompChip, DECISION_LABEL, Empty, ErrorBox, Loading, PageHead, QualityBadge, StatusChip, View, num, useApi, when } from '../ui'

export function GrnList() {
  const q = useApi<Grn[]>('/api/grns')
  return (
    <>
      <PageHead title="Goods received notes" sub="Every confirmed delivery has one note. Newest first." />
      <View q={q} empty={(d) => (d.length ? null : <Empty title="No goods received notes yet">Confirm a delivery to create one.</Empty>)}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>GRN</th><th>Vendor</th><th>Receipt</th><th className="num">Accepted kg</th><th className="num">Rejected kg</th><th>Confirmed</th></tr></thead>
              <tbody>
                {d.map((g) => (
                  <tr key={g.grn_no}>
                    <td data-l="GRN"><Link to={`/grns/${g.grn_no}`}>{g.grn_no}</Link> {g.demo && <span className="chip demo">Demo</span>}</td>
                    <td data-l="Vendor">{g.vendor || '—'}</td>
                    <td data-l="Receipt">{g.receipt_ref || '—'}</td>
                    <td data-l="Accepted kg" className="num">{num(g.totals.accepted, 3)}</td>
                    <td data-l="Rejected kg" className="num">{num(g.totals.rejected, 3)}</td>
                    <td data-l="Confirmed" className="nowrap">{when(g.confirmed_at)} · {g.confirmed_by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </View>
    </>
  )
}

export default function GrnPage() {
  const { no } = useParams()
  const q = useApi<Grn>(`/api/grns/${no}`)
  if (!q.data && q.loading) return <Loading />
  if (!q.data) return <ErrorBox error={q.error} retry={q.reload} />
  const g = q.data
  const value = g.lines.reduce((t, l) => (l.unit_price !== null ? t + l.accepted * l.unit_price : t), 0)
  const hasPrice = g.lines.some((l) => l.unit_price !== null)
  return (
    <>
      <div className="noprint">
        <PageHead
          title="Goods Received Note"
          actions={
            <>
              <Link className="btn" to={`/deliveries/${g.delivery_id}`}>Open delivery</Link>
              <button className="btn primary" onClick={() => window.print()}><Printer size={18} /> Print</button>
            </>
          }
        />
      </div>
      <article className="grn card">
        <header className="grn-head">
          <div>
            <div className="grn-brand"><span className="logo">Qi</span> Inventory Management System powered by Qi</div>
            <h1>Goods Received Note</h1>
            <div className="grn-no">{g.grn_no}</div>
          </div>
          {g.demo && <div className="grn-demo">DEMO · fictional data, not a real delivery</div>}
        </header>
        <dl className="grn-meta">
          <div><dt>Vendor</dt><dd>{g.vendor || '—'}</dd></div>
          <div><dt>Type</dt><dd>{g.mode === 'receipt' ? 'With receipt' : 'Without receipt'}</dd></div>
          <div><dt>Receipt number</dt><dd>{g.receipt_ref || '—'}</dd></div>
          <div><dt>Receipt date</dt><dd>{g.receipt_date || '—'}</dd></div>
          <div><dt>Confirmed by</dt><dd>{g.confirmed_by}</dd></div>
          <div><dt>Confirmed at</dt><dd>{new Date(g.confirmed_at).toLocaleString()}</dd></div>
        </dl>
        <div className="scroll">
          <table className="tbl grn-tbl">
            <thead>
              <tr>
                <th>Product</th><th className="num">Billed</th><th className="num">Received</th><th className="num">Accepted</th>
                <th className="num">Rejected</th><th>Decision</th><th>Quality</th><th>Check</th><th>Reason</th>
                {hasPrice && <th className="num">Unit price</th>}
              </tr>
            </thead>
            <tbody>
              {g.lines.map((l) => (
                <tr key={l.product_key}>
                  <td>{l.name}</td>
                  <td className="num">{num(l.billed, 3)}</td>
                  <td className="num">{num(l.received, 3)}</td>
                  <td className="num">{num(l.accepted, 3)}</td>
                  <td className="num">{num(l.rejected, 3)}</td>
                  <td>{DECISION_LABEL[l.decision]}</td>
                  <td><QualityBadge q={l.quality} /></td>
                  <td><CompChip s={l.comparison} /></td>
                  <td>{l.reject_reason || ''}</td>
                  {hasPrice && <td className="num">{num(l.unit_price)}</td>}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>Total (kg)</th><th /><th className="num">{num(g.totals.received, 3)}</th><th className="num">{num(g.totals.accepted, 3)}</th>
                <th className="num">{num(g.totals.rejected, 3)}</th><th colSpan={4} />{hasPrice && <th />}
              </tr>
            </tfoot>
          </table>
        </div>
        {hasPrice && <p className="small">Value of accepted goods at receipt prices: {num(value)} {g.currency || ''}</p>}
        <div className="grn-foot">
          <div>
            <b>RMS sync: </b>
            {g.rms ? <><StatusChip s={g.rms.status} /> {g.rms.attempts} attempt{g.rms.attempts === 1 ? '' : 's'} · {when(g.rms.updated)}</> : 'not queued'}
            <div className="small mute">The RMS stays the inventory system of record. In stub mode the accepted quantities are written to a local test ledger only.</div>
          </div>
          <div className="sign">
            <div>Received by: {g.confirmed_by}</div>
            <div className="sigline">Signature</div>
          </div>
        </div>
        <p className="small mute">Quantities were entered by the receiver; none were estimated from photos. Quality is visible appearance only.</p>
      </article>
      {!g.lines.length && <Empty title="This note has no lines" />}
    </>
  )
}
