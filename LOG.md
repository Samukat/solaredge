# LOG

Experiment and decision log. Newest entries at the bottom. Each experiment entry: result, run folder, commit, decision.

---

## 2026-11-24 — Project restart

Project was a pile of one-off scripts and charts. Snapshotted (`531d5a5`), thinned (`f6f4cb5`) and restructured. Credentials moved from `env.txt` / `tokens.json` into `.env`.

### Data
- `data/raw/`: 150 weekly CSVs + `_current.csv`, 2024-01-01 → 2026-11-13, 15-min, Australia/Sydney. Energy (Wh per 15 min): production, import, export, consumption, inverter; power (W); inverter V/A/Hz.
- Old `solar_weeks/` was a strict duplicate (11 weeks, production only) — deleted. Old `solar_data.csv` was exactly the weeks combined — deleted.
- Consumption = production + import − export (meter-derived). Production is null at night (→ 0).

### Findings (analysis year 2025-11-13 → 2026-11-12)
- Use 11,486 kWh (31.5/day) vs solar 8,296 kWh (22.7/day). Import 7,760 kWh, export 4,569 kWh.
- 45% of solar is self-consumed; self-sufficiency 32%.
- Winter gap: July use 1,622 kWh vs 392 kWh solar — little spare solar for a battery May–Aug.
- Overnight baseload (1–5 am) median 0.56 kW ≈ 4,900 kWh/yr.
- Imports by assumed TOU windows: 41% off-peak, 37% peak, 22% shoulder.
- Peak demand 10.4 kW max, 5.9 kW p99 — 5 kW battery power covers most intervals.
- Inverter outage 2025-01-06 → 2025-05-23 (near-zero production); analysis window chosen to avoid it.
- Degradation not measurable: 2026 vs 2024 ≈ +0.5 to +1%/yr; an unexplained −7%/yr since the repair (likely weather/noise, unconfirmed).
- Old battery model, solar-only savings at placeholder prices: 5/10/13.5/20/30 kWh = $680/981/1,071/1,136/1,172 per year — flattening above ~10–13.5 kWh.
- Old winter off-peak grid top-up added only $30–220/yr.
- Old simple payback at $700/kWh: 5.1/7.1/8.8 yrs (5/10/13.5 kWh) — flattered by assuming no fixed install cost.

### Assumptions — ALL PLACEHOLDERS
The user does not know the true values yet. Every value below is a placeholder, marked `PLACEHOLDER` in the config.

| Value | Placeholder | Where |
|---|---|---|
| Peak import, 3–9 pm every day | $0.55/kWh | `configs/tariff.yaml` |
| Off-peak import, 10 pm–7 am | $0.25/kWh | `configs/tariff.yaml` |
| Shoulder (default) | $0.33/kWh | `configs/tariff.yaml` |
| Feed-in, flat | $0.05/kWh | `configs/tariff.yaml` |
| Daily supply charge | $1.00/day ⚠ invented | `configs/tariff.yaml` |
| Battery power | 5 kW (all sizes) | `configs/battery/*.yaml` |
| Round-trip efficiency | 90% | `configs/battery/*.yaml` |
| Reserve / initial SoC | 0 / empty | `configs/battery/*.yaml` |
| Installed cost after rebates | $500 / $700 / $900 per usable kWh, $0 fixed | `configs/battery/*.yaml` |
| Discount rate (NPV) | 5% ⚠ invented | `configs/battery/*.yaml` |
| Lifetime | 10 yr ⚠ invented | `configs/battery/*.yaml` |
| Degradation of savings | 0%/yr ⚠ invented | `configs/battery/*.yaml` |
| Sweep sizes | 0, 5, 10, 13.5, 20, 24, 30 kWh (24 added by user) | `configs/battery/size_sweep.yaml` |

⚠ = not in the old code; invented as placeholders during the restructure.

### Reference values from research (unverified, not applied)
- Bronte → Ausgrid network (unconfirmed — check the bill / NMI).
- AGL on Ausgrid EA025 TOU: peak 3–9 pm only Nov–Mar and Jun–Aug; no shoulder (off-peak at all other times).
- AGL market plans (third-party aggregator): peak ~54–64 c/kWh, off-peak ~22–28 c/kWh, supply ~$1.59–1.76/day, feed-in 0–3 c (Solar Savers 8 c for the first 8 kWh/day).
- Federal Cheaper Home Batteries: ≈$272 per usable kWh for the first 14 kWh, 60% of that for 14–28 kWh; drops ~16% for installs from 1 Jan 2027.
- NSW PDRS VPP incentive stacks with the federal rebate; ~$1,000–1,500 (unofficial, provider-dependent).
- Pre-rebate battery prices ~$700–1,000 per usable kWh (low confidence).

