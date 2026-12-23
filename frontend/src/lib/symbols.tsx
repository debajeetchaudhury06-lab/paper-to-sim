const GREEK: Record<string, string> = {
  alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', eps: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ',
  iota: 'ι', kappa: 'κ', lambda: 'λ', lam: 'λ', lamda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ',
  sigma: 'σ', tau: 'τ', upsilon: 'υ', phi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
  Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
}

/** "beta_1" -> β with subscript 1, "w0" -> w with subscript 0, "omega_d" -> ω with subscript d. */
export function splitSymbol(name: string): { base: string; sub: string } {
  const m = name.match(/^([A-Za-z]+?)(?:_(.+)|(\d+))?$/)
  if (!m) return { base: name, sub: '' }
  const sub = m[2] ?? m[3] ?? ''
  return { base: GREEK[m[1]] ?? m[1], sub: GREEK[sub] ?? sub.replaceAll('_', ',') }
}

/**
 * A quantity as the paper would typeset it, with its name in the equations beside it when the two
 * differ, so the slider can still be matched to the text in the editor.
 */
export function Symbol({ name }: { name: string }) {
  const { base, sub } = splitSymbol(name)
  return (
    <>
      <span className="sym">
        {base}
        {sub && <sub>{sub}</sub>}
      </span>
      {(sub || base !== name) && <span className="sym-code">{name}</span>}
    </>
  )
}
