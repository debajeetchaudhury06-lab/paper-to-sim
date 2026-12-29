import { useEffect, useState } from 'react'
import { fmt } from '../format'

/** Index of the frame on screen, with play and pause. Loops in about 6 seconds, whatever the frame count. */
export function usePlayer(count: number) {
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(false)

  useEffect(() => {
    if (!playing || count < 2) return
    const step = Math.max(1, Math.round(count / 180))
    const id = setInterval(() => setIndex((i) => (i + step >= count ? 0 : i + step)), 33)
    return () => clearInterval(id)
  }, [playing, count])

  return { index: Math.min(index, Math.max(0, count - 1)), setIndex, playing, setPlaying }
}

interface Props {
  player: ReturnType<typeof usePlayer>
  times: number[]
  label: string
  units?: string | null
}

export default function TimeScrubber({ player, times, label, units }: Props) {
  const { index, setIndex, playing, setPlaying } = player
  return (
    <div className="scrubber">
      <button
        className="icon-btn"
        onClick={() => setPlaying((p) => !p)}
        title={playing ? 'Pause' : 'Play'}
        aria-label={playing ? 'Pause' : 'Play'}
      >
        {playing ? '❚❚' : '▶'}
      </button>
      <input
        type="range"
        aria-label="time"
        min={0}
        max={Math.max(0, times.length - 1)}
        value={index}
        onChange={(e) => {
          setPlaying(false)
          setIndex(Number(e.target.value))
        }}
      />
      <span className="mono scrub-label">
        {label} = {fmt(times[index] ?? 0)}
        {units && units !== 'dimensionless' ? ` ${units}` : ''}
      </span>
    </div>
  )
}