### Decisions pending
- Credentials still in history in commit `f470151` — rewrite that commit, or rotate the Client Secret.
- Personal email in `pyproject.toml` authors field.
- Whether `data/raw/` (household consumption) should stay tracked in git.
- Real tariff, battery and finance values.

---

## 2026-11-24 — Restructure verification (Phase 2)
- **Result:** new simulator (`self_consumption` policy) matches the old `battery_results.csv` "Solar only" rows exactly at every size (import, export, bill, saving). New size 24 kWh: saving $1,155.6/yr. Bill now includes the placeholder supply charge, which cancels out of savings.
- **Old-code bugs found:** the fetcher requested exactly 168 h per week, so each April DST-end day missed one hour (12 missing slots); `solar_data.csv` was sorted by timestamp string, misordering rows around DST (old battery script re-sorted, so results were unaffected). Both fixed.
- **Runs:** `outputs/20261124-163109_baseline`, `outputs/20261124-163111_size_sweep` (commit `f979fd7`, after the fixes below).
- **Decision:** old scripts and `battery_results.csv` deleted; new package is the reference.

## 2026-11-24 — Review fixes and data repair
- **Result:** 92 intervals imputed in `build_dataset.py` (short gaps linearly interpolated, longer ones from the same-slot average of ±7 days), flagged `imputed`; raw CSVs unchanged. Only 4 imputed intervals fall in the analysis year (+0.92 kWh); savings unchanged to the cent at every size.
- Also fixed: stale `_current.csv` overriding finished weeks, API retry caps and `.env` writes, midnight-wrapping TOU periods with month/day filters, policy `Context` (prices, limits, timestamps) so new strategies need no simulator edits, site settings moved to `configs/site.yaml`, data fingerprint in `meta.json`.
- **Runs:** `outputs/20261124-163109_baseline`, `outputs/20261124-163111_size_sweep`, commit `f979fd7`.
- **Decision:** proceed to docs (Phase 3), then the battery decision analysis (Phase 4).

## 2026-11-24 — Should we get a battery? (Phase 4, PLACEHOLDER prices)
**All prices, costs and finance inputs are placeholders** (see "Assumptions" above): trust the shape of the answer, not the dollar values.

- **Run:** `outputs/20261124-164502_size_sweep` (`configs/battery/size_sweep.yaml`, self_consumption policy, 2025-11-13 → 2026-11-12), commit `8b56aee`. Figures: `uv run python scripts/make_figures.py` → `plots/`; details in `notebooks/analysis.py`.
- **Result (annual saving; simple payback and 10-yr NPV at 5% for $500 / $700 / $900 per usable kWh, $0 fixed cost):**

  | Size | Saving/yr | Payback (yr) | NPV ($) |
  |---|---|---|---|
  | 5 kWh | $680 | 3.7 / 5.1 / 6.6 | +2,755 / +1,755 / +755 |
  | 10 kWh | $981 | 5.1 / 7.1 / 9.2 | +2,572 / +572 / −1,428 |
  | 13.5 kWh | $1,071 | 6.3 / 8.8 / 11.3 | +1,517 / −1,183 / −3,883 |
  | 20 kWh | $1,136 | 8.8 / 12.3 / 15.8 | −1,227 / −5,227 / −9,227 |
  | 24 kWh | $1,156 | 10.4 / 14.5 / 18.7 | −3,077 / −7,877 / −12,677 |
  | 30 kWh | $1,172 | 12.8 / 17.9 / 23.0 | −5,950 / −11,950 / −17,950 |

  13.5 kWh: import 7,761 → 4,726 kWh/yr, export 4,569 → 1,191, self-sufficiency 32% → 59%.
