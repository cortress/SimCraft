# Phase 4b: robust turbulent flow (2026-12-10)

Goal: the pipe bend with SST (water 10 l/min, Re ≈ 10,600) did not converge ([PHASE4.md](PHASE4.md#turbulent-internal-flow-with-deflection-solved-in-phase-4b)).

## Cause

The residual was not the problem at all. The field was unphysical:

- 5 times the inlet flow went through the outlet.
- In the outlet extension there were 6 m/s instead of 0.7 m/s.
- The residual still dropped to 10⁻⁴·⁹.

The trigger is the 2nd-order reconstruction with the Venkatakrishnan limiter (coefficient 20) at the very flat wall
cells. Starting from the homogeneous initial field it runs into a wrong solution.

Variants on the coarse mesh (tool: script in the scratchpad, 300 iterations each unless stated otherwise):

| Variant | Mass balance | v_max [m/s] | Remark |
|---|---|---|---|
| before (Venkatakrishnan 20, adaptive CFL) | +421 % | 6.2 | residual good, field wrong |
| fixed CFL 5 | +338 % | 44 | |
| Green-Gauss gradients | +1519 % | 306 | |
| least squares (unweighted) for the reconstruction | +215 % | 3.1 | |
| Venkatakrishnan 0.05 (strongly limiting) | +59 % | 1.2 | |
| Barth-Jespersen | +36 % | 1.0 | after 1000 it.: −2.7 %, 0.69 m/s |
| 1st order | +22 % | 0.89 | after 800 it.: −5 %, 0.65 m/s |
| Venkatakrishnan 20 from the Barth solution (1000 it.) | −1.6 % | 0.70 | residual keeps falling |

Barth-Jespersen starts robustly but computes too "viscously". For the body (120 mm, 30 m/s, fixed floor, 600
iterations each):

| Variant | c_D | c_L | Residual |
|---|---|---|---|
| 1st order | 1.87 | 0.89 | 10⁻⁸·² |
| Barth-Jespersen | 0.55 | 0.89 | 10⁻⁵·¹ |
| Venkatakrishnan 20 | 0.30 | 0.49 | 10⁻²·³ (separation oscillates) |
| Venkatakrishnan 20 from the Barth solution | 0.27 | 0.46 | 10⁻²·³ |

The numerical viscosity of the strict limiter doubles the drag. Venkatakrishnan stays the accurate choice but needs a
reasonable start.

## Solution

**Two-stage start for SST** (`run.START_ITERS`, `run._start_stage`):

1. **Stage 1:** 400 iterations with Barth-Jespersen, without stopping criterion.
2. **Stage 2:** Venkatakrishnan 20 from the stage 1 solution (restart).
   - The relative residual criterion for internal flow is referred absolutely to the start of stage 1. A relative
     criterion otherwise counts from the restart.
   - The histories of both stages are joined (`history_start.csv` + `history.csv`).
   - Short computations (up to 500 iterations) run entirely with Barth-Jespersen: robust but more viscous.
   - "Stop" in stage 1 evaluates the intermediate state of stage 1.

**Turbulence intensity at the inlet for internal flow: 5 %** instead of 1 %.

- With 1 % the turbulence in a straight pipe decayed after about 20 D, Δp/L dropped to 80 % of Blasius.
- 5 % is the usual value for pipe flows. Aero stays at 1 % (calm free stream).

**Moving floor as a real moving wall:**

- Until now the floor was approximated as frictionless. Now it is a no-slip wall that moves with the free stream
  (SU2 `SURFACE_MOVEMENT= MOVING_WALL`, `MARKER_MOVING`, `SURFACE_TRANSLATION_RATE`).
- The floor gets wall layers as with the fixed floor.

## Results (`src/tests/cfd_run_test.py`)

| Case | before | now |
|---|---|---|
| Pipe bend 10 l/min, SST, coarse | 2000 it. not converged, mass balance > 5 % → "unusable" | **converged after 664 it. (123 s)**, mass balance 0.76 %, flow rate 0.89 %, v_max 0.69 m/s, ζ = 0.60 |
| Body fixed floor, SST, coarse | c_D 0.282–0.336 | c_D 0.293 (averaged, ±3.4 %, separation oscillates) |
| Straight pipe Re 10,600, SST, coarse | – | Δp/L (7.5–15 D) against Blasius **2.69 %**, mass balance 0.09 % |
| Moving floor | frictionless | floor velocity = 30 m/s (0.00 %) |

**Straight pipe against Blasius** (λ = 0.3164 Re^−0.25), Ø 20 mm, with 1 % turbulence intensity, pressure gradient per
50 mm:

| Section | Δp/L against Blasius |
|---|---|
| 50–100 mm | 0.934 (entrance) |
| 100–150 mm | 1.036 |
| 150–200 mm | 1.000 |
| 200–250 mm | 0.996 |
| 250–300 mm | 1.002 |
| 300–350 mm | 0.985 |
| from 350 mm | 0.94 → 0.80 (turbulence decays) |

Between 7.5 D and 17.5 D SST matches Blasius to within 1.5 %; after that the turbulence decays at 1 % intensity. With
5 % (now the default for internal flow) Δp/L between 150 and 300 mm is 2.69 % below Blasius. The residual does not
quite reach the target in 1500 iterations (pipe 400 mm, 116,000 nodes, 496 s); Δp and flow rate are stable.

## Test case

`cfd_run_test.py rohr_turb`: pipe Ø 20 × 400 mm, 10 l/min water, coarse mesh, 1500 iterations. Δp is measured between
150 and 300 mm, the tolerance is 8 %. Blasius is a measured correlation with ±3 % scatter; SST typically matches
smooth pipes to 5 %.

## Open

- Turbulent validation with an exact reference (flat plate, NACA 0012 from NASA TMR) → with phase 6.
- Bluff bodies: the steady computation oscillates behind the separation. The forces are averaged; it only gets more
  accurate with a transient computation (phase 10).
