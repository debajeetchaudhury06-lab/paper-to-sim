import type { NumberLevel } from '../types'

const LABEL: Record<NumberLevel, string> = {
  text: 'in the text',
  quote: 'check the number',
  scan: 'scanned page',
  figure: 'from a figure',
  none: 'not found',
  unchecked: 'source not checked',
}

/** Where the paper's number came from, with the reason spelled out unless it is the normal case. */
export default function LevelTag({ level, text, counted }: { level: NumberLevel | null; text: string; counted: boolean }) {
  if (!level) return null
  return (
    <div className="level-line">
      <span className={`level level-${level}`} title={text}>
        {LABEL[level]}
      </span>
      {!counted && <span className="level level-off">not counted</span>}
      {level !== 'text' && <div className="muted small">{text}</div>}
    </div>
  )
}
