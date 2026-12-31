# SpecPhys roadmap v4

Written 29 Dec 2026. Follows roadmap-v3.md. Covers the four-part upgrade request: more models, stronger verification, a benchmark, and saved sessions.

Marks used below: **[tested]** means a prototype was run on real specs or exact solutions while writing this plan. **[design]** means not tried yet.

## Rules that never change
1. Claude returns data, never code. Every expression goes through a whitelist parser. No eval or exec on model text.
2. A tolerance is never widened to make a check pass. New statuses (below) are shown separately and never counted as a pass.
3. A check made from the extracted equations alone can show a contradiction. It can never prove the extraction is right.
4. Every new model type ships with demos checked against exact results.

## What already exists
| Request | State |
|---|---|
| Networks: schema, parser, solver | Done in v3.9a and v3.9b |
| Units checked for every added term | Done in v3.7 |
| Lyapunov exponent, attractor max/min, transition points | Done in v3.1 to v3.3. Spectrum peak and a chaos mode missing |
| Evaluation script | Exists with 4 papers. Needs papers and more metrics |
| Repair loop, 2 retries | Exists. Messages need work |
| Export and open a spec | Exists. No saved sessions |

## Build order
| Phase | Content | Why here |
|---|---|---|
| v3.9b | Network plots | Done |
| v4.0 | Repair messages, 10 broken specs, benchmark script | Built. Papers for the benchmark still to be added by hand |
| v4.1a | Failure diagnostics | Built, tested on a live extraction |
| v4.1b | Where each number came from | Built (without OCR for scans) |
| v4.1c | Chaos mode | Built |
| v4.2 | Term ledger, expected behaviour, prompt update | Prompt changes measured against the v4.0 baseline |
| v4.3a | Saved sessions, pins, .specphys.json | Built |
| v4.3b | Library of checked papers on the home page | Built, still empty: papers are added by hand |
| v4.4 | 3rd and 4th order derivatives in 1D | Small solver step, KdV demo |
| v4.5 | 2D heat and wave | Largest change |

v3.8b (shared cursor, vector field, fuller check rows) folds into v4.1, which rebuilds the check rows anyway.

---

# v4.0 Repair loop and benchmark

## Problems found today [tested]
- If a schema error and two bad equations are in one spec, only the schema error is reported. Each hidden error costs one of the two retries.
- `u_xxx` gives "unknown symbol", which does not say that third derivatives are unsupported.
- A model that blows up is accepted with a warning and never goes back to Claude.
- Every repair makes Claude resend the whole spec (3,610 output tokens for the skydive paper).

## Changes
1. **Collect all errors in one pass.** Run the schema, then parse every equation, check and boundary expression that has a usable name table. Report up to 8.
2. **One line per error**, always in this shape:
```
path | got | problem | fix
equations[0].rhs | "sigma*(Y-X" | '(' is never closed | return the full expression
```
3. **Patch tool.** On a retry Claude calls `patch_model_spec` with `[{path, value}]` instead of resending everything. Paths are checked against the schema, values are data, and the patched spec goes through full validation again.
4. **Caching only in benchmark runs.** Writing to the cache costs 25% extra on every first try, so for single uploads it pays off only if about 1 paper in 4 needs a repair. In a benchmark run the long instructions repeat for every paper, so they are cached there.
5. The cap stays at 2 retries.

## The 10 broken specs
| # | Fault | Expected result |
|---|---|---|
| 1 | Unclosed bracket | Error, names the equation |
| 2 | Forbidden function `gammaln` | Error, lists the allowed functions |
| 3 | Undeclared symbol | Error: declare it as a parameter or fix the name |
| 4 | Missing initial value | Error, names the state |
| 5 | Missing equation | Error, names the state |
| 6 | `u_xxx` before v4.4 | Error: order 3 unsupported, set extractable=false if it is essential |
| 7 | min > default | Error with the three numbers |
| 8 | Unit mismatch | Accepted with a warning, never a retry |
| 9 | Blow-up at the default values | One "confirm or fix" question; if unchanged, accepted with a warning |
| 10 | Three faults at once | All three reported in one message |

Tests check the message text, its length (under 120 words), and that a scripted fake client repairs each one in one retry. No API cost.

## Benchmark
40 papers: 30 that should work (at least 3 for each of the 9 kinds) and 10 that should be refused (experimental, statistical, conceptual, 3D PDE, agent-based).

`backend/eval/cases.json` gains `url`, `sha256`, `kind`, `negative`, `expected_checks`. PDFs are not committed, because most are copyrighted. The script checks the file against the hash.

