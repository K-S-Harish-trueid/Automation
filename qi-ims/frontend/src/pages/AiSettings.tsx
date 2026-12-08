import { useState } from 'react'
import { post } from '../api'
import type { AiService, AiStatus } from '../types'
import { ErrorBox, PageHead, View, ms, useApi } from '../ui'

function ServiceCard({ s, onStatus }: { s: AiService; onStatus: (x: AiStatus) => void }) {
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState<unknown>(null)
  const act = async (what: string, path: string, body?: unknown) => {
    setBusy(what)
    setErr(null)
    try {
      onStatus(await post<AiStatus>(path, body))
    } catch (e) {
      setErr(e)
    } finally {
      setBusy('')
    }
  }
  const state = !s.enabled ? 'off' : s.problem ? 'missing' : s.loaded ? 'loaded' : 'ready'
  return (
    <section className="card svc">
      <div className="section-head">
        <h2><span className={`dot ${state}`} /> {s.title}</h2>
        <label className="switch">
          <input type="checkbox" checked={s.enabled} disabled={!!busy} onChange={(e) => act('toggle', `/api/ai/${s.name}/enabled`, { on: e.target.checked })} />
          <span>{s.enabled ? 'On' : 'Off'}</span>
        </label>
      </div>
      <dl className="kv">
        <dt>Model</dt><dd>{s.model}</dd>
        <dt>Lane</dt><dd>{s.lane.toUpperCase()} queue{s.est_gb ? ` · budget estimate ${s.est_gb} GB (not a measurement)` : ''}</dd>
        <dt>State</dt><dd>{state === 'off' ? 'Switched off' : state === 'missing' ? 'Not available' : state === 'loaded' ? `Loaded on ${s.device}` : 'Ready; loads on first use'}</dd>
        {s.loaded && <><dt>Load time</dt><dd>{ms(s.load_ms)} · idle {s.idle_s} s</dd></>}
        <dt>Inference</dt><dd>{s.runs ? `median ${ms(s.median_infer_ms)} · last ${ms(s.last_infer_ms)} · ${s.runs} runs since start` : 'no runs since the server started'}</dd>
        <dt>Queue</dt><dd>{s.running} running · {s.waiting} waiting</dd>
      </dl>
      {state === 'missing' && <div className="alert warn small">{s.problem}</div>}
      {err ? <ErrorBox error={err} /> : null}
      <div className="row gap">
        <button className="btn sm" disabled={!s.enabled || s.loaded || !!s.problem || !!busy} onClick={() => act('load', `/api/ai/${s.name}/load`)}>
          {busy === 'load' ? 'Loading…' : 'Load now'}
        </button>
        <button className="btn sm" disabled={!s.loaded || !!busy} onClick={() => act('unload', `/api/ai/${s.name}/unload`)}>
          Unload
        </button>
      </div>
    </section>
  )
}

export default function AiSettings() {
  const q = useApi<AiStatus>('/api/ai/status', 10000)
  return (
    <>
      <PageHead title="AI model settings" sub="Each service can be switched off. A switched-off or missing model answers “not available”; Qi never fills in simulated results." />
      <View q={q}>
        {(d) => (
          <>
            <div className="kpis">
              <div className="kpi"><span>System RAM</span><b>{d.system.ram_used_gb} / {d.system.ram_total_gb} GB</b></div>
              <div className="kpi"><span>CPU</span><b>{d.system.cpu_percent} %</b></div>
              <div className="kpi"><span>Qi process memory</span><b>{d.system.process_rss_gb} GB</b></div>
              <div className="kpi"><span>GPU budget used</span><b>{d.system.gpu_budget_used_gb} / {d.system.gpu_budget_gb} GB</b><small className="mute">estimates, not measurements</small></div>
            </div>
            <p className="small mute">
              Idle models unload after {d.system.idle_unload_min} min · at most {d.system.queue_max} jobs wait per queue · in-process torch device: {d.system.torch_device}
              {d.system.cuda_free_gb !== null && ` · CUDA free ${d.system.cuda_free_gb.toFixed(1)} GB`}
            </p>
            <div className="svc-grid">
              {d.services.map((s) => <ServiceCard key={s.name} s={s} onStatus={(x) => q.setData(x)} />)}
            </div>
          </>
        )}
      </View>
    </>
  )
}
