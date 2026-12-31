import { useState } from 'react'
import { MAX_PINS, sameValues, type Pin, type Values } from '../lib/bundle'

interface Props {
  pins: Pin[]
  current: Values
  /** The pin's values as they would be applied to this model. */
  fit: (p: Pin) => Values
  onApply: (p: Pin) => void
  onAdd: (name: string) => void
  onRemove: (name: string) => void
}

/** Named slider positions: save the current one, jump back with one click. */
export default function PinsBar({ pins, current, fit, onApply, onAdd, onRemove }: Props) {
  const [name, setName] = useState('')
  const trimmed = name.trim()
  const exists = pins.some((p) => p.name === trimmed)
  const full = pins.length >= MAX_PINS && !exists

  return (
    <section className="pins">
      <h3>Pins</h3>
      {pins.length > 0 && (
        <ul>
          {pins.map((p) => (
            <li key={p.name} className={sameValues(fit(p), current) ? 'pin pin-on' : 'pin'}>
              <button onClick={() => onApply(p)} title="Set the sliders to these values">
                {p.name}
              </button>
              <button className="pin-x" onClick={() => onRemove(p.name)} aria-label={`Remove pin ${p.name}`} title="Remove">
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!trimmed || full) return
          onAdd(trimmed)
          setName('')
        }}
      >
        <input value={name} maxLength={40} placeholder="Name these values" aria-label="Pin name" onChange={(e) => setName(e.target.value)} />
        <button className="small-btn" disabled={!trimmed || full}>
          {exists ? 'Replace' : 'Pin'}
        </button>
      </form>
      {full && <p className="muted small">At most {MAX_PINS} pins.</p>}
    </section>
  )
}
