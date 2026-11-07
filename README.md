# Paper-to-Simulation

Upload a physics paper. Claude reads it, extracts the core ODE model, and the app turns it into a live simulation with sliders, then checks the result against a number the paper reports.

Built for the Claude Builder Club.

![Lorenz 1963 extracted and validated](docs/screenshots/lorenz.png)

## Why

Reading a paper tells you what the authors found for the parameters they picked. To actually explore the model (what happens if damping doubles, where chaos sets in) you have to rebuild it yourself: find the equations, sort parameters from state variables, guess missing values, write solver code, and check you got it right. That takes hours per paper, so most students skip it.

This app does the rebuild in about a minute and, more importantly, shows its work: every guessed value is listed, and the simulation is compared against a number printed in the paper.

## What it does

- **Extract**: send the PDF to Claude, get back a structured model spec (states, parameters with slider ranges, equations, assumptions, a validation target, a confidence level).
- **Simulate**: solve it with SciPy and plot time series and phase space (2D or 3D).
- **Explore**: one slider per parameter; edits to initial conditions and run length; re-solves about 150 ms after you stop dragging.
- **Validate**: measure the quantity the paper reports (e.g. "first peak of Z") on the simulation and show paper vs simulation with the error.
- **Correct**: edit equations, ranges and the validation target in the browser; tick assumptions off as reviewed; export the corrected spec.
- **Refuse honestly**: if the paper's model is not an ODE system (PDE, stochastic, delay equation), it says so instead of forcing one.

## Results on test papers

| Paper | Measured | Paper value | Simulation | Error |
|---|---|---|---|---|
| Lorenz 1963, *Deterministic Nonperiodic Flow* | first peak of Z | 48.3 | 48.35 | 0.1% |
| Prodanov 2021, SIR model (Fig. 2) | peak of i | 5.81 | 5.81 | <0.1% |
| Kermack & McKendrick 1927, Bombay plague | time of peak death rate | 17 weeks | 17.36 weeks | 2.1% |
| Makhtoumi, 1D heat equation in a rod | correctly refused: the model is a PDE | | | |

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
        SOL --> VAL[validation vs paper value]
    end
    S <-->|spec + slider values / trajectories + verdict| FE[React + Plotly frontend]
```

## Design decisions

**Claude never writes code that runs.** It returns a JSON spec through a tool whose schema is generated from the Pydantic models. Equations are strings, parsed by walking Python's AST against a whitelist (numbers, declared names, arithmetic, a fixed set of math functions). There is no `eval`, `sympify` or `parse_expr` on model text anywhere. A malicious equation like `__import__('os').system(...)` is rejected before anything executes.

**Validate the AI's output, don't trust it.** Every spec is schema-checked, test-compiled and test-solved before the user sees it. Failures go back to Claude with the exact error (e.g. "unknown symbol `mu` in equation for dI/dt") and it gets two chances to fix them. The UI shows what was fixed.

**The check is against the paper, not against itself.** Two failure modes showed up in testing and are now blocked:
- On the SIR paper, the model once *computed* its own expected value from the paper's formula. Comparing a simulation with a formula derived from the same equations always passes and proves nothing. The prompt now requires a number printed in the paper.
- On Kermack-McKendrick, the model knew its result would be 6% off and set a 10% tolerance so it would pass anyway. Tolerances above 5% now need a written reason, are flagged in the UI, and the prompt says a known mismatch belongs in the confidence note.

**Peaks are refined, not read off the grid.** Peak values and times use a 3-point parabola fit around the grid maximum, so a coarse output grid isn't reported as model error.

**Works across models.** Newer models (e.g. Claude Sonnet 5.5) reject forced `tool_choice`, so the extractor uses `auto` and treats a text-only reply as a repairable attempt.

**The browser never evaluates equations.** Every slider move sends the spec plus overrides to `/simulate`. Requests are debounced and older in-flight requests are cancelled, so a fast drag never shows stale results.

**A stuck solve can't hang the server.** Each solve has a wall-clock limit (`SOLVE_TIMEOUT_S`, default 10 s) checked inside the right-hand-side function, with a hint to mark the system as stiff.

## Limitations

- Only systems of ODEs. PDEs, delay equations, stochastic models and models with indexed sums over N units are out of scope (the last can work if Claude writes out a small N explicitly).
- Units are strings for display; there is no dimensional analysis.
- Validation compares one number. A match on one quantity does not prove the whole extraction is right, which is why assumptions are listed for review.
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
    solver.py       lambdify + solve_ivp, overrides, timeout
    validation.py   metrics, peak refinement, comparison with the paper value
    extractor.py    Claude call, tool schema, repair loop
    prompts.py      extraction rules
    examples/       demo specs served by /examples
  scripts/extract_cli.py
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
| ![Validation fails when you leave the paper's parameters](docs/screenshots/lorenz_mismatch.png) Drag `r` from 28 to 12: the attractor collapses to a fixed point and the check fails. | ![Kermack-McKendrick](docs/screenshots/kermack.png) Kermack-McKendrick, one panel per variable. |
| ![Refusal](docs/screenshots/refusal.png) A PDE paper is refused with the reason. | ![Repairs](docs/screenshots/repairs.png) Problems Claude fixed during extraction are listed. |