- **Best size:** 5 kWh by both NPV and payback in every cost scenario, but that is partly an artefact: cost is modelled as purely $/kWh with no fixed cost, and no size below 5 kWh was swept. Marginal saving per extra kWh falls fast: 5→10 kWh +$60/kWh/yr, 10→13.5 +$26, 13.5→20 +$10, 20→24 +$5, 24→30 +$3. **Break-even net installed price (NPV = 0):** 5 kWh $1,051/kWh, 10 kWh $757, 13.5 kWh $612, 20 kWh $439, 24 kWh $372, 30 kWh $302 (with a $2,000 fixed cost: $651 / $557 / $464 / $339 / $288 / $235).
- **Sensitivities:**
  - *Feed-in:* savings rise as feed-in falls (exports are worth less, storing them worth more). Feed-in $0 (vs $0.05): 10 kWh $1,127/yr (+15%), 13.5 kWh $1,240 (+16%) — 13.5 kWh at $700/kWh goes from NPV −$1,183 to +$121; at $500/kWh the NPV-best size shifts to 10 kWh. Feed-in doubled ($0.10): savings −15 to −17%.
  - *Battery cost:* the dominant driver (see break-even prices). Every $100/kWh change moves 13.5 kWh NPV by $1,350.
  - *Fixed install cost:* $1,000–2,000 per install lowers NPV equally for every size, so it doesn't change the ranking among the sizes swept, but it pushes 5 kWh to NPV < 0 at $700/kWh+$1,000 fixed. (Real quotes usually cost more per kWh for small batteries, which could favour 10 kWh over 5 kWh — check with quotes.)
  - *Rebate step-down (REFERENCE ONLY, unverified research):* installing from 1 Jan 2027 instead of now would lose ≈ $440 (10 kWh), $594 (13.5 kWh), $880 (24 kWh) of federal rebate; 10 kWh at $700/kWh NPV +$572 → +$132.
- **Recommendation (conditional on placeholder prices):** the economic sweet spot is **about 5–10 kWh usable**; above ~13.5 kWh extra capacity saves almost nothing (the house has little spare solar in winter, and summer evenings are already covered). Do not buy 20–30 kWh for bill savings. **The decision depends mainly on the real net installed price** (needs to be below roughly $750/kWh for 10 kWh, $600/kWh for 13.5 kWh to beat a 5% return over 10 years), then on the feed-in tariff (a lower feed-in makes a battery more worthwhile). If buying, installing before 1 Jan 2027 keeps the higher rebate (unverified).
- **Decision / next steps:** get 2–3 real quotes (net of rebates, with fixed cost) for 5, 10 and 13.5 kWh and the real AGL tariff from a bill, put them in `configs/`, rerun. Then try a TOU-aware policy (e.g. winter off-peak top-up — old code showed +$30–220/yr) and battery degradation.

## 2026-11-28 — VoltX quote — self-consumption backtest (lower bound)
**Tariff prices are still PLACEHOLDERS** (`configs/tariff.yaml`); the quote price is real. Self-consumption is the dumbest policy, so this is the **lower bound** of what this battery would have earned on the real 2025-11-13 → 2026-11-12 data.

- **Quote (screenshot, 2026-11-28):** VoltX Energy — Neovolt AC-coupled 5 kW inverter SPB5k ×1 + Neovolt BW-BAT-9.6P 9.6 kWh ×3 (**28.8 kWh nominal**), extra subboard, 32 A backup protection (two circuits). **$4,465 incl. GST** after $1,310 of discounts. Batteries show no line price → assumed the federal rebate is already deducted (**to confirm**). ≈ $155 per nominal kWh ($172/kWh if only 26 kWh is usable).
- **Run:** `outputs/20261128-134048_voltx_quote` (`configs/battery/voltx_quote.yaml`, sizes 0 / 26 / 27.4 / 28.8 kWh at the same $4,465), commit `e72e009`. Sensitivities: `uv run python scripts/sensitivity.py outputs/20261128-134048_voltx_quote` → `sensitivity.parquet` (324 scenarios), `utilisation.parquet`, `sensitivity_meta.json` (commit `e72e009`; base case re-simulated matches the run to $0.00). Notebook: quote section at the end of `notebooks/analysis.py`.
- **Main result (28.8 kWh, 5 kW, 90% RTE, 0% wear — RTE/wear/lifetime are placeholders):**

  | | No battery | With quote battery |
  |---|---|---|
  | Grid import kWh/yr | 7,761 | 4,307 |
  | Export kWh/yr | 4,569 | 709 |
  | Self-sufficiency | 32% | 62.5% |
  | Bill $/yr (placeholder prices, incl. $1/day supply) | 3,078 | 1,908 |

  **Saving $1,170/yr → simple payback 3.8 yr; NPV at 5%: +$4,566 (10 yr), +$7,675 (15 yr).** Usable 26 / 27.4 kWh: $1,162 / $1,166 per yr, NPV10 +$4,511 / +$4,538 — usable capacity barely matters.