| Metric | Definition |
|---|---|
| First-try validity | valid on attempt 1 / papers that should work |
| Validity after repair | valid within 3 attempts / papers that should work |
| Correct kind | kind matches the hand answer |
| Parameter accuracy | hand-listed values found within 1% / listed values |
| Quote rate | quotes found / quotes given |
| Numeric checks | passed / checkable, printed numbers only |
| Units and conservation | papers with no mismatch; invariants that hold |
| False accepts | refused-type papers that got a model / 10 |
| False refusals | good papers refused / 30 |
| Cost | tokens per paper, median and maximum |

- `--saved` reruns stored specs with no API calls, inside pytest. `--live` calls the API. At the skydive paper's size (about 33,000 tokens), one live run is roughly 1.3 million tokens.
- Report rates with 95% Wilson intervals. Zero false accepts in 10 papers still allows a true rate up to 28%, so say that.
- **Work only Djc can do:** reading each paper and writing the expected values by hand. If the app or Claude fills them in, the benchmark measures nothing.

---

# v4.1 Diagnostics, provenance, chaos

## Failure diagnostics
Runs on request when a check fails. Tests in order:

| Test | Method |
|---|---|
| 1. Solver | Repeat with rtol and atol 1000 times tighter; PDEs on a finer grid |
| 2. Rounding | Move each printed parameter to both ends of its rounding interval, then search the combined box for a point where **every** check passes |
| 3. Initial conditions | Same for initial values. Values listed as assumptions are varied by 10% and labelled "assumed" |
| 4. The paper's own method | Only if the paper states a scheme or time step: rerun with it. If it states none, report "not tested" |

Test 4 is an addition. Without it the pipeline cannot explain the FPUT demo.

**Results on our own failures [tested]**

| Case | Solver | Rounding | Paper's method |
|---|---|---|---|
| Skydive, 58.7 s against 60 s | moves by 0.001 s from rtol 1e-6 to 1e-11 (run at the slider values in the exported spec) | **Cd = 0.67 prints as 0.7 and makes all 3 checks pass** | no step stated |
| FPUT, 146.5 against 157 periods | converged | not relevant, values are exact | dt^2 = 1/8 leapfrog gives 156.8 |

The skydive result changes the story in the README, which calls a 1 s time step the likely explanation. Rounding of the drag coefficient is enough on its own. The README must list both and say neither is proven.

**Rounding needs the printed text.** Taking the interval from the stored number is wrong: for Kermack-McKendrick, reading l = 2 as 2 ± 0.5 moves the peak from 944 to anywhere between 5 and 3,899. So `Parameter` gains `printed_value` (string) and `exact` (true for defined or chosen values such as sigma = 10 in Lorenz). Exact values are not varied.

```json
{
  "check": "time of maximum velocity",
  "expected": 60, "computed": 58.692, "tolerance": 0.0167,
  "tests": [
    {"id": "solver", "status": "ruled_out", "computed_range": [58.692, 58.692], "runs": 1},
    {"id": "rounding", "status": "can_explain", "computed_range": [57.86, 59.66],
     "witness": {"Cd": 0.67}, "all_checks_pass_at_witness": true, "runs": 66},
    {"id": "initial_conditions", "status": "no_effect", "runs": 4},
    {"id": "paper_method", "status": "not_tested", "note": "the paper states no time step"}
  ],
  "check_result": "failed"
}
```
- `status` is one of `ruled_out`, `no_effect`, `can_explain`, `not_tested`. There is no "caused by".
- Sentences come from fixed templates, not from Claude: "Rounding of Cd can explain this. At Cd = 0.67, which prints as 0.7, all 3 checks pass."
- The check stays failed.
- Budget: 100 runs or 20 s, in the existing worker pool.

## Where each number came from
| Level | Meaning | Check behaviour |
|---|---|---|
| A | Number found in the PDF's text layer, inside its quote | pass or fail |
| B | Quote found, number not inside it | pass or fail, amber badge |
| C | Scanned page, found by OCR | pass or fail, "OCR" badge, asks the user to confirm by eye |
| D | Read off a figure | inside or outside a band, never pass or fail |
| E | Not found, or assumed | shown, not counted |

No percentage score: the app cannot calibrate one, so a number like "87% confident" would be invented.

- `ValidationTarget` gains `source: "text" | "table" | "figure"` and `read_uncertainty`. For figures Claude gives the axis range. The band is at least 2% of that range, set by the app.
- The chip counts A to C only: "2/3 match · 1 figure value inside its band".
- Rules for printed numbers do not change.
- OCR uses Tesseract as an optional install (`sudo apt install tesseract-ocr`). Without it, scans stay "cannot be verified". OCR often confuses 1/l, 0/O and lost decimal points, so level C never turns green.

