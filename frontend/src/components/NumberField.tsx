/** Number input that ignores half-typed values like "-" or "1e" instead of sending NaN. */
export default function NumberField({
  value,
  onChange,
  min,
  label,
}: {
  value: number
  onChange: (v: number) => void
  min?: number
  label?: string
}) {
  return (
    <input
      type="number"
      aria-label={label}
      className="num"
      defaultValue={value}
      key={value} // re-sync when changed from outside (e.g. reset)
      min={min}
      step="any"
      onBlur={(e) => {
        const v = Number(e.target.value)
        if (e.target.value.trim() !== '' && Number.isFinite(v)) onChange(v)
        else e.target.value = String(value)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
      }}
    />
  )
}
