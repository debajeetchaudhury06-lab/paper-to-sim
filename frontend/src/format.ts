/** Compact number display: 0.000074934 -> 7.493e-5, 28 -> 28, 2.6666 -> 2.667 */
export function fmt(x: number): string {
  if (!Number.isFinite(x)) return String(x)
  if (x === 0) return '0'
  const a = Math.abs(x)
  if (a >= 1e5 || a < 1e-3) return x.toExponential(3).replace(/\.?0+e/, 'e')
  return Number(x.toPrecision(4)).toString()
}

/** Slider step: about 400 steps across the range, never zero. */
export function sliderStep(min: number, max: number): number {
  const span = max - min
  return span > 0 ? span / 400 : 1
}
