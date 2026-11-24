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
