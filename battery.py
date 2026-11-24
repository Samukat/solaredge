"""Simulate a home battery on your real 15-minute grid data.  Run:  python battery.py

The battery sits behind the meter:
  - charges from energy you would have EXPORTED (solar surplus)
  - discharges into energy you would have IMPORTED (house demand the solar didn't cover)
Optional winter strategy also tops the battery up from the grid at off-peak rates and uses it in the
evening peak.

Everything you may want to change is in the ASSUMPTIONS block. Prices are NOT from your bill.
"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# ======================= ASSUMPTIONS (edit me) =======================
PERIOD = ("2025-11-13", "2026-11-12")      # 12 full months, no outage
SIZES_KWH = [0, 5, 10, 13.5, 20, 30]         # usable capacity
FOCUS_KWH = 13.5                             # size used for the detailed charts
POWER_KW = 5.0                               # max charge/discharge power
ROUND_TRIP = 0.90                            # round-trip efficiency
RESERVE = 0.0                                # fraction kept as backup reserve (0 = use it all)
# Time-of-use import prices ($/kWh, incl. GST) and feed-in - typical NSW-style, check your bill
PRICE_PEAK, PRICE_SHOULDER, PRICE_OFFPEAK = 0.55, 0.33, 0.25
PEAK_HOURS = (15, 21)                        # 3 pm - 9 pm, every day
OFFPEAK_HOURS = (22, 7)                      # 10 pm - 7 am
FEED_IN = 0.05                               # $/kWh you get for exports
GRID_CHARGE_MONTHS = [5, 6, 7, 8]            # strategy B: off-peak grid top-up (Sep tested: loses money)
NET_COST_PER_KWH = [500, 700, 900]           # installed cost after rebates, $ per usable kWh (scenarios)
# =====================================================================

OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA, YELLOW, VIOLET = "#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#6250d6"
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})


def finish(fig, ax, name, title, sub):
    ax.set_title(title); ax.text(0, 1.02, sub, transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
    fig.tight_layout(); fig.savefig(OUT / name, bbox_inches="tight"); plt.close(fig); print("saved", OUT / name)


# ---------- data ----------
d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert("Australia/Sydney")
d = d.set_index("t").sort_index(); d = d[~d.index.duplicated()]
_tz = d.index.tz
d = d[(d.index >= pd.Timestamp(PERIOD[0], tz=_tz)) & (d.index < pd.Timestamp(PERIOD[1], tz=_tz) + pd.Timedelta(days=1))]
IMP = d["importEnergy_Wh"].fillna(0).values / 1000
EXP = d["exportEnergy_Wh"].fillna(0).values / 1000
H = d.index.hour.values; M = d.index.month.values
is_peak = (H >= PEAK_HOURS[0]) & (H < PEAK_HOURS[1])
is_off = (H >= OFFPEAK_HOURS[0]) | (H < OFFPEAK_HOURS[1])
PRICE = np.where(is_peak, PRICE_PEAK, np.where(is_off, PRICE_OFFPEAK, PRICE_SHOULDER))
DT = 0.25
eta = np.sqrt(ROUND_TRIP)  # applied on the way in and on the way out
days = (d.index[-1] - d.index[0]).total_seconds() / 86400


# Forecast of tomorrow's spare solar for the overnight top-up = the PREVIOUS day's exports (no hindsight).
_exp_day = pd.Series(EXP, index=d.index).resample("D").sum()
_upcoming = (d.index + pd.to_timedelta(np.where(H >= OFFPEAK_HOURS[0], 1, 0), unit="D")).normalize()
FORECAST_SURPLUS = _exp_day.shift(1).reindex(_upcoming.tz_localize(None).tz_localize(d.index.tz, ambiguous="NaT",
                                                                                             nonexistent="shift_forward")).fillna(0).values


def simulate(cap, grid_charge=False):
    n = len(IMP); soc = 0.0; lo = cap * RESERVE; pmax = POWER_KW * DT
    imp = IMP.copy(); exp = EXP.copy(); socs = np.zeros(n); gcharge = np.zeros(n)
    gc_month = np.isin(M, GRID_CHARGE_MONTHS) if grid_charge else np.zeros(n, bool)
    for i in range(n):
        if cap > 0:
            # 1) store solar surplus
            room = (cap - soc) / eta
            c = min(EXP[i], pmax, room)
            soc += c * eta; exp[i] -= c
            hold = gc_month[i] and is_off[i]  # top-up mode: keep cheap night energy for peak/shoulder
            # 2) cover demand
            dch = 0.0
            if not hold:
                avail = (soc - lo) * eta
                dch = min(IMP[i], pmax - c, max(avail, 0))
                soc -= dch / eta; imp[i] -= dch
            # 3) winter: top up from grid at off-peak, leaving room for tomorrow's expected spare solar
            if hold:
                target = max(0.0, cap - FORECAST_SURPLUS[i] * eta)
                g = min(pmax - c, (target - soc) / eta)
                if g > 0:
                    soc += g * eta; imp[i] += g; gcharge[i] = g
        socs[i] = soc
    return imp, exp, socs, gcharge


def summarise(cap, imp, exp, gch):
    cost = (imp * PRICE).sum() - (exp * FEED_IN).sum()
    return {"size": cap, "import": imp.sum(), "export": exp.sum(), "net": imp.sum() - exp.sum(),
            "peak_import": imp[is_peak].sum(), "grid_charged": gch.sum(), "bill": cost}


rows, sims = [], {}
for strat, gc in (("Solar only", False), ("Solar + winter off-peak top-up", True)):
    for cap in SIZES_KWH:
        imp, exp, soc, gch = simulate(cap, gc)
        r = summarise(cap, imp, exp, gch); r["strategy"] = strat; rows.append(r)
        sims[(strat, cap)] = (imp, exp, soc, gch)
R = pd.DataFrame(rows)
base = R[(R["size"] == 0) & (R.strategy == "Solar only")].iloc[0]
cons = d["consumptionEnergy_Wh"].sum() / 1000; prod = d["production_Wh"].fillna(0).sum() / 1000
R["saving"] = base.bill - R.bill
R["import_cut_%"] = 100 * (1 - R["import"] / base["import"])
R["self_suff_%"] = 100 * (1 - R["import"] / cons)  # share of use NOT bought from the grid (grid-charging counts as bought)

# ---------- sanity check: energy balance (no battery) ----------
print(f"Period {PERIOD[0]} to {PERIOD[1]} ({days:.0f} days): use {cons:,.0f} kWh, solar {prod:,.0f} kWh, "
      f"import {base['import']:,.0f}, export {base['export']:,.0f}")
print(f"  balance check: solar + import - export = {prod + base['import'] - base['export']:,.0f} vs use {cons:,.0f}")
print(f"  baseline bill (energy only, assumed prices): ${base.bill:,.0f}/yr\n")
show = R[["strategy", "size", "import", "export", "peak_import", "grid_charged", "self_suff_%", "bill", "saving"]].copy()
print(show.round({"size": 1, "import": 0, "export": 0, "peak_import": 0, "grid_charged": 0, "self_suff_%": 0,
                  "bill": 0, "saving": 0}).to_string(index=False))
for c in NET_COST_PER_KWH:
    print(f"\nPayback at ${c}/kWh net installed:")
    for _, r in R[R["size"] > 0].iterrows():
        cost = c * r["size"]
        print(f"  {r.strategy:<32} {r['size']:>5} kWh: cost ${cost:,.0f}, saves ${r.saving:,.0f}/yr -> "
              f"{cost / r.saving:.1f} yrs" if r.saving > 0 else "  n/a")

# ---------- B1: import / export vs size ----------
fig, ax = plt.subplots(figsize=(11, 4.8))
s1 = R[R.strategy == "Solar only"]
ax.plot(s1["size"], s1["import"], "o-", color=AQUA, ms=8, mec=SURF, mew=2, label="Bought from grid")
ax.plot(s1["size"], s1["export"], "o-", color=YELLOW, ms=8, mec=SURF, mew=2, label="Sold to grid")
for _, r in s1.iterrows():
    ax.annotate(f"{r['import']:,.0f}", (r["size"], r["import"]), xytext=(0, 9), textcoords="offset points", ha="center", color=INK2, fontsize=9)
    ax.annotate(f"{r['export']:,.0f}", (r["size"], r["export"]), xytext=(0, -15), textcoords="offset points", ha="center", color=INK2, fontsize=9)
ax.set_xlabel("Battery usable capacity (kWh)"); ax.set_ylabel("kWh per year"); ax.set_ylim(0); ax.legend(loc="upper right")
ax.set_xticks(SIZES_KWH)
finish(fig, ax, "B1_import_export_vs_size.png", "B1 · How much a battery cuts what you buy",
       f"Simulated on your real 15-min data, {PERIOD[0]} – {PERIOD[1]} · {POWER_KW:g} kW, {ROUND_TRIP:.0%} round-trip · solar charging only")

# ---------- B2: annual saving vs size, both strategies ----------
fig, ax = plt.subplots(figsize=(11, 4.8))
for strat, c in (("Solar only", BLUE), ("Solar + winter off-peak top-up", VIOLET)):
    s = R[R.strategy == strat]
    ax.plot(s["size"], s["saving"], "o-", color=c, ms=8, mec=SURF, mew=2, label=strat)
    off = -16 if strat == "Solar only" else 9
    for _, r in s[s["size"] > 0].iterrows():
        ax.annotate(f"${r.saving:,.0f}", (r["size"], r.saving), xytext=(0, off), textcoords="offset points", ha="center", color=c, fontsize=9)
ax.set_xlabel("Battery usable capacity (kWh)"); ax.set_ylabel("$ saved per year"); ax.set_ylim(0); ax.legend(loc="upper left")
ax.set_xticks(SIZES_KWH)
finish(fig, ax, "B2_saving_vs_size.png", "B2 · Yearly bill saving by battery size",
       f"Assumed prices: peak ${PRICE_PEAK}, shoulder ${PRICE_SHOULDER}, off-peak ${PRICE_OFFPEAK}, feed-in ${FEED_IN} per kWh · "
       f"baseline ${base.bill:,.0f}/yr")

# ---------- B3: payback ----------
fig, ax = plt.subplots(figsize=(11, 4.8)); xs = np.array([s for s in SIZES_KWH if s > 0]); w = 0.26
best = R[R.strategy == "Solar + winter off-peak top-up"].set_index("size")
for i, (c, col) in enumerate(zip(NET_COST_PER_KWH, (AQUA, BLUE, ORANGE))):
    pb = [c * s / best.loc[s, "saving"] for s in xs]
    bars = ax.bar(np.arange(len(xs)) + (i - 1) * w, pb, w * 0.92, color=col, label=f"${c}/kWh net installed")
    for b, v in zip(bars, pb):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.3, f"{v:.0f}", ha="center", color=INK2, fontsize=9)
ax.axhline(10, color=INK2, ls=":", lw=1); ax.text(-0.45, 10.3, "typical 10-yr warranty", color=INK2, fontsize=9, ha="left")
ax.set_xticks(range(len(xs))); ax.set_xticklabels([f"{s:g} kWh" for s in xs]); ax.set_ylabel("Simple payback (years)")
ax.legend(loc="upper left")
finish(fig, ax, "B3_payback.png", "B3 · Simple payback (best strategy)",
       "Cost after rebates is a scenario, not a quote · ignores battery wear, price rises and finance costs")

# ---------- B4: monthly bill before/after ----------
imp13, exp13, soc13, gch13 = sims[("Solar only", FOCUS_KWH)]
impB, expB, socB, gchB = sims[("Solar + winter off-peak top-up", FOCUS_KWH)]
def bill(imp, exp):
    return pd.Series(imp * PRICE - exp * FEED_IN, index=d.index).resample("MS").sum()
mon = pd.DataFrame({"No battery": bill(IMP, EXP), f"{FOCUS_KWH:g} kWh, solar only": bill(imp13, exp13),
                    f"{FOCUS_KWH:g} kWh + winter off-peak top-up": bill(impB, expB)})
fig, ax = plt.subplots(figsize=(11, 4.8)); x = np.arange(len(mon)); w = 0.27
for i, (col, c) in enumerate(zip(mon.columns, (GRID, AQUA, VIOLET))):
    ax.bar(x + (i - 1) * w, mon[col], w * 0.92, color=c, edgecolor=INK2 if i == 0 else c, linewidth=0.6 if i == 0 else 0, label=col)
ax.axhline(0, color=INK2, lw=1)
ax.set_xticks(x); ax.set_xticklabels([f"{t:%b %y}" for t in mon.index], rotation=45, ha="right")
ax.set_ylabel("$ energy cost (imports − feed-in)"); ax.legend(loc="upper left", fontsize=9.5)
finish(fig, ax, "B4_monthly_bill.png", f"B4 · Monthly energy cost with a {FOCUS_KWH:g} kWh battery",
       "Summer: battery wipes out most of the bill · winter: little spare solar, so savings are small; off-peak top-up helps a bit")
print("Monthly cost:")
print(mon.round(0).to_string())

# ---------- B5: how often the battery fills / empties ----------
dfsoc = pd.Series(soc13, index=d.index)
daymax = dfsoc.resample("D").max() / FOCUS_KWH; daymin = dfsoc.resample("D").min() / FOCUS_KWH
full = (daymax > 0.98).groupby(daymax.index.month).mean() * 100
empty = (daymin < 0.02).groupby(daymin.index.month).mean() * 100
fig, ax = plt.subplots(figsize=(11, 4.6)); x = np.arange(1, 13); w = 0.38
ax.bar(x - w / 2, full.reindex(x).values, w * 0.92, color=YELLOW, label="Days battery reached full")
ax.bar(x + w / 2, empty.reindex(x).values, w * 0.92, color=BLUE, label="Days battery ran empty")
ax.set_xticks(x); ax.set_xticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
ax.set_ylabel("% of days"); ax.set_ylim(0, 105); ax.legend(loc="lower left", ncol=2)
finish(fig, ax, "B5_full_empty_by_month.png", f"B5 · How hard a {FOCUS_KWH:g} kWh battery works (solar only)",
       "Full + empty most days = well sized · rarely full = not enough spare solar · rarely empty = too big")

# ---------- B6: example days ----------
def example(ax, date, title):
    sl = slice(date, date + " 23:59")
    idx = d.loc[sl].index
    i0, i1 = d.index.get_loc(idx[0]), d.index.get_loc(idx[-1]) + 1
    use = d["consumptionPower_W"].iloc[i0:i1].values / 1000
    pv = d["production_Wh"].fillna(0).iloc[i0:i1].values * 4 / 1000
    ax.fill_between(idx, pv, color=YELLOW, alpha=0.35, lw=0, label="Solar")
    ax.plot(idx, use, color=ORANGE, lw=1.6, label="House use")
    ax.plot(idx, imp13[i0:i1] * 4, color=AQUA, lw=1.6, label="Grid import with battery")
    ax2 = ax.twinx(); ax2.plot(idx, soc13[i0:i1], color=BLUE, lw=2, ls="--", label="Battery charge (kWh)")
    ax2.set_ylim(0, FOCUS_KWH * 1.05); ax2.set_ylabel("Battery kWh", color=INK2); ax2.grid(False)
    ax2.spines[["top", "left"]].set_visible(False)
    ax.set_title(title, fontsize=12, pad=6); ax.set_ylabel("kW"); ax.set_ylim(0)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=d.index.tz))
    return ax2


daily_exp = pd.Series(EXP, index=d.index).resample("D").sum()
daily_use = (d["consumptionEnergy_Wh"] / 1000).resample("D").sum()
daily_imp = pd.Series(IMP, index=d.index).resample("D").sum()
def typical(series, lo, hi, q):  # day whose value is closest to the q-quantile within the date range
    s_ = series[lo:hi]; return (s_ - s_.quantile(q)).abs().idxmin().strftime("%Y-%m-%d")
_su = daily_use["2025-12-01":"2026-02-28"]; _ok = _su[(_su > _su.quantile(0.4)) & (_su < _su.quantile(0.6))].index
summer = daily_exp[_ok].idxmax().strftime("%Y-%m-%d")           # sunny day with typical household use
winter = typical(daily_imp, "2026-06-01", "2026-08-31", 0.5)      # median winter import day
fig, axes = plt.subplots(1, 2, figsize=(12, 4.6))
a2 = example(axes[0], summer, f"Sunny summer day, typical use ({pd.Timestamp(summer):%d %b %Y})")
example(axes[1], winter, f"Typical winter day ({pd.Timestamp(winter):%d %b %Y})")
h1, l1 = axes[0].get_legend_handles_labels(); h2, l2 = a2.get_legend_handles_labels()
fig.legend(h1 + h2, l1 + l2, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.05))
fig.tight_layout(rect=(0, 0.04, 1, 0.9))
fig.suptitle(f"B6 · What a {FOCUS_KWH:g} kWh battery does on a real day", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.925, "Summer: fills by midday, carries the house through the night · winter: little spare solar to store",
         color=INK2, fontsize=10)
fig.savefig(OUT / "B6_example_days.png", bbox_inches="tight"); plt.close(fig); print("saved", OUT / "B6_example_days.png")

R.round(1).to_csv("battery_results.csv", index=False)
print("Saved battery_results.csv")
