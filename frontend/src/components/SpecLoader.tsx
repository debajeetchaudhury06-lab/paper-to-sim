import { useEffect, useRef, useState } from 'react'
import { listExamples } from '../api'
import type { ExampleInfo } from '../types'

interface Props {
  busy: boolean
  onPdf: (file: File) => void
  onJson: (file: File) => void
  onExample: (id: string) => void
}

// Show the classic ones first in the dropdown.
const ORDER = ['lorenz1963', 'sir_prodanov', 'kermack1927', 'pendulum', 'heat_rod_pde']

export default function SpecLoader({ busy, onPdf, onJson, onExample }: Props) {
  const pdfInput = useRef<HTMLInputElement>(null)
  const jsonInput = useRef<HTMLInputElement>(null)
  const [examples, setExamples] = useState<ExampleInfo[]>([])

  useEffect(() => {
    listExamples()
      .then((xs) => setExamples([...xs].sort((a, b) => rank(a.id) - rank(b.id))))
      .catch(() => setExamples([])) // backend down: the error shows when the user tries something
  }, [])

  // Reset the input so picking the same file twice still fires onChange.
  const pick = (cb: (f: File) => void) => (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) cb(file)
  }

  return (
    <section className="card loader">
      <h2>Load a model</h2>
      <div className="loader-buttons">
        <button className="primary" disabled={busy} onClick={() => pdfInput.current?.click()}>
          Upload paper (PDF)
        </button>
        <button disabled={busy} onClick={() => jsonInput.current?.click()}>
          Load spec (.json)
        </button>
      </div>
      {examples.length > 0 && (
        <select
          className="demo-select"
          disabled={busy}
          value=""
          onChange={(e) => e.target.value && onExample(e.target.value)}
        >
          <option value="">Or open a saved demo model...</option>
          {examples.map((x) => (
            <option key={x.id} value={x.id}>
              {x.title}
              {x.extractable ? '' : ' (not an ODE model)'}
            </option>
          ))}
        </select>
      )}
      <input ref={pdfInput} type="file" accept="application/pdf,.pdf" hidden onChange={pick(onPdf)} />
      <input ref={jsonInput} type="file" accept="application/json,.json" hidden onChange={pick(onJson)} />
    </section>
  )
}

function rank(id: string): number {
  const i = ORDER.indexOf(id)
  return i === -1 ? ORDER.length : i
}
