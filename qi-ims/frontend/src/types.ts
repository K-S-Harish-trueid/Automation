// Shapes returned by backend/qi/main.py. Optional fields are those the backend may leave out or null.

export type Mode = 'no_receipt' | 'receipt'
export type Quality = 'good' | 'damaged' | 'rotten' | 'mixed' | 'uncertain' | 'image_insufficient' | 'not_checked'
export type Decision = 'pending' | 'accept' | 'partial' | 'reject'
export type CompStatus = 'ok' | 'missing' | 'extra' | 'short' | 'over' | 'quality' | 'unit_unknown' | 'unidentified' | 'pending'

export interface Vendor {
  id: number
  name: string
  code?: string | null
  phone?: string | null
  notes?: string | null
  rms_id?: string | null
  active: number
  demo?: number
  deliveries?: number
}

export interface Product {
  id: number
  key: string
  name: string
  category?: string
  unit: string
  aliases: string[]
  conversions: Record<string, number>
  ref_price?: number | null
  rms_id?: string | null
  active: number
}

export interface ImageCheck {
  ok: boolean
  issues: string[]
  metrics: { width: number; height: number; blur: number; brightness: number; contrast: number; clipped: number }
  kind: string
}

export interface IdentityGuess {
  key: string | null
  name: string
  p: number
}

export interface Identity extends IdentityGuess {
  margin: number
  status: 'identified' | 'uncertain' | 'unknown'
  top: IdentityGuess[]
}

export interface Tile {
  box: [number, number, number, number]
  good: number
  worst: string
  worst_share: number
  flagged: boolean
}

export interface QualityResult {
  status: Quality
  label?: string
  reasons: string[]
  defects: string[]
  suspicious?: Tile[]
  tiles?: Tile[]
  note?: string
  method?: string
  vlm?: { note?: string; visible_defects?: string[] }
}

export interface Region {
  n: number
  box: [number, number, number, number] // x, y, w, h as fractions of the photo
  label: string
  det_score: number
  identity: Identity | null
  quality: QualityResult | null
  possible_duplicate_of: { photo_id: number; n: number } | null
  duplicate_similarity?: number | null
}

export interface Stage {
  ok: boolean
  error?: string
  device?: string
  infer_ms?: number
}

export interface Analysis {
  image_check: ImageCheck
  regions: Region[]
  how: string | null
  stages: Record<string, Stage>
  total_ms?: number
}

export interface Photo {
  id: number
  delivery_id: string
  kind: string
  sha256: string
  width: number
  height: number
  image_check: ImageCheck | null
  analysis: Analysis | null
  demo: number
  created: string
  url: string
}

export interface Evidence {
  photo_id: number
  n: number
  box: [number, number, number, number]
  quality: Quality | null
  identity_status: string | null
  p: number | null
  duplicate_of: { photo_id: number; n: number } | null
}

export interface Line {
  id: number
  delivery_id: string
  product_key: string | null
  name: string
  unit: string
  billed_qty: number | null
  billed_unit: string | null
  billed_price: number | null
  billed_text: string | null
  received_qty: number | null
  accepted_qty: number | null
  rejected_qty: number | null
  reject_reason: string | null
  quality: Quality
  quality_detail: {
    manual?: boolean
    regions?: Record<string, QualityResult | null>
    receipt_match?: { catalogue_item: string | null; score: number; via: string; status: string }
    warnings?: string[]
  } | null
  identity: 'suggested' | 'confirmed'
  decision: Decision
  source: string
  evidence: Evidence[]
  position: number
}

export interface CompRow {
  line_id: number
  product_key: string | null
  name: string
  unit: string
  billed: number | null
  billed_text: string | null
  billed_price: number | null
  received: number | null
  accepted: number | null
  rejected: number | null
  quality: Quality
  decision: Decision
  status: CompStatus
  issues: string[]
  billed_value: number | null
  accepted_value: number | null
}

export interface GrnLine {
  product_key: string
  name: string
  unit: string
  rms_id?: string | null
  billed: number | null
  received: number
  accepted: number
  rejected: number
  reject_reason: string | null
  quality: Quality
  decision: Decision
  unit_price: number | null
  comparison: CompStatus
  evidence_photos: number[]
}

export interface Grn {
  grn_no: string
  delivery_id: string
  mode: Mode
  vendor: string | null
  vendor_id: number | null
  receipt_ref: string | null
  receipt_date: string | null
  currency: string | null
  confirmed_by: string
  confirmed_at: string
  demo: boolean
  lines: GrnLine[]
  totals: { received: number; accepted: number; rejected: number }
  rms?: { status: string; attempts: number; response: string | null; updated: string } | null
}

export interface Delivery {
  id: string
  mode: Mode
  vendor_id: number | null
  vendor_name: string | null
  status: 'draft' | 'confirmed' | 'cancelled'
  receipt_ref: string | null
  receipt_date: string | null
  receipt_total: number | null
  receipt_currency: string | null
  receipt_sha256?: string | null
  receipt: {
    supplier?: string | null
    reference?: string | null
    date?: string | null
    total?: number | null
    currency?: string | null
    raw_text?: string
    engine?: string
    timing?: Record<string, unknown>
    lines?: unknown[]
  } | null
  notes: string | null
  demo: number
  created_by: string | null
  created: string
  updated: string
  confirmed_by: string | null
  confirmed_at: string | null
  grn_no: string | null
  lines: Line[]
  photos: Photo[]
  receipt_image_url: string | null
  comparison: { rows: CompRow[]; summary: Record<CompStatus, number> }
  receipt_checks: { level: string; text: string }[]
  problems: string[]
  grn?: Grn | null
  // only on the receipt upload reply
  ocr_error?: string
  duplicate_warning?: string | null
}

export interface DeliverySummary {
  id: string
  mode: Mode
  status: string
  receipt_ref: string | null
  receipt_date?: string | null
  grn_no: string | null
  created: string
  updated: string
  confirmed_at?: string | null
  created_by?: string | null
  confirmed_by?: string | null
  demo: number
  vendor_name: string | null
  vendor_id?: number | null
  n_lines: number
  accepted?: number
  rejected?: number
}

export interface AiService {
  name: string
  title: string
  model: string
  lane: string
  est_gb: number
  enabled: boolean
  problem: string
  loaded: boolean
  device: string | null
  load_ms: number | null
  idle_s: number | null
  runs: number
  last_infer_ms: number | null
  median_infer_ms: number | null
  waiting: number
  running: number
}

export interface AiStatus {
  services: AiService[]
  system: {
    cpu_percent: number
    ram_used_gb: number
    ram_total_gb: number
    process_rss_gb: number
    torch_device: string
    cuda_free_gb: number | null
    gpu_budget_gb: number
    gpu_budget_used_gb: number
    idle_unload_min: number
    queue_max: number
  }
}

export interface Overview {
  drafts: number
  confirmed: number
  today_grns: number
  today_accepted_kg: number
  today_rejected_kg: number
  open_quality_issues: number
  rms_outbox: Record<string, number>
  recent: DeliverySummary[]
  ai: AiStatus
}

export interface VoiceProposal {
  action: 'set_received' | 'reject' | 'confirm'
  product_key: string
  name: string
  qty?: number
  unit?: string
  unit_heard?: boolean
  text: string
  score: number
}

export interface VoiceParse {
  normalised: string
  proposals: VoiceProposal[]
  refused: { text: string; reason: string }[]
  unclear: { text: string; reason: string }[]
}
