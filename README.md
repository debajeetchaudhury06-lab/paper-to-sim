# SpecPhys: from physics paper to simulation

Upload a physics paper. Claude reads it, extracts the core model (one of 9 kinds, from ODEs to networks of coupled units and 1D PDEs), and the app turns it into a live simulation with sliders, then checks the result against numbers the paper reports.

Built for the Claude Builder Club.

![Lorenz 1963 extracted, validated against the paper, with its fixed points marked](docs/screenshots/v2_lorenz_3d.png)

## Why

Reading a paper tells you what the authors found for the parameters they picked. To actually explore the model (what happens if damping doubles, where chaos sets in) you have to rebuild it yourself: find the equations, sort parameters from state variables, guess missing values, write solver code, and check you got it right. That takes hours per paper, so most students skip it.

This app does the rebuild in about a minute and, more importantly, shows its work: every guessed value is listed, and the simulation is compared against a number printed in the paper.

## What it does

- **Extract**: send the PDF to Claude, get back a structured model spec (states, parameters with slider ranges, equations, assumptions, checks against the paper, optional curves from the paper, a confidence level).
- **Simulate**: solve it with SciPy; time series, phase space in 2D or 3D, fullscreen.
- **1D PDEs**: heat, wave, advection-diffusion, reaction-diffusion and similar, solved by the method of lines. Heatmap (x against t), an animated profile with a time scrubber, a 3D surface, and a probe that plots any point over time.
- **Delay equations**: `lag(x, tau)` in the equations, with a history before the start; solved by the method of steps. Equilibria are found, and the app says plainly that their stability depends on the delay instead of quoting undelayed eigenvalues.
- **Stochastic equations**: drift plus noise terms (Itô), an ensemble of up to 2000 paths solved together with the Milstein scheme, plotted as the mean, a ±1σ band and sample paths. Checks apply a metric to the mean, variance or standard deviation across paths. The seed is fixed, so sliders reuse the same noise.
- **Eigenvalue problems**: energy levels, natural frequencies and buckling loads from Σ Aₖ(x) y⁽ᵏ⁾ = λ Σ Bₖ(x) y⁽ᵏ⁾ on an interval (2nd or 4th order, with fixed, free, periodic, pinned or clamped ends). Solved by Chebyshev collocation; the potential is drawn with each state raised to its energy, and checks compare eigenvalues (or sqrt(λ) and the like) with the paper.
- **Parameter sweeps**: run the model at up to 200 values of one parameter (in parallel, streamed into the plot as they finish) and draw a bifurcation diagram or any measured quantity against the parameter, e.g. the logistic-map tree or a neuron's firing rate against input.
- **Threshold checks**: when a paper reports a critical parameter value (an epidemic threshold, a Hopf point, the onset of chaos, a firing threshold), the app finds where the measured quantity crosses its level by a coarse sweep plus bisection and compares with the paper.
- **Events (impacts, spikes, switches)**: an ODE can carry events that fire when a condition crosses zero and reset states (v → −e·v, V → V_reset). Jumps are exact, Zeno pile-ups (a bouncing ball's infinitely many bounces) are detected and stop the run cleanly, and checks can measure event counts, rates, intervals and times.
- **Hamiltonian systems**: Claude writes only H(q, p); the app derives the equations of motion and integrates them with a 4th-order symplectic method, so energy stays conserved over long runs. Poincaré sections for 2+ degrees of freedom, an energy-error plot, and an automatic energy check.
- **Networks of coupled units**: oscillator networks, spring chains and lattice ODEs, written once for node i: `omega[i] + K/N*sum(j, sin(theta[j] - theta[i]))`. Coupling can be all-to-all, ring, chain, 2D lattice, a matrix or a list of links; node values can be a list, a formula or a seeded distribution. Up to 1000 nodes. Checks read observables such as the order parameter r. Views: a node-against-time heatmap (phases on a circular colour scale, nodes sorted by number or by a node parameter), an animated phase circle with the order-parameter arrow, and an animated profile along a chain. The app counts frames per oscillation and warns when the whole run is too coarse to trust, with a button to load a shorter time range in full detail.
- **Discrete maps**: x[n+1] = f(x[n]) (logistic, Hénon, standard map, population models with non-overlapping generations). Iterates as points, the attractor, and a cobweb diagram for 1D maps. Checks include the period of the attracting cycle and the Lyapunov exponent per iteration; fixed points are classified by |λ| < 1.
- **Explore**: one slider per parameter; re-solves about 150 ms after you stop dragging.
- **Validate against the paper**: up to three independent checks, shown as a live "2/3 match paper" chip. Each check measures one quantity: a peak or its time, a value at a time, a stated equilibrium, a period or frequency, an amplitude, a growth or decay rate, a time average or RMS, the speed of a travelling front (PDEs), or the largest Lyapunov exponent (ODEs). A time window skips transients.
- **Why did it fail?** A button under each failed check runs the model again to test five possible reasons: sliders you moved, the app's own solver, rounding of the printed parameters, the starting values, and the paper's own time-step method. It can say "Rounding of Cd can explain this. At Cd = 0.67 (prints as 0.7), all 3 checks pass." The check still counts as failed.
- **Where each number came from**: every checked number is labelled "in the text", "check the number" (quote found without it, or the number on the page without the quote), "scanned page", "from a figure" or "not found". Figure readings are compared with a range, and they and unsourced numbers never count in the score.
- **Chaos mode**: if the motion is chaotic, the plot marks the time after which nothing can be compared with the paper, later values are "not comparable" (no pass, no fail), and the Checks tab lists what still can be compared: the Lyapunov exponent, the highest and lowest values, and the main frequency.
- **Saved sessions**: work is saved in the browser as you go and survives a refresh. The home page lists the last 20; click the logo to get there.
- **Pins**: named slider positions, one click to return to each.
- **Save file**: one `.specphys.json` with the model, sliders, pins and results. Anyone can open it with **Open file**, without an access code or credits.
- **Checked papers**: a small library on the home page. A person compared each model with its paper. Opening one needs no access code and costs nothing.
- **Tables from the paper**: a printed table of values is compared row by row and counted as a pass/fail check.
- **Fair tolerances**: the number of digits the paper printed sets a minimum tolerance, so "0.37" is not held to 0.1%.
- **Sanity checks with no paper value needed**: quantities the equations conserve (S + I + R, energy, total heat) must stay constant, and populations or concentrations must stay non-negative. These catch sign errors and missing terms even when the paper's number still matches. For PDEs, a grid-refinement check re-solves on a finer grid on request.
- **Overlay the paper's own curves**: a figure digitised by Claude or a fitted formula printed in the paper, drawn over the simulation with a curve-error score.
- **Stability analysis**: fixed points found from the extracted equations, classified from the exact Jacobian's eigenvalues, marked on the phase plots, updated as you move sliders.
- **Ask about the model**: questions answered by Claude using the spec and the numbers currently on screen.
- **Source citations**: every parameter, initial value, assumption and paper check carries the page, label ("Eq. (4)", "Table 2") and a short verbatim quote it came from. The backend looks each quote up in the PDF's own text and marks it as found on that page, found on another page (corrected), or not found. Each item gets a coloured badge in the drawer; clicking it opens the PDF beside the drawer at that page with the quote highlighted. Edited values show the paper's original value next to the badge.
- **Paper summary**: Details has a Paper tab that explains the whole paper, not only its model: question, background, method, main results, every figure and table, the limits the authors state, the conclusion, and which parts of the paper the app simulates or leaves out. Statements carry the same page badges, checked against the PDF. It comes from the same Claude call, is written for refused papers too, and can never fail an extraction: unusable parts are dropped and counted.
- **Unit and dimension check**: before every simulation the backend parses the declared units (pint) and checks every term of every equation, profile, noise term, Hamiltonian, eigenproblem and paper check: added terms must share a dimension and a scale, rates must have units of [state]/[time], exp/sin arguments must be dimensionless, a period must be a time. Problems are warnings in a Units panel, never errors: "1/h added to 1/day, a factor of 24 is missing", or "the paper's 38.4 h is 1.6 day". Time and space units are inferred from the equations when the spec does not give them. A "Suggest dimensionless form" button lists the Buckingham π groups (R0 = beta/gamma, b²L/g), the natural time scales, and a stiffness warning when they span more than 10³.
- **Lab-bench sliders**: each shows the symbol, a typed value with units, the range, a tick at the paper's value, and critical values (the paper's in brass above the track, the computed one below it once that check has run). Every changed value has its own revert button; Reset returns to the paper's values even after a default was edited. The Edit tab lists each edit with its own revert.
- **Two themes**: "Cherenkov Observatory" (dark, default) and "Sunlit Lab Notebook" (light), shared by the app, every plot and fullscreen. Fonts are bundled, so it looks the same offline.
- **Correct**: edit equations, ranges and checks in the browser; tick off assumptions as reviewed; export the corrected spec.
- **Refuse honestly**: if the paper's model is outside what the app can simulate (PDEs in 2D or 3D, delays that depend on the state, agent-based models, random jump processes), it says so instead of forcing one.
- **Measure it**: an evaluation harness scores extraction against hand-checked answers.

