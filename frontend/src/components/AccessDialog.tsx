import { useEffect, useRef, useState } from 'react'
import { onCodeNeeded } from '../api'

/** Asks for the access code of a deployed site. Shown only when the server says it needs one. */
export default function AccessDialog() {
  const [open, setOpen] = useState<{ wrong: boolean } | null>(null)
  const [value, setValue] = useState('')
  const answer = useRef<((code: string | null) => void) | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    onCodeNeeded(
      (wrong) =>
        new Promise((resolve) => {
          answer.current?.(null) // a second request replaces the first
          answer.current = resolve
          setValue('')
          setOpen({ wrong })
        }),
    )
  }, [])

  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal()
    if (!open) dialog.current?.close()
  }, [open])

  const finish = (code: string | null) => {
    setOpen(null)
    answer.current?.(code)
    answer.current = null
  }

  return (
    <dialog
      ref={dialog}
      className="access-dialog"
      onCancel={(e) => {
        e.preventDefault()
        finish(null)
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (value.trim()) finish(value.trim())
        }}
      >
        <h2>Access code</h2>
        <p className="muted small">
          Reading a paper and asking questions use Claude, which costs money, so they need a code. The demos, sliders and
          checks work without one.
        </p>
        {open?.wrong && <p className="warning small">That code is not right. Check it and try again.</p>}
        <input
          autoFocus
          aria-label="Access code"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <div className="access-actions">
          <button type="button" onClick={() => finish(null)}>
            Cancel
          </button>
          <button type="submit" className="primary" disabled={!value.trim()}>
            Continue
          </button>
        </div>
      </form>
    </dialog>
  )
}
