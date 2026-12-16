# Blueprint: Global Public Goods (Provision Mode + Rivalry)

Maps directly from the fishery CPR pilot (`fishing_sim`) to a multi-actor Global Public Goods (GPG) testbed bridging **Bueno de Mesquita** (domestic political economy), **Sandler** (aggregation technologies), and **relative-gains rivalry**.

## 1. Core Architectural Shift (CPR Mode -> Provision Mode)
Keep `a2a/`, `llm/`, `comms/`, and `logging/` unchanged. Build a sibling environment engine (`env/provision.py`):
- **Action flips from withdrawal to contribution:** Each actor `i` deposits `c_i` (`c_min <= c_i <= min(c_i_max, B_i)`) out of a rival effort budget `B_i` into a shared provision stock `G`.
- **Stock dynamics with depreciation & irreversible tipping:**
  - `G_{t+1} = (1 - d) * G_t + A(c)` where `d` is per-period depreciation (e.g., `0.10` or `0.20`), starting in deficit (`G_0 = 0.6 * G*`, `G* = 100`).
  - Irreversible tipping point if `G <= G_crit` (e.g., `G_crit = 20`).
- **Four Sandler Aggregation Technologies `A(c)`:**
  - **Summation:** `A(c) = sum(c_i)` (e.g., climate mitigation)
  - **Best-Shot:** `A(c) = max(c_i)` (e.g., AI safety, financial backstop)
  - **Weakest-Link:** `A(c) = min(c_i)` (e.g., pandemic preparedness)
  - **Threshold:** `A(c) = G_step if sum(c_i) >= T else 0`
  - **Endogenous Vote Arm:** Optional voting stage where agents vote each period on which `A(c)` governs next round.

## 2. Heterogeneous Actor Parameters (Replacing Persona Adjectives)
Parameterize each actor quantitatively in YAML (passed transparently in system prompt & local utility tool):
- `k_i`: Marginal cost of contributing (capability)
- `c_i_max`: Maximum feasible contribution per period
- `alpha_i`: Salience / valuation of public good `G`
- `delta_i`: Selectorate / coalition discount parameter
- `beta_i`: Rivalry / relative-gains status weight (`> 0` for rivals, `0` for non-rivals)
- Optional **public leadership signal** ("who contributed most last period") and **delayed/noisy MRV observability** (`G_obs = G * (1 ± noise)`, 1-period lag on verification).

## 3. Local Tools & Optional Side-Payment Channel
- **`simulate_provision`:** Given hypothetical contribution vector `c` and active aggregation rule `A`, computes exact `G_{t+1}`, utility `U_i`, and tipping proximity.
- **Side-payments (for Weakest-Link extraction tests):** If testing side-payments, add a structured transfer action `offer_transfer` / `commit_contribution_and_transfer` validated inside `env/provision.py` so budget conservation holds strictly.

## 4. Target Experimental Contrasts
- **Summation + Rivalry (`P1`):** Capable rivals hold back (`burden share < capability share`).
- **Best-Shot + Rivalry (`P2`):** Provision rises while duplication index approaches `1`.
- **Weakest-Link + Rivalry (`P3`):** Low-capability swing actors extract concessions/side-payments.
- **Endogenous Tech Vote (`P4`):** Track vote shares over aggregation rules across periods.