## Results on test papers

| Paper | Checks against the paper | Result |
|---|---|---|
| Lorenz 1963, *Deterministic Nonperiodic Flow* | first peak of Z (48.3), its time (0.45), steady state Z = 27 | **3/3**, all within 0.2% |
| Prodanov 2021, SIR model (Fig. 2) | peak of i (5.81) | **1/1**, <0.1% |
| Kermack & McKendrick 1927, Bombay plague | time of peak deaths (17 wk), peak height (890/wk), fitted curve | **1/2** + curve "fair" (5.4%): the exact ODE is skewed while the paper's 1927 fit is a symmetric approximation, so the peak comes out 6% higher. The app shows this instead of hiding it. |
| Makhtoumi, 1D heat equation in a rod | | refused before v2.6 (PDE); now in scope, re-extract to simulate it |
| Built-in heat equation (Fourier solution) | midpoint value at t = 1, profile at t = 0.5 | **1/1**, 0.008%; profile curve error 0.0% |
| Built-in vibrating string (d'Alembert) | pulse arrival time and height at x = 0.8 | **2/2**, within 0.5%; energy conserved to 1%; grid converged |
| Built-in Van der Pol oscillator (mu = 1) | period 6.6633, amplitude 2.0086 | **2/2**, within 0.01% |
| Built-in logistic map (r = 3.2) | cycle period 2, upper cycle point 0.7995, fixed point 1 − 1/r | **3/3**, exact |
| Built-in Hénon map (a = 1.4, b = 0.3) | Lyapunov exponent 0.4192, fixed point 0.6314 | **2/2**, 0.65% and 0.01% |
| Logistic map thresholds | first period doubling r = 3, onset of chaos r∞ = 3.5699 | **2/2**: 2.999947 and 3.569946 (Feigenbaum: 3.5699456) |
| Hutchinson delayed logistic | equilibrium K; Hopf at rτ = π/2 | **2/2**: 1.000, τ = 1.570806 (π/2 = 1.570796) |
| Mackey-Glass (β = 0.2, γ = 0.1, n = 10) | equilibrium 1; Hopf at τ = 4.7082 (linearisation) | **2/2**: 1.000, τ = 4.708225 |
| Langevin (Ornstein-Uhlenbeck), 1000 paths | mean 2e⁻¹ at t = 1, stationary variance σ²/2θ = 0.125 | **2/2**, within 2% and 3% (sampling error) |
| Brownian particle in a trap, 1000 paths | equipartition ⟨v²⟩ = kT, ⟨x²⟩ = kT/ω² | **2/2**, within 3% |
| Quantum harmonic oscillator | E₀ = 0.5, E₄ = 4.5 (ħω(n + ½)) | **2/2**, error 1e-13 |
| Hydrogen atom, radial equation | E₁ = −0.5, E₂ = −0.125 hartree | **2/2**, error 4e-8 (outer wall at r = 80) |
| Cantilever beam (clamped-free) | ω₁ = 3.5160, ω₂ = 22.034 | **2/2**, error 2e-7 |
| Euler buckling (pinned-pinned) | P_cr = π² = 9.8696, 4π² | **2/2**, error 3e-10 |
| Integrate-and-fire threshold | rheobase RI = V_th − E_L = 15 mV | **1/1**: 15.0001 |
| Built-in bouncing ball (h = 1 m, e = 0.8) | first impact 0.4515 s, rest (Zeno) time 4.0637 s | **2/2**, 1e-7 and 6e-7 relative |
| Built-in integrate-and-fire neuron | firing rate 1/(τ ln 4) = 0.072135 /ms, first spike 13.863 ms | **2/2**, 1e-9 relative |
| Built-in Hamiltonian pendulum (90° release) | exact period 4K(1/2) = 7.4163, amplitude π/2 | **2/2**, within 0.0001% |
| Built-in Hénon-Heiles (Hénon and Heiles 1964) | escape energy 1/6 (energy of the saddles) | **1/1**, exact; energy error 2e-7 over t = 3000 |
| Built-in Kuramoto model (N = 200, K = 2Kc) | order parameter r = √(1 − Kc/K) = 0.7071 | **1/1**: 0.7070 |
| Built-in spring chain (16 masses, mode 3) | period 11.4798 s, amplitude 0.5264 m | **2/2**, energy conserved to 1e-7 |
| Built-in FPUT chain (1955) | starting energy 0.077; recurrence after 157 periods | **1/2**: the converged recurrence is 146.5 periods. A leapfrog scheme with the report's step, dt² = 1/8, gives 156.8, so the published time most likely carries a time-step error. |
| Built-in Fisher-KPP front | front speed 2√(Dr) = 2 | **1/1**, 2.8% (the front approaches the minimal speed slowly, as theory says); grid converged |

Evaluation harness on the saved specs: 14/15 criteria (`python -m scripts.eval`). The one miss is the heat-rod spec saved before PDE support, which still says "not extractable"; re-extracting the paper live clears it.

### The Supersonic Man (skydive from 40 km)

Byrne, Lewis, Dangerfield and Walton, Journal of Physics Special Topics (University of Leicester). Extracted in one attempt with claude-opus-5-5; 14 of 14 quotes found on the cited page.

| Check | Paper | Simulation | Result |
|---|---|---|---|
| Maximum speed | 444.8 m/s | 443.4 m/s | matches (0.32%) |
| Peak Mach number | 1.5 | 1.504 | matches (0.28%) |
| Time of maximum speed | 60 s | 58.7 s | differs (2.2%, tolerance 1.7%) |

The failed check is left failing. An independent solution also gives 58.7 s. The paper describes "an iterative simulation in R" without a time step; a fixed 1 s loop gives 59 s, and counting steps from 1, as R does, would give 60. Rounding is a second candidate: the paper prints the drag coefficient as 0.7, and at 0.67, which also rounds to 0.7, all three checks pass (the "Why did it fail?" button finds this in 18 runs). That depends on the 1% tolerance the extraction gave the top speed. A second extraction gave none, so the app held it to 0.2%; two checks then fail and need different Cd values (0.696 and 0.67), and the app calls rounding only a partial reason. Neither explanation is proven.

This run also exposed four problems, all fixed in v3.8a.1: exports kept a "verified" quote on values changed with a slider, a quote could be green without containing its number, tolerances set by the paper's own rounding were called loose, and physical constants written as bare numbers raised misleading unit mismatches.

## Architecture

```mermaid
flowchart LR
    PDF[Paper PDF] --> EX["/extract"]
    subgraph Backend [FastAPI backend]
        EX -->|PDF as document block + tool schema| C[Claude API]
        C -->|submit_model_spec tool call| V{Pydantic + safe parser}
        V -->|error fed back, up to 3 attempts| C
        V -->|valid spec| S["/simulate"]
        S --> P[AST whitelist parser] --> L[SymPy lambdify] --> SOL[SciPy solve_ivp]
        SOL --> VAL[checks + curve overlay vs paper]
        P --> FP[exact Jacobian + fixed points]
        ASK["/ask"] -->|spec + current numbers| C
    end
    S <-->|spec + slider values / trajectories, checks, fixed points| FE[React + Plotly frontend]
    FE -->|question| ASK
```

## Design decisions

**Claude never writes code that runs.** It returns a JSON spec through a tool whose schema is generated from the Pydantic models. Equations are strings, parsed by walking Python's AST against a whitelist (numbers, declared names, arithmetic, a fixed set of math functions). There is no `eval`, `sympify` or `parse_expr` on model text anywhere. A malicious equation like `__import__('os').system(...)` is rejected before anything executes.

**Validate the AI's output, don't trust it.** Every spec is schema-checked, test-compiled and test-solved before the user sees it. Failures go back to Claude and it gets two chances to fix them. All errors are found in one pass, even across equations when the schema already failed, and each is one line: where, what was sent, what is wrong, what to do. Claude answers with a patch (`equations[1].rhs = ...`) instead of the whole spec; patches are plain data and the result goes through every check again. A spec that is valid but blows up at its default values is questioned once, never thrown away. The UI shows what was fixed.

**The check is against the paper, not against itself.** Two failure modes showed up in testing and are now blocked:
- On the SIR paper, the model once *computed* its own expected value from the paper's formula. Comparing a simulation with a formula derived from the same equations always passes and proves nothing. The prompt now requires a number printed in the paper.
- On Kermack-McKendrick, the model knew its result would be 6% off and set a 10% tolerance so it would pass anyway. Tolerances above 5% now need a written reason, are flagged in the UI, and the prompt says a known mismatch belongs in the confidence note.

**One number is not proof.** A run on the Kermack paper matched the peak's timing while getting its size wrong by 25x, and still showed a green tick. So specs carry up to three independent checks, plus optional curves from the paper, and the chip shows how many match.

**Stability is computed, not asked for.** Fixed points come from numeric root finding seeded along the simulated trajectory (and its mirror image, which finds symmetric partners like Lorenz's C+ and C-). The Jacobian is exact (SymPy), so classification is reliable, and a stated equilibrium can be checked without depending on chaos or the transient.

**PDEs reuse the ODE machinery.** A 1D PDE is turned into a large ODE system by central finite differences in space (method of lines): Dirichlet ends are prescribed, Neumann ends use a ghost node so the slope is exact, periodic ends wrap. The system is stiff, so it is solved with BDF and a sparse Jacobian pattern (each grid point only talks to its neighbours). Every rhs, initial profile and boundary value goes through the same safe parser. Checked against exact solutions: heat equation to 3e-5, wave equation to 2e-4.

**Eigenproblems: Chebyshev collocation, with the conditioning limit stated.** The eigenfunction is represented by its values at Chebyshev points and d/dx by the Chebyshev differentiation matrix, so the problem becomes a matrix pencil A v = λ B v; boundary conditions replace the first and last rows (two at each end for 4th order) and the infinite eigenvalues those rows create are dropped. For smooth coefficients this converges spectrally: the particle in a box and the harmonic oscillator come out to 1e-11 to 1e-13 at 160 points, where finite differences would give about 1e-4. Fourth-order problems hit a real limit: the 4th-derivative matrix grows like N⁸, so a cantilever at 160 points was off by 1% and failing its refinement check; accuracy peaks around 24 to 32 points (1e-9) and degrades beyond, so 4th order defaults to 32 points and is capped at 64. Two sanity checks always run (each solve takes milliseconds): refinement against 1.5× the points, and for Sturm-Liouville problems the oscillation theorem (mode n has n − 1 nodes), which catches spurious or mis-ordered modes. A discontinuous potential (finite square well) correctly fails the refinement check.

**Delays: method of steps; Hopf points by linear growth.** The run is cut into pieces no longer than the shortest delay, so every delayed value is already known (from the history or an earlier piece's dense output); it reproduces the exact piecewise-polynomial solution of x' = −x(t−1) to 1e-16. `lag(x, tau)` is only parsed in delay models, its first argument must be a state and its delay may only use parameters and numbers. A first threshold search using the amplitude of oscillations landed 2 to 4% below the Hopf points, because just below a Hopf point oscillations die away very slowly. Measuring the growth rate of small oscillations (started 0.01% off equilibrium) instead gives Re λ, whose sign flips exactly at the threshold; with a 1% offset the Hill nonlinearity of Mackey-Glass (n = 10) still shifted it by 0.1%.

**Stochastic: Milstein, common random numbers, honest tolerances.** All paths advance together in numpy; SymPy derives the Milstein correction ½g g′(dW² − dt), which makes the scheme strongly first order (tested path by path against the exact geometric Brownian motion rebuilt from the same random numbers). The seed fixes the noise, so moving a slider changes the curves smoothly and runs are reproducible. Ensemble checks carry sampling error (about 1 to 2% with 1000 paths: 8 seeds gave a stationary variance of 0.1240 ± 0.0019 against 0.125), so they use 5% tolerances. The non-negative check looks at every path, not the mean.

**Sweeps run in worker processes, and thresholds are found, not eyeballed.** Runs at different parameter values are independent, so they are split into chunks and spread over up to 4 worker processes; each chunk rebuilds the spec from JSON (so every expression still goes through the whitelisted parser) and results stream back as newline-delimited JSON. A threshold search does a first pass of 24 to 200 runs, takes the first crossing in the requested direction, and bisects it to 1e-5 of the range; the bracket's half-width is reported as the search's own uncertainty. Near a bifurcation systems settle slowly, so a check can ask for longer runs; inside chaos, periodic windows can fake a crossing, so the onset-of-chaos check uses a dense first pass (100 samples on [3.5, 3.6]; with 24 samples on a wider range it landed in a window at 3.583). Workers are started with `spawn`, not `fork`: forked workers inherited the server's socket and kept port 8000 busy after Ctrl+C.

**Network sums are never written out.** An indexed equation is parsed into a small tree of the app's own (same whitelist idea, plus `x[i+1]`, `A[i,j]` and `sum(j, ...)`) and run as NumPy array operations, with no generated code at all. A pair sum whose terms split into an i part and a j part becomes one matrix product, and sin(θj − θi) splits by the addition formula, so all-to-all Kuramoto costs O(N) per step instead of O(N²). Terms that do not split, such as tanh(xj − xi), are evaluated link by link, up to 160,000 links. The tests compare every coupling type with plain Python loops.

**Events are solved exactly, and Zeno is handled.** The solver integrates up to each event (SciPy's root finding locates it), applies the reset, and restarts; the states just before and after are both stored, so a jump is vertical on the plot, not a steep line. Restarting exactly on the event surface would re-detect the same crossing, so each restart first takes a tiny step with detection off, kept to a thousandth of the last gap between events so no event can hide inside it (an earlier version used a fixed step and let the ball fall through the floor once bounces got shorter than it). When the gaps keep shrinking below 1e-7 of the run, events are accumulating at a finite time, and the run stops there with a message. Lyapunov checks are refused for models with events, and the Stability tab warns that fixed points of the flow may never be reached.

**For Hamiltonian systems, Claude writes H, not the equations.** The app derives dq/dt = ∂H/∂p and dp/dt = −∂H/∂q with SymPy, so a sign error or an inconsistent term in the equations of motion is impossible by construction; anything Claude sends as `equations` is replaced. Integration is symplectic: leapfrog when H = T(p) + V(q), implicit midpoint otherwise, each composed into a 4th-order Yoshida scheme. The step is chosen from the measured energy error (error scales as dt⁴, so one correction is usually enough). On a 2000-time-unit pendulum run, energy error is 1.3e-7 against 2.3e-4 for SciPy's RK45. Poincaré crossings are interpolated between integrator steps, not between saved plot points.

**Maps reuse the ODE machinery.** A map is a spec with `kind: "map"` whose equations give the next value instead of a derivative. Parsing, overrides, checks, curves and sanity checks are shared; only the solver (iterate instead of integrate) and the stability rule (|λ| < 1 instead of Re λ < 0, with fixed points from f(x) − x = 0) differ. Peaks are not parabola-refined for maps, because there is nothing between n and n + 1. The cobweb curve f(x) is sampled by the backend, so the browser still never evaluates an equation. Tested against exact results: period doubling 1 → 2 → 4 → 8 at r = 2.8, 3.2, 3.5, 3.56, and λ = ln 2 at r = 4.

**Sanity checks catch what paper checks miss.** In testing, changing the SIR recovery term from `g*i` to `0.8*g*i` (a typical extraction slip) left the paper's peak check passing at 5.81, because the peak happens before recovery matters much. The conservation check on S + I + R failed straight away (drift 20%). Conserved quantities are only declared when the equations as written conserve them exactly, so a failure always means something is wrong.

**Grid refinement is judged on the RMS change, not the worst point.** A steep moving front shifted by a fraction of a cell gives a large difference at one or two points even when the solution is converged (Fisher-KPP: worst point 2.2%, RMS 0.45%, front speed unchanged to 0.3%). A grid that really is too coarse shows up clearly in the RMS (wave at 101 points: 2.7%, at 41 points: 7.5%). The fine run is asked for exactly the same output times as the coarse one, since comparing a moving front at slightly different times would look like a grid error.

**Citations are checked, not trusted.** Claude gives a page, a label and a quote for every value, but a citation that merely looks right is worse than none. After extraction the backend reads the PDF's text with pypdf and searches for each quote: first exactly, then fuzzily (rapidfuzz, score 90 or more), on the cited page first and then outward. Both sides are "squashed" to lower-case letters and digits only (after Unicode NFKC), which makes the match immune to ligatures (U+FB01 becomes "fi"), line-break hyphens, two-column layouts and lost spaces. A fuzzy match is only accepted if every number in the quote also appears in the matched stretch, so "beta = 0.5" is never confirmed by a page that says "beta = 0.3". The check result is an app-only field: it is stripped from Claude's tool schema, and anything Claude sends there is overwritten. A citation that is not found is a warning, never a retry, because quotes taken from typeset equations legitimately fail (math fonts come out of PDFs as junk), which is also why the prompt asks for the sentence around an equation, not its symbols. Claude is told to use the PDF file's page number, not the journal's printed one; when it gets that wrong, the badge shows the corrected page. The browser uses the same squashing to map the hit back onto pdf.js text-layer items, so a quote spanning several lines is highlighted in full. The PDF never leaves the browser after extraction (an object URL), and a spec loaded from JSON can have its PDF attached afterwards (`POST /citations/verify`).

**Units are checked by walking the same expression trees, and only ever warn.** Unit strings are free text from Claude, so they are cleaned first ("per day" → 1/day, "individuals" → a count unit, "time" → a generic time with no fixed scale, "(scaled)" remarks dropped, rad → 1), limited to a small character set and length, and handed to pint, whose parser does not use Python's eval. Each equation is walked with Python's ast (nothing runs), and every term's units are worked out from the declared ones. Two kinds of finding are kept apart: a *mismatch* (dimensions differ: velocity + length) and a *conversion* (same dimension, different scale: 1/day + 1/hour, or a paper value in ms against a model in s), which is the error extracted models make silently and paper checks only catch by luck. Missing time or space units are solved for from the equations with placeholder units (dS/dt = -beta*S*I with beta in 1/day forces T = day), by majority vote over terms; a solution that is not a time (time·kelvin, from a state labelled "individuals / K") is reported rather than used. Initial profiles and boundary values usually hide a scale inside a number (exp(-200*(x-0.3)^2)), so there a mismatch is downgraded to a note. Nothing is sent back to Claude for repair and nothing blocks a run: loose labels on a correct model are common, and the user decides. Running it over the 22 demos found real label problems (a state in "individuals / K", hydrogen's Z in "e", parameters in natural units with no units given); those were fixed and every demo now checks clean, which the tests enforce.

**Dimensionless groups come from the null space, then are tidied.** The rescaling helper builds the matrix of base-dimension exponents of the parameters and takes its rational null space (SymPy), scales each vector to integers, and reduces the basis greedily towards small exponents, so it returns c²/(m·k) and b²·L/g rather than an arbitrary combination. Values use SI-converted magnitudes, so mixed 1/day and 1/h rates still give the right group. Time scales are single parameters (1/gamma) or, only when no single parameter makes one, pairs (sqrt(L/g)). It only suggests; it never rewrites the spec.

**Brass always means "compare against this".** Thresholds, eigenvalue levels and the paper's own values are brass in every plot and on the sliders, and no data series uses that color. Pass and fail stay green and red, so an alert never reads as a failed check. All plots build their layout in `lib/plotLayout.ts` from the palettes in `theme.ts`.

**The drawer docks instead of covering.** From 1200 px wide the plot shrinks to make room. Below that the drawer lies over the plot but stops at the slider rail, and on a phone it sits under the sliders. Plotly only follows window resizes, so `Plot.tsx` watches its own container.

**A threshold result is kept only while it is still true.** The search overrides the varied parameter, so moving that slider keeps the result; changing anything else, or the model, drops it from the match count.

**A citation must contain the number it backs.** A quote can be real and still stop short of the value. After locating a quote the backend looks for the number in it (thousands separators, powers of ten, fractions, percentages and rounding included, reference marks like [4] ignored) and shows "found, but does not contain this value" when it is missing. Editing a value takes its badge off green, and an exported file carries the paper's own spec next to the edited one, so it can always be compared and reset.

**Peaks are refined, not read off the grid.** Peak values and times use a 3-point parabola fit around the grid maximum, so a coarse output grid isn't reported as model error.

**Works across models.** Newer models (e.g. Claude Sonnet 5.5) reject forced `tool_choice`, so the extractor uses `auto` and treats a text-only reply as a repairable attempt.

**The browser never evaluates equations.** Every slider move sends the spec plus overrides to `/simulate`. Requests are debounced and older in-flight requests are cancelled, so a fast drag never shows stale results.

**A diagnosis is not an excuse.** It says "can explain", never "caused by", because finding values that would work does not show that the paper used them. The check stays failed, the sentences are templates filled with computed numbers (Claude is not asked), and a value that fixes one check by breaking another is marked "only partly". The rounding test needs the number exactly as printed, since 0.7 allows 0.65 to 0.75 and 0.70 allows far less, so the spec stores it as text, or it is read from the source quote. Values the extraction marked exact are varied only if they have decimals, only after the others, and the answer then says "this holds only if it was rounded". Whole numbers below 10 are never varied: reading l = 2 as 2 ± 0.5 would explain almost anything.

**How rounding is searched.** Each value is moved to both ends of its interval, which gives the slope of every check. A linear program then finds the smallest change that puts all checks inside their tolerances, and the true model is run at that point to confirm it. The limit is 100 runs or 40 seconds.

**Claude does not choose how strict a check is.** Three uploads of the same paper gave its top speed a tolerance of 1%, 0.2% and 0.2%, and so different scores for one simulation. After an extraction the app now sets it from the printed digits (twice the rounding, at least 0.2%). Claude's value is kept only for numbers without digits, for ones the paper calls approximate (above 5%, with a reason), and for checks with their own error, such as Lyapunov exponents and noisy ensembles.

**Freedom weakens an explanation.** The rounding search moves as few values as possible. If it needs two or more, and at least as many as there are failed checks, it says "weak evidence": with that much freedom almost anything fits.

**"Not comparable" cannot hide a failure.** A late value is set aside only if a second run, started about one input rounding away, parts from the first for good, *and* the largest Lyapunov exponent is positive on both halves of the run, *and* the motion does not simply blow up or come to rest. A late value that happens to match is set aside too. The time is measured from the two runs, not taken from the formula ln(gap/start)/exponent, because growth is uneven: for Lorenz the formula gives 15 and the runs part at 22.6.

**Sliders stay quick.** The test needs a second run and an exponent (about 1 to 4 seconds for Lorenz), so the plot is drawn first and the test follows once the sliders are still.

**A shared file proves nothing by itself.** Anyone can edit JSON, so the server validates the model again, saved scores are shown as "saved, not rerun" until the simulation has run, and every "quote found in the PDF" is dropped until the PDF is attached. The PDF is not in the file, because most papers are copyrighted; its SHA-256 is, so attaching a different version gives a warning.

**Sessions stay in the browser (IndexedDB).** That needs no accounts or database, and papers stay on the user's computer. The price: no sync between devices, and clearing the browser's site data deletes them. Above 20 sessions, demos and opened files are dropped before papers, because an extraction costs credits.

**The library is files in git, not uploads.** `python -m scripts.add_library FILE.specphys.json ../papers/x.pdf --url LINK` checks the quotes against the PDF, runs the model, prints every equation and number, and asks a person to confirm each group. One "no" and nothing is written. Failing checks are allowed and shown, with a note saying why. A test reruns every entry and compares its score, so a solver change cannot silently make the page wrong. Entries hold short quotes, a link and the PDF's hash, never the PDF.

**A stuck solve can't hang the server.** Each solve has a wall-clock limit (`SOLVE_TIMEOUT_S`, default 10 s) checked inside the right-hand-side function, with a hint to mark the system as stiff.

## Limitations

- ODEs (with events, constant delays or Itô noise), Hamiltonian systems (time-independent H), PDEs in one space dimension, discrete maps, and linear eigenvalue problems in one variable (no nonlinear or 2D eigenproblems, no eigenvalue-dependent boundary conditions). State-dependent delays, jump processes (Gillespie) and 2D PDEs are not supported. 2D/3D PDEs, delay equations, stochastic models and models with indexed sums over N units are out of scope (the last can work if Claude writes out a small N explicitly).
- The PDE solver uses central differences, which suit diffusion and smooth waves. Strongly advection-dominated problems or shocks (e.g. inviscid Burgers) would need upwind or shock-capturing schemes, which are not implemented.
- Physical constants written as bare numbers (288, 0.0065) make a unit mismatch undecidable. The check then says it cannot tell, in one "unnamed constants" item, rather than calling the equation wrong; a real mistake in the same term would be reported the same way.
- The unit check is only as good as the declared unit strings: unknown or "scaled" units are skipped (and counted), and a number in an equation is assumed dimensionless, so units hidden inside literals show up as notes at best. It cannot tell Hz from rad/s (pint treats both as 1/s), so it only adds a note when a check's metric and unit string disagree about 2π.
- Citation checks need a text layer. Scanned PDFs get a banner and every badge stays unverified; quotes copied from typeset equations, figure labels or garbled tables are usually reported as not found even when they are right. A found quote shows where a value is stated, not that it was transcribed correctly, so the value itself still needs a look. Built-in demos carry no citations.
- A few matching numbers do not prove the whole extraction is right, which is why assumptions are listed for review and sanity checks run on every solve.
- Lyapunov exponents are computed from a single trajectory over the run; short runs give rough values, so give them a looser tolerance.
- "Why did it fail?" covers single printed numbers, not tables, curves or thresholds. The rounding search assumes the checks respond smoothly, so in a chaotic model it can miss an explanation. Specs extracted before v4.1a do not hold the printed digits, and the test says so.
- The number labels cover single printed values and thresholds, not whole tables or curves. Claude itself says whether a number was read off a figure. Two uploads can still pick different checks, so scores can differ even with fixed strictness.
- Chaos mode covers ODEs without events, maps and Hamiltonian models, not delay, noise, network or PDE models. A run too short to show chaos counts as regular. Input precision is taken as at worst 1 part in 1000: coarser inputs change the model itself, which is what the rounding test is for.
- Chaotic systems can only be validated on early-time or statistical quantities.
- Extraction quality depends on the paper. Papers that never state a concrete parameter set get medium or low confidence and more assumptions.

## Deploy (Google Cloud Run)

`./deploy.sh` builds one container (FastAPI serving the API and the built website) and puts it online. Run it again after every change. It needs `gcloud`, a project with billing, and `backend/.env`.

- **Access code.** Only `/extract` and `/ask` spend Claude credits, and on a deployed server both need a code, compared in constant time. Demos, sliders, sweeps and checks are open. The server refuses those two calls if it finds itself on Cloud Run with no code set.
- **Secrets** live in Google Secret Manager. They are never in the image, the repository or the upload, and the app runs under its own account that can read those two secrets and nothing else.
- **Limits.** 20 papers and 100 questions a day, one server at most. The daily count is kept in memory and starts again when the server wakes up, so the spending limit in the Claude Console is the real cap.
- **Sleep.** With no visitors the server stops and costs nothing; the first visit then takes a few seconds longer.
- New code: `NEW_ACCESS_CODE=something ./deploy.sh`. Take it offline: `gcloud run services delete specphys --region asia-south1`.

To run it locally with one command: `./start.sh`.

## Setup

Requirements: Python 3.11+, Node 20+ (installed inside WSL/Linux, not the Windows one), an Anthropic API key with credits.

```bash
git clone <this repo> paper-to-sim && cd paper-to-sim

# backend
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your API key in .env
pytest -q                   # all tests should pass, no API calls
uvicorn app.main:app --reload

# frontend (second terminal)
cd frontend
npm install
npm run dev                 # http://localhost:5173
```

`.env` settings:

| Variable | Meaning |
|---|---|
| `ANTHROPIC_API_KEY` | Console API key (starts with `sk-ant-api03-`) |
| `CLAUDE_MODEL` | e.g. `claude-sonnet-5-5` or `claude-opus-5-5` |
| `CORS_ORIGINS` | defaults to `http://localhost:5173` |
| `SOLVE_TIMEOUT_S` | per-solve time limit, default 10 |

### Without API credits

Paste `papers/chat_prompt.md` into a Claude.ai chat with the PDF attached, save the JSON reply, then check it:

```bash
python -m scripts.extract_cli --from-json ../papers/<name>.spec.json
```

and open it in the app with **Load spec (.json)**. The same validation runs either way.

### Citation demo

`backend/tests/fixtures/` has a three-page toy paper written for this project (`cite_demo.pdf`) and a spec extracted from it (`cite_demo.spec.json`). Open the spec with **Open file**, open **Details**, click **Attach the paper PDF** and pick the PDF. Seven badges turn green, one amber (the spec cites p.1, the quote is on p.2) and one grey (a paraphrased quote). The PDF is built to test the matcher: printed page numbers 347 to 349, two columns, a hyphenated line break and a ligature. `paper_demo.spec.json` is the same model with a paper summary, for the Paper tab. Regenerate the PDF with `python -m tests.fixtures.make_cite_demo` (needs `pip install reportlab`).

### Unit-check demo

Open `backend/tests/fixtures/units_demo.spec.json` with **Open file**. It is the citation-demo SIR model with one planted error: gamma is given per hour while beta is per day, and the peak time is in hours. The simulation still runs and matches 0 of 3 checks; **Details → Checks → Units** shows three missing conversions (a factor of 24 twice, and "the paper's 38.4 h is 1.6 day"). **Suggest dimensionless form** gives R0 = beta/gamma = 3 with the units converted.

### Benchmark

```bash
python -m scripts.eval                                   # score saved specs in papers/ (free)
python -m scripts.eval --live --model claude-sonnet-5-5   # extract every PDF live, then score
python -m scripts.eval --rescore                         # score the saved live runs again, free
python -m scripts.eval --live --repeat 3                  # stability of extraction across runs
```

```bash
python -m scripts.add_case ../papers/x.pdf                # add a paper: asks for the facts you read in it
python -m scripts.eval --check                            # what is missing before a live run
```

The report gives a rate and a 95% interval (Wilson) for: valid on the first try and within three, right kind of model, parameter values and printed numbers found, checks passed, units, conservation, quotes found, good papers wrongly refused and unusable papers wrongly accepted. With few papers the intervals are wide, and the report shows it.

`eval/cases_ai.json` holds 10 papers whose facts were read by Claude, not a person. The report counts them apart and says so: Claude also does the extraction, so a mistake it makes both times is not caught. `python -m scripts.fetch_papers` downloads their PDFs. To install a new version from Windows Downloads and deploy it: `./update.sh`.

Expectations live in `backend/eval/cases.json`: only facts checked by hand in each paper (state count, parameter values, initial conditions, how many checks must pass, or that the paper must be refused). Reports go to `backend/eval/results/` as Markdown and JSON, with attempts, tokens and time per paper, and how many citations were found in the PDF text (reported next to the score, not part of it).

### CLI

```bash
python -m scripts.extract_cli ../papers/lorenz1963.pdf --model claude-sonnet-5-5   # live extraction
python -m scripts.extract_cli --from-json ../papers/lorenz1963.spec.json          # check a saved spec
python -m scripts.extract_cli --print-chat-prompt                                 # prompt for Claude.ai
```

## Project layout

```
backend/
  app/
    schemas.py      Pydantic models: the spec Claude must return, API types
    parser.py       AST-whitelist equation parser (no eval)
    solver.py       lambdify + solve_ivp, map iteration, cobweb curve, overrides, timeout
    validation.py   checks vs paper values, peak refinement, printed-digit tolerance, curve and table scoring
    diagnose.py     possible reasons for a failed check
    integrate.py    solve_ivp with tighter tolerances or fixed-step schemes, for the diagnosis
    provenance.py   where a checked number came from, what counts, tolerance from printed digits
    chaos.py        is the motion chaotic, and up to when can it be compared
    metrics.py      period, amplitude, growth rate, averages, front speed, Lyapunov exponent, map cycle period
    eigen.py        eigenvalue problems, Chebyshev collocation, refinement and node checks
    delay.py        delay equations, method of steps
    stochastic.py   SDE ensembles, Milstein scheme
    sweep.py        parameter sweeps (worker processes, streamed), bifurcation points, threshold search
    sanity.py       conservation, non-negativity, energy (Hamiltonian), grid refinement
    hamiltonian.py  symplectic integrator (leapfrog / implicit midpoint, Yoshida 4th order), Poincaré sections
    analysis.py     fixed points, exact Jacobian, stability classification
    pde.py          1D PDEs by the method of lines (finite differences + BDF)
    ask.py          answers grounded in the spec and the current simulation
    extractor.py    Claude call, tool schema, repair loop
    citations.py    checks citation quotes against the PDF text (pypdf + rapidfuzz)
    units.py        dimensional / unit-consistency check (pint), time and space unit inference
    rescale.py      Buckingham pi groups, natural scales, stiffness hint
    prompts.py      extraction rules
    examples/       demo specs served by /examples
  eval/cases.json  hand-checked expectations for the evaluation harness
  scripts/extract_cli.py, scripts/eval.py
  tests/            offline tests (Claude is mocked); fixtures/ has the citation demo paper
frontend/src/
  App.tsx           state, debounced simulation
  citations.tsx     citation context (open a citation, which spec values were edited)
  theme.ts          both palettes, theme switch
  lib/plotLayout.ts shared Plotly layout and axes
  lib/symbols.tsx   beta_1 shown as β with a subscript
  lib/specDiff.ts   list and revert individual edits
  lib/highlight.ts  finds a quote in pdf.js text items, same normalisation as the backend
  components/       loader, progress, sliders, editor, validation card, plots, CitationBadge, PaperPane
docs/screenshots/
papers/             test PDFs (gitignored) and their specs
```

## Screenshots

| | |
|---|---|
| ![Stability](docs/screenshots/v2_stability.png) Fixed points with exact Jacobian and eigenvalues. Drag r below 24.74 and the outer two turn stable. | ![vs Paper](docs/screenshots/v2_vs_paper.png) The paper's printed fitted curve over the exact simulation. |
| ![Checks](docs/screenshots/v2_checks.png) One check matches, one honestly does not. | ![Home](docs/screenshots/v2_home.png) Upload a paper or open a demo. |
| ![Heatmap](docs/screenshots/v26_heatmap.png) Vibrating string: the pulse splits, travels at speed c and flips sign at each fixed end. | ![Surface](docs/screenshots/v26_surface.png) The same solution as a 3D surface. |
| ![Citation](docs/screenshots/v36_citation.png) Clicking a parameter's badge opens the PDF at its page with the quote highlighted. | ![Not found](docs/screenshots/v36_not_found.png) A paraphrased quote is not confirmed: grey badge, and the pane says so. |
| ![Dark](docs/screenshots/v38_dark_docked.png) Dark theme, docked drawer: paper and computed thresholds on the slider. | ![Light](docs/screenshots/v38_light_citation.png) Light theme with the citation viewer. |
| ![Units](docs/screenshots/v37_units.png) A rate per hour mixed with rates per day: the run still happens, matches nothing, and the Units panel says why. | |
| ![Cobweb](docs/screenshots/v32_cobweb.png) Logistic map at r = 3.9: the cobweb never settles. | ![Hénon](docs/screenshots/v32_henon.png) The Hénon strange attractor with its two saddle fixed points. |
| ![Oscillator](docs/screenshots/v35_oscillator.png) Quantum harmonic oscillator: each state drawn at its energy in the potential. | ![Cantilever](docs/screenshots/v35_cantilever.png) Cantilever beam mode shapes. |
| ![Mackey-Glass](docs/screenshots/v34_mackey_glass.png) Mackey-Glass sweep over the delay: steady, then a cycle from τ = 4.7, period doubling, chaos. | ![Langevin](docs/screenshots/v34_langevin.png) Langevin velocity: ensemble mean, ±1σ band and sample paths. |
| ![Paper tab](docs/screenshots/v39_paper_tab.png) The Paper tab: a summary of the whole paper; each badge opens the PDF at the quoted line. | |
| ![Kuramoto nodes](docs/screenshots/v39_kuramoto_nodes.png) Kuramoto oscillators sorted by natural frequency: the locked group in the middle, drifters at both ends. | ![Phase circle](docs/screenshots/v39_phase_circle.png) The same run on the phase circle; the arrow is the order parameter r. |
| ![Bifurcation](docs/screenshots/v33_bifurcation.png) Logistic-map bifurcation diagram: 200 runs in about 2 s. | ![f-I](docs/screenshots/v33_fI.png) Integrate-and-fire firing rate against input; zero below the 15 mV threshold. |
| ![Ball](docs/screenshots/v32_ball.png) Bouncing ball: exact impacts, vertical velocity jumps, stops at the Zeno time 4.06 s. | |
| ![Poincaré](docs/screenshots/v32_poincare.png) Hénon-Heiles at E = 1/8: a chaotic orbit scatters over the section. | ![Energy](docs/screenshots/v32_energy.png) Energy error stays at 3e-8 for the whole run. |
| ![Sanity](docs/screenshots/v31_sanity.png) A wrong recovery term: the paper's peak still matches, but S + I + R is no longer conserved. | ![Refine](docs/screenshots/v31_refine.png) Fisher-KPP front with the grid-refinement check. |
| ![Mismatch](docs/screenshots/lorenz_mismatch.png) Leave the paper's parameters and the checks fail, as they should. | ![Refusal](docs/screenshots/refusal.png) A PDE paper is refused with the reason. |
