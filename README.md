# Paper-to-Simulation

Upload a physics paper. Claude reads it, extracts the core model (a system of ODEs or a PDE in one space dimension), and the app turns it into a live simulation with sliders, then checks the result against numbers the paper reports.

Built for the Claude Builder Club.

![Lorenz 1963 extracted, validated against the paper, with its fixed points marked](docs/screenshots/v2_lorenz_3d.png)

## Why

Reading a paper tells you what the authors found for the parameters they picked. To actually explore the model (what happens if damping doubles, where chaos sets in) you have to rebuild it yourself: find the equations, sort parameters from state variables, guess missing values, write solver code, and check you got it right. That takes hours per paper, so most students skip it.

This app does the rebuild in about a minute and, more importantly, shows its work: every guessed value is listed, and the simulation is compared against a number printed in the paper.

## What it does

- **Extract**: send the PDF to Claude, get back a structured model spec (states, parameters with slider ranges, equations, assumptions, checks against the paper, optional curves from the paper, a confidence level).
- **Simulate**: solve it with SciPy; time series, phase space in 2D or 3D, fullscreen.
- **1D PDEs**: heat, wave, advection-diffusion, reaction-diffusion and similar, solved by the method of lines. Heatmap (x against t), an animated profile with a time scrubber, a 3D surface, and a probe that plots any point over time.
- **Parameter sweeps**: run the model at up to 200 values of one parameter (in parallel, streamed into the plot as they finish) and draw a bifurcation diagram or any measured quantity against the parameter, e.g. the logistic-map tree or a neuron's firing rate against input.
- **Threshold checks**: when a paper reports a critical parameter value (an epidemic threshold, a Hopf point, the onset of chaos, a firing threshold), the app finds where the measured quantity crosses its level by a coarse sweep plus bisection and compares with the paper.
- **Events (impacts, spikes, switches)**: an ODE can carry events that fire when a condition crosses zero and reset states (v → −e·v, V → V_reset). Jumps are exact, Zeno pile-ups (a bouncing ball's infinitely many bounces) are detected and stop the run cleanly, and checks can measure event counts, rates, intervals and times.
- **Hamiltonian systems**: Claude writes only H(q, p); the app derives the equations of motion and integrates them with a 4th-order symplectic method, so energy stays conserved over long runs. Poincaré sections for 2+ degrees of freedom, an energy-error plot, and an automatic energy check.
- **Discrete maps**: x[n+1] = f(x[n]) (logistic, Hénon, standard map, population models with non-overlapping generations). Iterates as points, the attractor, and a cobweb diagram for 1D maps. Checks include the period of the attracting cycle and the Lyapunov exponent per iteration; fixed points are classified by |λ| < 1.
- **Explore**: one slider per parameter; re-solves about 150 ms after you stop dragging.
- **Validate against the paper**: up to three independent checks, shown as a live "2/3 match paper" chip. Each check measures one quantity: a peak or its time, a value at a time, a stated equilibrium, a period or frequency, an amplitude, a growth or decay rate, a time average or RMS, the speed of a travelling front (PDEs), or the largest Lyapunov exponent (ODEs). A time window skips transients.
- **Tables from the paper**: a printed table of values is compared row by row and counted as a pass/fail check.
- **Fair tolerances**: the number of digits the paper printed sets a minimum tolerance, so "0.37" is not held to 0.1%.
- **Sanity checks with no paper value needed**: quantities the equations conserve (S + I + R, energy, total heat) must stay constant, and populations or concentrations must stay non-negative. These catch sign errors and missing terms even when the paper's number still matches. For PDEs, a grid-refinement check re-solves on a finer grid on request.
- **Overlay the paper's own curves**: a figure digitised by Claude or a fitted formula printed in the paper, drawn over the simulation with a curve-error score.
- **Stability analysis**: fixed points found from the extracted equations, classified from the exact Jacobian's eigenvalues, marked on the phase plots, updated as you move sliders.
- **Ask about the model**: questions answered by Claude using the spec and the numbers currently on screen.
- **Correct**: edit equations, ranges and checks in the browser; tick off assumptions as reviewed; export the corrected spec.
- **Refuse honestly**: if the paper's model is outside what the app can simulate (PDEs in 2D/3D, stochastic, delay equations), it says so instead of forcing one.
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
| Integrate-and-fire threshold | rheobase RI = V_th − E_L = 15 mV | **1/1**: 15.0001 |
| Built-in bouncing ball (h = 1 m, e = 0.8) | first impact 0.4515 s, rest (Zeno) time 4.0637 s | **2/2**, 1e-7 and 6e-7 relative |
| Built-in integrate-and-fire neuron | firing rate 1/(τ ln 4) = 0.072135 /ms, first spike 13.863 ms | **2/2**, 1e-9 relative |
| Built-in Hamiltonian pendulum (90° release) | exact period 4K(1/2) = 7.4163, amplitude π/2 | **2/2**, within 0.0001% |
| Built-in Hénon-Heiles (Hénon and Heiles 1964) | escape energy 1/6 (energy of the saddles) | **1/1**, exact; energy error 2e-7 over t = 3000 |
| Built-in Fisher-KPP front | front speed 2√(Dr) = 2 | **1/1**, 2.8% (the front approaches the minimal speed slowly, as theory says); grid converged |

Evaluation harness on the saved specs: 14/15 criteria (`python -m scripts.eval`). The one miss is the heat-rod spec saved before PDE support, which still says "not extractable"; re-extracting the paper live clears it.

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

**Validate the AI's output, don't trust it.** Every spec is schema-checked, test-compiled and test-solved before the user sees it. Failures go back to Claude with the exact error (e.g. "unknown symbol `mu` in equation for dI/dt") and it gets two chances to fix them. The UI shows what was fixed.

**The check is against the paper, not against itself.** Two failure modes showed up in testing and are now blocked:
- On the SIR paper, the model once *computed* its own expected value from the paper's formula. Comparing a simulation with a formula derived from the same equations always passes and proves nothing. The prompt now requires a number printed in the paper.
- On Kermack-McKendrick, the model knew its result would be 6% off and set a 10% tolerance so it would pass anyway. Tolerances above 5% now need a written reason, are flagged in the UI, and the prompt says a known mismatch belongs in the confidence note.

**One number is not proof.** A run on the Kermack paper matched the peak's timing while getting its size wrong by 25x, and still showed a green tick. So specs carry up to three independent checks, plus optional curves from the paper, and the chip shows how many match.

**Stability is computed, not asked for.** Fixed points come from numeric root finding seeded along the simulated trajectory (and its mirror image, which finds symmetric partners like Lorenz's C+ and C-). The Jacobian is exact (SymPy), so classification is reliable, and a stated equilibrium can be checked without depending on chaos or the transient.

**PDEs reuse the ODE machinery.** A 1D PDE is turned into a large ODE system by central finite differences in space (method of lines): Dirichlet ends are prescribed, Neumann ends use a ghost node so the slope is exact, periodic ends wrap. The system is stiff, so it is solved with BDF and a sparse Jacobian pattern (each grid point only talks to its neighbours). Every rhs, initial profile and boundary value goes through the same safe parser. Checked against exact solutions: heat equation to 3e-5, wave equation to 2e-4.

**Sweeps run in worker processes, and thresholds are found, not eyeballed.** Runs at different parameter values are independent, so they are split into chunks and spread over up to 4 worker processes; each chunk rebuilds the spec from JSON (so every expression still goes through the whitelisted parser) and results stream back as newline-delimited JSON. A threshold search does a first pass of 24 to 200 runs, takes the first crossing in the requested direction, and bisects it to 1e-5 of the range; the bracket's half-width is reported as the search's own uncertainty. Near a bifurcation systems settle slowly, so a check can ask for longer runs; inside chaos, periodic windows can fake a crossing, so the onset-of-chaos check uses a dense first pass (100 samples on [3.5, 3.6]; with 24 samples on a wider range it landed in a window at 3.583). Workers are started with `spawn`, not `fork`: forked workers inherited the server's socket and kept port 8000 busy after Ctrl+C.

**Events are solved exactly, and Zeno is handled.** The solver integrates up to each event (SciPy's root finding locates it), applies the reset, and restarts; the states just before and after are both stored, so a jump is vertical on the plot, not a steep line. Restarting exactly on the event surface would re-detect the same crossing, so each restart first takes a tiny step with detection off, kept to a thousandth of the last gap between events so no event can hide inside it (an earlier version used a fixed step and let the ball fall through the floor once bounces got shorter than it). When the gaps keep shrinking below 1e-7 of the run, events are accumulating at a finite time, and the run stops there with a message. Lyapunov checks are refused for models with events, and the Stability tab warns that fixed points of the flow may never be reached.

**For Hamiltonian systems, Claude writes H, not the equations.** The app derives dq/dt = ∂H/∂p and dp/dt = −∂H/∂q with SymPy, so a sign error or an inconsistent term in the equations of motion is impossible by construction; anything Claude sends as `equations` is replaced. Integration is symplectic: leapfrog when H = T(p) + V(q), implicit midpoint otherwise, each composed into a 4th-order Yoshida scheme. The step is chosen from the measured energy error (error scales as dt⁴, so one correction is usually enough). On a 2000-time-unit pendulum run, energy error is 1.3e-7 against 2.3e-4 for SciPy's RK45. Poincaré crossings are interpolated between integrator steps, not between saved plot points.

**Maps reuse the ODE machinery.** A map is a spec with `kind: "map"` whose equations give the next value instead of a derivative. Parsing, overrides, checks, curves and sanity checks are shared; only the solver (iterate instead of integrate) and the stability rule (|λ| < 1 instead of Re λ < 0, with fixed points from f(x) − x = 0) differ. Peaks are not parabola-refined for maps, because there is nothing between n and n + 1. The cobweb curve f(x) is sampled by the backend, so the browser still never evaluates an equation. Tested against exact results: period doubling 1 → 2 → 4 → 8 at r = 2.8, 3.2, 3.5, 3.56, and λ = ln 2 at r = 4.

**Sanity checks catch what paper checks miss.** In testing, changing the SIR recovery term from `g*i` to `0.8*g*i` (a typical extraction slip) left the paper's peak check passing at 5.81, because the peak happens before recovery matters much. The conservation check on S + I + R failed straight away (drift 20%). Conserved quantities are only declared when the equations as written conserve them exactly, so a failure always means something is wrong.

**Grid refinement is judged on the RMS change, not the worst point.** A steep moving front shifted by a fraction of a cell gives a large difference at one or two points even when the solution is converged (Fisher-KPP: worst point 2.2%, RMS 0.45%, front speed unchanged to 0.3%). A grid that really is too coarse shows up clearly in the RMS (wave at 101 points: 2.7%, at 41 points: 7.5%). The fine run is asked for exactly the same output times as the coarse one, since comparing a moving front at slightly different times would look like a grid error.

**Peaks are refined, not read off the grid.** Peak values and times use a 3-point parabola fit around the grid maximum, so a coarse output grid isn't reported as model error.

**Works across models.** Newer models (e.g. Claude Sonnet 5.5) reject forced `tool_choice`, so the extractor uses `auto` and treats a text-only reply as a repairable attempt.

**The browser never evaluates equations.** Every slider move sends the spec plus overrides to `/simulate`. Requests are debounced and older in-flight requests are cancelled, so a fast drag never shows stale results.

**A stuck solve can't hang the server.** Each solve has a wall-clock limit (`SOLVE_TIMEOUT_S`, default 10 s) checked inside the right-hand-side function, with a hint to mark the system as stiff.

## Limitations

- Systems of ODEs, Hamiltonian systems (time-independent H), PDEs in one space dimension, and discrete maps only. 2D/3D PDEs, delay equations, stochastic models and models with indexed sums over N units are out of scope (the last can work if Claude writes out a small N explicitly).
- The PDE solver uses central differences, which suit diffusion and smooth waves. Strongly advection-dominated problems or shocks (e.g. inviscid Burgers) would need upwind or shock-capturing schemes, which are not implemented.
- Units are strings for display; there is no dimensional analysis.
- A few matching numbers do not prove the whole extraction is right, which is why assumptions are listed for review and sanity checks run on every solve.
- Lyapunov exponents are computed from a single trajectory over the run; short runs give rough values, so give them a looser tolerance.
- Chaotic systems can only be validated on early-time or statistical quantities.
- Extraction quality depends on the paper. Papers that never state a concrete parameter set get medium or low confidence and more assumptions.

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

### Evaluation harness

```bash
python -m scripts.eval                                   # score saved specs in papers/ (free)
python -m scripts.eval --live --model claude-sonnet-5-5   # extract every PDF live, then score
python -m scripts.eval --live --repeat 3                  # stability of extraction across runs
```

Expectations live in `backend/eval/cases.json`: only facts checked by hand in each paper (state count, parameter values, initial conditions, how many checks must pass, or that the paper must be refused). Reports go to `backend/eval/results/` as Markdown and JSON, with attempts, tokens and time per paper.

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
    metrics.py      period, amplitude, growth rate, averages, front speed, Lyapunov exponent, map cycle period
    sweep.py        parameter sweeps (worker processes, streamed), bifurcation points, threshold search
    sanity.py       conservation, non-negativity, energy (Hamiltonian), grid refinement
    hamiltonian.py  symplectic integrator (leapfrog / implicit midpoint, Yoshida 4th order), Poincaré sections
    analysis.py     fixed points, exact Jacobian, stability classification
    pde.py          1D PDEs by the method of lines (finite differences + BDF)
    ask.py          answers grounded in the spec and the current simulation
    extractor.py    Claude call, tool schema, repair loop
    prompts.py      extraction rules
    examples/       demo specs served by /examples
  eval/cases.json  hand-checked expectations for the evaluation harness
  scripts/extract_cli.py, scripts/eval.py
  tests/            offline tests (Claude is mocked)
frontend/src/
  App.tsx           state, debounced simulation
  components/       loader, progress, sliders, editor, validation card, plots
docs/screenshots/
papers/             test PDFs (gitignored) and their specs
```

## Screenshots

| | |
|---|---|
| ![Stability](docs/screenshots/v2_stability.png) Fixed points with exact Jacobian and eigenvalues. Drag r below 24.74 and the outer two turn stable. | ![vs Paper](docs/screenshots/v2_vs_paper.png) The paper's printed fitted curve over the exact simulation. |
| ![Checks](docs/screenshots/v2_checks.png) One check matches, one honestly does not. | ![Home](docs/screenshots/v2_home.png) Upload a paper or open a demo. |
| ![Heatmap](docs/screenshots/v26_heatmap.png) Vibrating string: the pulse splits, travels at speed c and flips sign at each fixed end. | ![Surface](docs/screenshots/v26_surface.png) The same solution as a 3D surface. |
| ![Cobweb](docs/screenshots/v32_cobweb.png) Logistic map at r = 3.9: the cobweb never settles. | ![Hénon](docs/screenshots/v32_henon.png) The Hénon strange attractor with its two saddle fixed points. |
| ![Bifurcation](docs/screenshots/v33_bifurcation.png) Logistic-map bifurcation diagram: 200 runs in about 2 s. | ![f-I](docs/screenshots/v33_fI.png) Integrate-and-fire firing rate against input; zero below the 15 mV threshold. |
| ![Ball](docs/screenshots/v32_ball.png) Bouncing ball: exact impacts, vertical velocity jumps, stops at the Zeno time 4.06 s. | |
| ![Poincaré](docs/screenshots/v32_poincare.png) Hénon-Heiles at E = 1/8: a chaotic orbit scatters over the section. | ![Energy](docs/screenshots/v32_energy.png) Energy error stays at 3e-8 for the whole run. |
| ![Sanity](docs/screenshots/v31_sanity.png) A wrong recovery term: the paper's peak still matches, but S + I + R is no longer conserved. | ![Refine](docs/screenshots/v31_refine.png) Fisher-KPP front with the grid-refinement check. |
| ![Mismatch](docs/screenshots/lorenz_mismatch.png) Leave the paper's parameters and the checks fail, as they should. | ![Refusal](docs/screenshots/refusal.png) A PDE paper is refused with the reason. |