- **Sensitivities (one at a time from the base, 10-yr NPV):** RTE 85% $1,123/yr, +$4,205 · feed-in ×0 $1,363/yr, +$6,056 · feed-in ×2 $977/yr, +$3,076 · import prices ×0.8 $897/yr, +$2,462 · ×1.2 $1,442/yr, +$6,670 · wear 2%/yr +$3,862 · 3%/yr +$3,536 · 15-yr life +$7,675.
  **Worst combination in the grid** (26 kWh, RTE 85%, feed-in ×2, import ×0.8, 3%/yr wear, 10 yr): $659/yr, payback 6.8 yr, **NPV +$40 — still break-even or better; none of the 324 scenarios is NPV-negative.** Max payback in the grid 6.8 yr.
- **Utilisation (28.8 kWh, base):** ≈ 120 equivalent full cycles/yr (0.33/day) — light wear. Nov–Jan: full on ~50–60% of days, ~13 kWh/day discharged. Mar–Apr: never full, empty most days, ~10–11 kWh/day. **May–Jul: never full, empty every day, only ~3.5–4.5 kWh/day (peak charge ~12–15% of capacity)** — in winter most of the battery sits idle under self-consumption.
- **Compared with the Phase 4 sweep** (`outputs/20261124-164502_size_sweep`, same placeholder tariff): best case there was 5 kWh at $500/kWh, NPV10 +$2,755; 10 kWh at $500/$700/$900 per kWh NPV +$2,572 / +$572 / −$1,428; 13.5 kWh +$1,517 / −$1,183 / −$3,883. The quote beats every one of them (+$4,566). Self-consumption alone is oversized for 28.8 kWh — 13.5 kWh already captures $1,071 of the $1,170 — but at this price the extra capacity is nearly free, and it is exactly what a TOU or spot-price policy would use.
- **What would flip the conclusion:**
  - Real savings below ≈ $580/yr (10 yr, no wear) or ≈ $650/yr (3%/yr wear) — about half the placeholder estimate. The real AGL tariff decides this; get it from a bill.
  - **Rebate NOT included in the $4,465:** the federal rebate for 28.8 kWh is ≈ $6,100 (REFERENCE ONLY, unverified: $272/kWh first 14 kWh, 60% next 14). Then the price would be ≈ $10,600 → NPV10 ≈ −$1,560 (positive over 15 yr, ≈ +$1,550). Break-even total price at base: ≈ $9,000 (10 yr), ≈ $12,100 (15 yr).
  - Battery failing well before 10 years with no warranty cover.
- **Open questions for the installer:** usable kWh per module and in total; round-trip efficiency (AC-coupled, i.e. via the existing inverter); continuous charge/discharge power (5 kW?); warranty years and guaranteed end-of-warranty capacity / throughput; is the federal rebate (STCs) already deducted, and is anything conditional on joining a VPP (which provider, what control, does that VPP pay the NSW PDRS incentive); install date vs the rebate step-down on 1 Jan 2027 (rebate depends on install date — get the price guaranteed if it slips into January); are the Neovolt battery and inverter on the CEC approved product list; what the backup protection covers.
- **Decision / next steps:** at the quoted price the lower-bound backtest says buy (subject to the questions above and the real tariff). Upper-side experiments: (1) TOU policy — winter off-peak grid top-up for the evening peak, using the idle winter capacity; (2) Amber Electric spot pricing — needs historical NSW1 wholesale/Amber prices and a price-aware policy (Amber's own SmartShift-like behaviour as the comparison). Note: Amber is a different retailer, so it means switching from AGL.
- **Reproducibility note:** `scripts/build_dataset.py` is not bit-reproducible — a rebuild differs from the Phase 4 parquet only by float noise (≤ 2e-16 kWh), so data sha256 fingerprints differ between rebuilds of the same raw data.