## Chaos mode
1. Compute the largest Lyapunov exponent λ (exists for ODEs and maps).
2. If λ > 0, the comparison horizon is `ln(Δ/δ)/λ`, with δ the rounding of the printed inputs and Δ the check's tolerance. For Lorenz (λ = 0.906) with δ = 1e-8 and Δ = 1e-2 that is about 15 time units, and much less with inputs known to 3 digits.
3. A point value later than the horizon becomes **not comparable**, with the reason. It is not a pass and not a fail.
4. Offer invariants instead: λ, attractor max and min (exist), transition points (exist), and a new `spectral_peak` metric (Welch spectrum, fails with a reason if no peak stands out).
5. Each invariant is measured on two halves of the run. If they differ by more than the tolerance, the app says "not converged, run longer".

---

# v4.2 Catching silent errors

## What does and does not work [tested]
Three SIR versions, with the invariants found automatically from the equations:

| Version | Invariant found | Unpaired terms |
|---|---|---|
| Correct | S + I + R | none |
| Wrong term (g*R in place of g*I) | none | -g*I and +g*R |
| Wrong sign (+g*I in dI/dt) | **S - I + R, meaningless, yet it holds** | +g*I twice |

Automatic discovery alone is therefore unsafe: on the wrong-sign model it would report a conserved quantity and look like good news. Two rules follow:
- A discovered invariant is **information**, never a pass.
- The **term ledger** does the catching. In a transfer model, everything leaving one compartment should enter another.

## Term ledger
- Expand each equation into terms with SymPy and pair each term with its opposite in another equation.
- Runs only if at least 3 states are non-negative, share a unit, and at least half of the terms pair up. Without that filter it flags every term in Lorenz and the pendulum.
- Output: "dR/dt gains g*R, but nothing loses g*R. dI/dt loses g*I, but nothing gains g*I."
- It is a warning. Real births, deaths and inflows are unpaired too.

## Invariant discovery
Try C = sum of c_k times monomials up to degree 2, require dC/dt = 0, and solve the linear system exactly. Up to 4 states for degree 2, 10 for degree 1. It cannot find logarithmic invariants such as the one in Lotka-Volterra.

## Expected behaviour from the paper's words
```json
"expected_behaviour": [
  {"statement": "infection falls once S drops below gamma/beta",
   "kind": "sign", "expression": "beta*S*I - gamma*I", "when": "S < gamma/beta", "expect": "negative",
   "citation": {}},
  {"statement": "stronger damping lowers the amplitude",
   "kind": "monotonic", "parameter": "gamma", "measure": {"metric": "amplitude", "expression": "x"},
   "expect": "decreasing", "citation": {}}
]
```
`when` is one comparison of two whitelisted expressions, not free logic. Each entry needs a quote that is found in the PDF, otherwise it is ignored.

## Prompt addition
```
SELF-CHECK BEFORE SUBMITTING
- For every equation, name each term's physical role to yourself and check its sign against the text.
- If the paper describes transfer between groups, every loss term must appear as a gain in exactly one
  other equation, unless the paper describes a birth, death, inflow or outflow.
- Write each term from the paper's own equation. Do not complete a term from a standard version of the
  model you remember. If they differ, keep the paper's version and say so in the confidence note.
- expected_behaviour: up to 4 statements the paper makes in words about how the model behaves, each with
  a verbatim quote. Leave it empty if the paper makes none. Never write one from your own knowledge.
- Do not state a conserved quantity unless the paper states it. The app looks for them itself.
```
Keep this only if the v4.0 benchmark shows it helps.

---

# v4.3 Saved sessions and bundles

- **IndexedDB** holds sessions. localStorage keeps only small settings, since it is limited to about 5 MB and blocks the page.
- Autosave 1 s after a change, keep the last 20 sessions, "Recent" list on the home page.
- Pins: named slider positions, each with its results.

```json
{
  "format": "specphys-bundle", "version": 1, "app_version": "4.3",
  "saved_at": "2026-12-29T15:00:00Z",
  "paper": {"file_name": "paper.pdf", "sha256": "...", "pages": 4, "title": "..."},
  "spec": {}, "original": {},
  "extraction": {"model": "...", "attempts": 1, "citations": {}},
  "state": {"params": {}, "initial": {}, "t_end": 100},
  "pins": [{"name": "chaotic", "params": {}, "checks": []}],
  "results": {"checks": [], "sanity": [], "diagnostics": [], "computed_with": "4.3"}
}
```
- The PDF is not included, only its hash, because sharing it may break copyright. Reattaching checks the hash.
- A loaded bundle is untrusted: size limit 20 MB, unknown version refused, spec revalidated by the backend.
- Stored results show "saved, not rerun" until the simulation has run again here. Otherwise anyone could edit a file to show 3/3.
- No API key is needed to open, move sliders or rerun checks. The backend must still be running to simulate. A bundle opened without it shows stored results only.

