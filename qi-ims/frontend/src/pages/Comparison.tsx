import { Link, useParams } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import type { Delivery, DeliverySummary } from '../types'
import { DemoTag, Empty, ErrorBox, Loading, PageHead, StatusChip, View, useApi, when } from '../ui'
import ComparisonTable from '../delivery/ComparisonTable'
import { Problems } from './Receive'

/** Receipt deliveries that are still open, to pick one to compare. */
export function ComparisonIndex() {
  const q = useApi<DeliverySummary[]>('/api/deliveries?status=draft')
  return (
    <>
      <PageHead title="Receipt comparison" sub="Open deliveries that came with a receipt. Pick one to compare the receipt with what arrived." />
      <View q={q} empty={(d) => (d.filter((x) => x.mode === 'receipt').length ? null : (
        <Empty title="No open deliveries with a receipt">
          Start one with <Link to="/new?mode=receipt">Receive with a receipt</Link>.
        </Empty>
      ))}>
        {(d) => (
          <section className="card">
            <table className="tbl stack">
              <thead><tr><th>Vendor</th><th>Receipt</th><th>Lines</th><th>Updated</th><th /></tr></thead>
              <tbody>
                {d.filter((x) => x.mode === 'receipt').map((r) => (
                  <tr key={r.id}>
                    <td data-l="Vendor">{r.vendor_name || 'No vendor yet'} <DemoTag show={r.demo} /></td>
                    <td data-l="Receipt">{r.receipt_ref || '—'}</td>
                    <td data-l="Lines" className="num">{r.n_lines}</td>
                    <td data-l="Updated" className="nowrap">{when(r.updated)}</td>
                    <td><Link className="btn sm" to={`/deliveries/${r.id}/comparison`}>Compare</Link></td>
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

export default function Comparison() {
  const { id } = useParams()
  const q = useApi<Delivery>(`/api/deliveries/${id}`)
  if (!q.data && q.loading) return <Loading />
  if (!q.data) return <ErrorBox error={q.error} retry={q.reload} />
  const d = q.data
  return (
    <>
      <PageHead
        title="Receipt comparison"
        sub={<><StatusChip s={d.status} /> {d.vendor_name || 'No vendor'} · receipt {d.receipt_ref || 'number not entered'} <DemoTag show={d.demo} /></>}
        actions={<Link className="btn" to={`/deliveries/${d.id}`}><ArrowLeft size={16} /> Back to receiving</Link>}
      />
      {d.mode !== 'receipt' && <div className="alert muted">This delivery has no receipt, so every line shows as received only.</div>}
      <ComparisonTable d={d} readOnly={d.status !== 'draft'} onChange={(x) => q.setData(x)} />
      {d.status === 'draft' && <Problems problems={d.problems} />}
      <p className="mute small">Comparison rules are deterministic: billed quantities are converted to kg with the catalogue's approved conversions only, and a difference above 0.05 kg or 0.5 % counts as short or over.</p>
    </>
  )
}
