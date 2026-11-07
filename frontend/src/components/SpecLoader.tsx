import { useRef } from 'react'

interface Props {
  busy: boolean
  onPdf: (file: File) => void
  onJson: (file: File) => void
  onExample: () => void
}

export default function SpecLoader({ busy, onPdf, onJson, onExample }: Props) {
  const pdfInput = useRef<HTMLInputElement>(null)
  const jsonInput = useRef<HTMLInputElement>(null)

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
        <button className="link" disabled={busy} onClick={onExample}>
          or try the pendulum example
        </button>
      </div>
      <input ref={pdfInput} type="file" accept="application/pdf,.pdf" hidden onChange={pick(onPdf)} />
      <input ref={jsonInput} type="file" accept="application/json,.json" hidden onChange={pick(onJson)} />
    </section>
  )
}
