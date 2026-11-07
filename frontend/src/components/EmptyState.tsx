interface Props {
  onExample: (id: string) => void
  onUpload: () => void
}

const QUICK = [
  { id: 'lorenz1963', name: 'Lorenz 1963', blurb: 'Chaotic convection, the butterfly attractor' },
  { id: 'sir_prodanov', name: 'SIR epidemic', blurb: 'Prodanov 2021, peak-parametrised SIR' },
  { id: 'kermack1927', name: 'Kermack-McKendrick', blurb: '1927 Bombay plague, parameters back-calculated' },
  { id: 'van_der_pol', name: 'Van der Pol oscillator', blurb: 'Limit cycle: period and amplitude checked' },
  { id: 'heat_equation', name: 'Heat equation (PDE)', blurb: 'Diffusion in a rod, checked against the exact solution' },
  { id: 'wave_string', name: 'Vibrating string (PDE)', blurb: 'Pulses travel, reflect and invert at the ends' },
  { id: 'fisher_kpp', name: 'Fisher-KPP front (PDE)', blurb: 'Invasion front, speed checked against 2√(Dr)' },
  { id: 'logistic_map', name: 'Logistic map', blurb: 'Period doubling to chaos; cobweb diagram' },
  { id: 'henon_map', name: 'Hénon map', blurb: 'Strange attractor, Lyapunov exponent checked' },
  { id: 'pendulum', name: 'Driven pendulum', blurb: 'Chaotic regime of Baker and Gollub' },
]

export default function EmptyState({ onExample, onUpload }: Props) {
  return (
    <div className="empty">
      <h1>Turn a physics paper into a simulation you can explore</h1>
      <p className="muted">
        Upload a paper whose core model is a system of ODEs, a 1D PDE or a discrete map. Claude extracts the model, the app solves it, and every run
        is checked against numbers printed in the paper.
      </p>
      <button className="primary big" onClick={onUpload}>
        Upload a paper (PDF)
      </button>
      <p className="muted small">or open a demo</p>
      <div className="quick-grid">
        {QUICK.map((q) => (
          <button key={q.id} className="quick" onClick={() => onExample(q.id)}>
            <strong>{q.name}</strong>
            <span className="muted small">{q.blurb}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
