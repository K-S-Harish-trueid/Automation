import { useEffect, useState, type CSSProperties } from 'react'
import type { Delivery, Line, Photo, Product, Region } from '../types'

/** Number input that saves on blur or Enter (one request per edit, not per keystroke). */
export function NumField({
  value,
  onSave,
  disabled,
  label,
  placeholder,
  step = 'any',
  className,
}: {
  value: number | null | undefined
  onSave: (v: number | null) => void
  disabled?: boolean
  label: string
  placeholder?: string
  step?: string
  className?: string
}) {
  const [text, setText] = useState(value === null || value === undefined ? '' : String(value))
  useEffect(() => setText(value === null || value === undefined ? '' : String(value)), [value])
  const commit = () => {
    const t = text.trim().replace(',', '.')
    const v = t === '' ? null : Number(t)
    if (v !== null && (isNaN(v) || v < 0)) {
      setText(value === null || value === undefined ? '' : String(value))
      return
    }
    if (v !== (value ?? null)) onSave(v)
  }
  return (
    <input
      className={`numin ${className || ''}`}
      type="number"
      inputMode="decimal"
      min={0}
      step={step}
      aria-label={label}
      placeholder={placeholder}
      value={text}
      disabled={disabled}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
      }}
    />
  )
}

/** Text input that saves on blur or Enter. */
export function TextField({
  value,
  onSave,
  disabled,
  label,
  placeholder,
  type = 'text',
}: {
  value: string | null | undefined
  onSave: (v: string) => void
  disabled?: boolean
  label: string
  placeholder?: string
  type?: string
}) {
  const [text, setText] = useState(value ?? '')
  useEffect(() => setText(value ?? ''), [value])
  return (
    <input
      type={type}
      aria-label={label}
      placeholder={placeholder}
      value={text}
      disabled={disabled}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        if (text !== (value ?? '')) onSave(text)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
      }}
    />
  )
}

export function ProductSelect({
  products,
  value,
  onChange,
  disabled,
  placeholder = 'Choose the product…',
  label = 'Product',
}: {
  products: Product[]
  value: string | null
  onChange: (key: string) => void
  disabled?: boolean
  placeholder?: string
  label?: string
}) {
  return (
    <select aria-label={label} value={value || ''} disabled={disabled} onChange={(e) => e.target.value && onChange(e.target.value)}>
      <option value="">{placeholder}</option>
      {products.filter((p) => p.active).map((p) => (
        <option key={p.key} value={p.key}>
          {p.name}
        </option>
      ))}
    </select>
  )
}

/** The part of a photo inside a fractional box (x, y, w, h). `inset` trims each side like backend detect.crop(). */
export function Crop({
  photo,
  box,
  inset = 0,
  className,
  children,
  maxWidth,
}: {
  photo: Pick<Photo, 'url' | 'width' | 'height'>
  box: [number, number, number, number]
  inset?: number
  className?: string
  children?: React.ReactNode
  maxWidth?: number
}) {
  let [x, y, w, h] = box
  x += w * inset
  y += h * inset
  w *= 1 - 2 * inset
  h *= 1 - 2 * inset
  w = Math.max(w, 0.001)
  h = Math.max(h, 0.001)
  const ratio = (w * photo.width) / (h * photo.height)
  const imgStyle: CSSProperties = {
    position: 'absolute',
    width: `${100 / w}%`,
    height: `${100 / h}%`,
    left: `${(-x / w) * 100}%`,
    top: `${(-y / h) * 100}%`,
    maxWidth: 'none',
  }
  return (
    <div className={`crop ${className || ''}`} style={{ aspectRatio: String(ratio), maxWidth }}>
      <img src={photo.url} alt="" style={imgStyle} loading="lazy" />
      {children}
    </div>
  )
}

export type RegionRef = { photo: Photo; region: Region }

export function findRegion(d: Delivery, photoId: number, n: number): RegionRef | null {
  const photo = d.photos.find((p) => p.id === photoId)
  const region = photo?.analysis?.regions.find((r) => r.n === n)
  return photo && region ? { photo, region } : null
}

export function lineForRegion(d: Delivery, photoId: number, n: number): Line | undefined {
  return d.lines.find((l) => l.evidence.some((e) => e.photo_id === photoId && e.n === n))
}

export function photoNo(d: Delivery, photoId: number): number {
  return d.photos.findIndex((p) => p.id === photoId) + 1
}

export type BoxTone = 'good' | 'check' | 'dup'

export function regionTone(r: Region): BoxTone {
  if (r.possible_duplicate_of) return 'dup'
  if (r.identity?.status === 'identified' && r.quality?.status === 'good') return 'good'
  return 'check'
}
