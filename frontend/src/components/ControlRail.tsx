import type { ModelSpec } from '../types'
import ParamSliders from './ParamSliders'

interface Props {
  spec: ModelSpec
  collapsed: boolean
  onToggle: () => void
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
  onParam: (name: string, value: number) => void
  onInitial: (name: string, value: number) => void
  onTEnd: (value: number) => void
  onReset: () => void
}

/** Left rail with the sliders. Collapses to a thin strip so the plots can take the full width. */
export default function ControlRail({ collapsed, onToggle, ...rest }: Props) {
  if (collapsed) {
    return (
      <aside className="rail collapsed">
        <button className="icon-btn" onClick={onToggle} title="Show parameters">
          »
        </button>
        <span className="rail-label">Parameters</span>
      </aside>
    )
  }
  return (
    <aside className="rail">
      <ParamSliders {...rest} onCollapse={onToggle} />
    </aside>
  )
}
