import { type ComponentProps } from 'react'
import ParamSliders, { type SliderProps } from './ParamSliders'
import PinsBar from './PinsBar'

interface Props extends Omit<SliderProps, 'onCollapse'> {
  collapsed: boolean
  onToggle: () => void
  pins: ComponentProps<typeof PinsBar>
}

/** Left rail with the sliders. Collapses to a thin strip so the plots can take the full width. */
export default function ControlRail({ collapsed, onToggle, pins, ...rest }: Props) {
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
      <PinsBar {...pins} />
      <ParamSliders {...rest} onCollapse={onToggle} />
    </aside>
  )
}
