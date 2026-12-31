import type { ReactNode } from 'react'

interface Props {
  recent: ReactNode
  onExample: (id: string) => void
  onUpload: () => void
}

const GROUPS: { label: string; items: { id: string; name: string; blurb: string }[] }[] = [
  {
    label: 'ODEs',
    items: [
      { id: 'lorenz1963', name: 'Lorenz 1963', blurb: 'Chaotic convection, the butterfly attractor' },
      { id: 'sir_prodanov', name: 'SIR epidemic', blurb: 'Prodanov 2021, peak-parametrised SIR' },
      { id: 'kermack1927', name: 'Kermack-McKendrick', blurb: '1927 Bombay plague, parameters back-calculated' },
      { id: 'van_der_pol', name: 'Van der Pol oscillator', blurb: 'Limit cycle: period and amplitude checked' },
      { id: 'pendulum', name: 'Driven pendulum', blurb: 'Chaotic regime of Baker and Gollub' },
    ],
  },
  {
    label: 'Events',
    items: [
      { id: 'bouncing_ball', name: 'Bouncing ball', blurb: 'Impacts; infinitely many bounces before 4.06 s' },
      { id: 'integrate_and_fire', name: 'Integrate-and-fire neuron', blurb: 'Spike and reset; firing threshold checked' },
    ],
  },
  {
    label: 'Delay',
    items: [
      { id: 'hutchinson', name: 'Delayed logistic', blurb: 'Hutchinson 1948: oscillations start at rτ = π/2' },
      { id: 'mackey_glass', name: 'Mackey-Glass', blurb: 'Blood-cell feedback: steady, cycling, chaotic' },
    ],
  },
  {
    label: 'Stochastic',
    items: [
      { id: 'langevin_ou', name: 'Langevin velocity', blurb: 'Ornstein-Uhlenbeck: exact mean and variance' },
      { id: 'brownian_trap', name: 'Particle in a trap', blurb: 'Brownian motion; equipartition checked' },
    ],
  },
  {
    label: 'Eigenvalue',
    items: [
      { id: 'quantum_oscillator', name: 'Quantum oscillator', blurb: 'Energy ladder: E = ħω(n + ½)' },
      { id: 'hydrogen', name: 'Hydrogen atom', blurb: 'Bohr levels −1/2n² from the radial equation' },
      { id: 'cantilever', name: 'Cantilever beam', blurb: 'Natural frequencies of a clamped-free beam' },
      { id: 'euler_buckling', name: 'Euler buckling', blurb: 'Critical load π²EI/L² of a pinned column' },
    ],
  },
  {
    label: 'Hamiltonian',
    items: [
      { id: 'pendulum_hamiltonian', name: 'Pendulum', blurb: 'Large swings: exact elliptic period' },
      { id: 'henon_heiles', name: 'Hénon-Heiles', blurb: 'Poincaré section, regular vs chaotic orbits' },
    ],
  },
  {
    label: 'Networks',
    items: [
      { id: 'kuramoto', name: 'Kuramoto oscillators', blurb: '200 oscillators fall into step above K = 2γ' },
      { id: 'spring_chain', name: 'Spring chain', blurb: '16 masses between walls, exact normal mode' },
      { id: 'fput', name: 'Fermi-Pasta-Ulam-Tsingou', blurb: '1955 recurrence, and the time-step error in it' },
    ],
  },
  {
    label: '1D PDEs',
    items: [
      { id: 'heat_equation', name: 'Heat equation', blurb: 'Diffusion in a rod, checked against the exact solution' },
      { id: 'wave_string', name: 'Vibrating string', blurb: 'Pulses travel, reflect and invert at the ends' },
      { id: 'fisher_kpp', name: 'Fisher-KPP front', blurb: 'Invasion front, speed checked against 2√(Dr)' },
    ],
  },
  {
    label: 'Maps',
    items: [
      { id: 'logistic_map', name: 'Logistic map', blurb: 'Bifurcation diagram; Feigenbaum point checked' },
      { id: 'henon_map', name: 'Hénon map', blurb: 'Strange attractor, Lyapunov exponent checked' },
    ],
  },
]

export default function EmptyState({ onExample, onUpload, recent }: Props) {
  return (
    <div className="empty">
      <h1>Turn a physics paper into a simulation you can explore</h1>
      <p className="muted">
        Upload a paper whose core model is a system of ODEs (with delays, noise or events), a Hamiltonian, a network of coupled units, a 1D PDE, a discrete map or a 1D eigenvalue problem. Claude extracts the model, the app solves it, and every run
        is checked against numbers printed in the paper.
      </p>
      <button className="primary big" onClick={onUpload}>
        Upload a paper (PDF)
      </button>
      {recent}
      <p className="muted small">or open a demo</p>
      <div className="quick-groups">
        {GROUPS.map((g) => (
          <div key={g.label} className="quick-group">
            <div className="quick-group-label">{g.label}</div>
            <div className="quick-grid">
              {g.items.map((q) => (
                <button key={q.id} className="quick" onClick={() => onExample(q.id)}>
                  <strong>{q.name}</strong>
                  <span className="muted small">{q.blurb}</span>
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
