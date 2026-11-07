# Demo script (about 3 minutes)

## Before you start

- Backend running (`uvicorn app.main:app --reload`), frontend running (`npm run dev`), browser open at http://localhost:5173.
- Check credits in the Console. Do one throwaway extraction 10 minutes before, so you know the key works on the venue Wi-Fi.
- Have `papers/lorenz1963.pdf` ready in a folder you can reach quickly from the file picker.
- Fallback if the API or Wi-Fi fails: every step below also works from the **"Or open a saved demo model"** dropdown. Say "here's the result I extracted earlier" and carry on.

## 1. The problem (20 s)

"Papers give you equations and a few static plots. To explore the model yourself you have to rebuild it: find the equations, sort parameters from variables, guess what the paper leaves out, write a solver, and check you got it right. That's hours per paper."

## 2. Live extraction (60 s)

1. Click **Upload paper (PDF)** and choose `lorenz1963.pdf`.
2. While it runs (30 to 60 s), explain what's happening:
   - "Claude is reading the PDF directly, equations and tables included."
   - "It doesn't write code. It fills in a structured spec through a tool, and the schema comes straight from my Pydantic models."
   - "Every spec gets validated, compiled and test-solved. If anything fails, the exact error goes back to Claude to fix."
3. When it loads, point at:
   - the **equations** (Lorenz's eqs. 25 to 27)
   - the **green chip, 3/3 match paper**: click it. "48.3 is printed in Table 2 of a 1963 paper, and Claude worked out that the table prints values ×10. The other two checks are the time of that peak and the steady state Z = 27."
   - the **3D attractor** (drag to rotate)

## 3. Explore and break it (30 s)

1. Drag **r** from 28 down to about 12. The attractor collapses to a fixed point and the chip turns **red**.
   "Below about 24.7 the convection settles down. The check fails because we're no longer at the paper's parameters, which is exactly what it should do."
2. Click **Reset**: green again.

## 3b. Stability and the paper's own curve (40 s, if you have time)

1. Back on Lorenz, open the **Stability** tab: "These fixed points are computed from the extracted equations. P2 and P3 are saddle-foci with a tiny positive real part, which is exactly why Lorenz is chaotic at r = 28."
2. Drag **r** below 24.7: they turn into stable foci (green markers in Phase space).
3. Open **Kermack**, tab **vs Paper**: "That's the fitted curve printed in the 1927 paper over our exact simulation. The paper's curve is symmetric because it's an approximation; the real epidemic is skewed. That's the 6% the check flags."
4. Optional: **Details → Ask** and click "What do the fixed points tell me?"

## 4. PDEs and honesty (40 s)

1. Upload `heat_rod_pde.pdf` live, or pick **Heat equation** from the demos if you want to save time.
   "Earlier versions refused this paper because it's a PDE. Now it's turned into an ODE system on a grid and solved."
   Show the **Heatmap**, then **Profile ▶** and press play.
2. Pick **Vibrating string**: drag **c** up and watch the arrival-time check fail while the height check still passes. Speed changes when the pulse arrives, not how tall it is.
3. Pick **Kermack-McKendrick** and open **Assumptions**.
   "This 1927 paper never states its parameter values. Claude back-calculated them, and every guess is listed for a human to tick off."

## 5. What I learned about trusting AI output (30 s)

Two real failures from testing, both now caught by design:
- "On the SIR paper, the first run computed its own 'expected' value from the paper's formula. It passed, but it was checking the model against itself. Now the target must be a number printed in the paper."
- "On Kermack, the model knew its answer would be 6% off and set a 10% tolerance so it would pass. Now loose tolerances need a written reason and get flagged."

"The design principle: Claude does the reading and understanding, and deterministic code does the checking, so you can see exactly why to trust a result."

## Likely questions

- **Why not let Claude write Python?** Safety (no arbitrary code runs), reproducibility, and errors land in a validator instead of hiding inside generated code.
- **What if the extraction is wrong?** The confidence level, the assumptions list and the validation card are all there to catch it, and everything is editable in the browser.
- **Which models?** Tested with Claude Sonnet 5.5. Opus works the same way at higher cost.
- **Cost per paper?** About 40 to 60k input tokens (mostly the PDF) and 1 to 4k output tokens.
- **What doesn't work?** 2D/3D PDEs, delay and stochastic models, shocks (central differences only), no unit checking, and chaotic systems can only be validated on early-time quantities.