---

# v4.4 Third and fourth derivatives in 1D

New whitelist names in 1D PDE models: `<field>_xxx`, `<field>_xxxx`.

**Periodic domains (KdV, Kuramoto-Sivashinsky, Cahn-Hilliard-like).** SymPy splits the right-hand side into a linear part with constant coefficients and the rest. The linear part is exact in Fourier space, the rest uses ETDRK4 with 2/3 dealiasing.

KdV soliton, c = 4, 256 points, t = 5 **[tested]**:

| Method | Largest error | Time |
|---|---|---|
| ETDRK4, dt = 0.004 | 2.4e-5 | 0.08 s |
| ETDRK4, dt = 0.002 | 1.0e-6 | 0.15 s |
| Plain RK45 | 1.1e-5 | 1.4 s, 63,260 evaluations |

The step is halved until the answer changes by less than 1e-5, and the step used is reported.

**Bounded domains (dynamic Euler-Bernoulli beam) [design].** Two fields, u_t = v and v_t = -(EI/rhoA) u_xxxx, with clamped, pinned or free ends. Sparse finite differences and an implicit midpoint step, which is stable at any step and keeps the energy. Check against the cantilever frequencies the app already has (3.5160, 22.034).

**Checks before the run**
| Test | Result |
|---|---|
| Linear part grows at the shortest wavelengths, e.g. u_t = +u_xxxx or -u_xx | Refuse: ill-posed, probably a sign error |
| User forces an explicit method and dt is above the stability limit (about h^3 or h^4) | Warning with the limit |
| Profile does not match at the periodic ends | Warning |
| Top third of the spectrum holds more than 1e-6 of the total after the run | Warning: under-resolved |

Not supported: non-constant coefficients on the 3rd or 4th derivative, and mixed derivatives.

---

# v4.5 2D heat and wave

New kind `pde2d`. A fixed form keeps it fast and safe:

```json
{
  "kind": "pde2d",
  "pde2d": {
    "form": "heat",
    "field": "u", "x": [0, 1], "y": [0, 1], "nx": 101, "ny": 101,
    "coefficient": "D", "damping": null, "source": "0",
    "initial": "sin(pi*x)*sin(pi*y)", "initial_rate": null,
    "bc": {"left": {"type": "dirichlet", "value": "0"}, "right": {"type": "dirichlet", "value": "0"},
           "bottom": {"type": "neumann", "value": "0"}, "top": {"type": "neumann", "value": "0"}},
    "frames": 60
  }
}
```
- heat: u_t = D (u_xx + u_yy) + source. wave: u_tt = c^2 (u_xx + u_yy) - damping u_t + source.
- `coefficient` uses parameters only. `source` may use x, y and t. Periodic must be set on both opposite sides.
- Limits: 201 x 201 points, 1 field, 120 frames.

| Grid | Heat, Crank-Nicolson, 200 steps | Error | Wave, leapfrog, t = 4 | Error |
|---|---|---|---|---|
| 65 x 65 | 0.06 s | 0.04% | 0.01 s | 3e-4 |
| 101 x 101 | 0.17 s | 0.015% | 0.03 s | 1.2e-4 |
| 201 x 201 | 1.04 s | 0.002% | 0.18 s | 3e-5 |

**[tested]** on exact solutions with zero values at the edges. Other boundaries are not tested yet.

- Heat: factor the sparse matrix once per slider move, then reuse it for every step. The first 4 steps use backward Euler, so sharp starting shapes do not ring.
- Wave: leapfrog with dt set to 0.9 of the CFL limit h/(c*sqrt(2)). If that needs more than 20,000 steps, refuse with the number.
- Never hold every step in memory. Save only the frames and the probe values the checks need.

**Sending frames.** Checks use the full grid. The plot gets at most 64 x 64 x 60 frames as 8-bit values plus one minimum and maximum, about 330 KB in base64. The plot says "display reduced", and hovering reads the value to 1 part in 255.

**Sliders.** While dragging: 41 x 41 preview, marked "preview", no checks shown. On release: full grid and checks. A newer request cancels the older one.

Streaming frames one by one is left out: the whole run is about 0.2 s at 101 x 101, so it would add complexity for nothing.

---

# Risks
| Risk | Answer |
|---|---|
| Prompt grows (30,000 characters now) and extraction gets worse | Benchmark before and after each prompt change |
| Diagnostics read as an excuse for failure | The check stays red; wording is "can explain" |
| Warnings on correct models | Every new check must stay silent on all 25 demos |
| Benchmark written by the tool it measures | Expected values by hand |
| Too much scope before a deadline | v4.0, v4.1 and v4.3 stand alone; stop after any phase |
