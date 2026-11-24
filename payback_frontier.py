"""Payback frontier: the most a battery can cost and still pay back within N years.

Run:  python payback_frontier.py
Uses the same data, prices and battery model as battery.py (edit assumptions there).
Max installed cost for N-year payback = N x yearly saving  (simple payback, no wear/price rises).
"""
import contextlib, io, runpy
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

PAYBACKS = [5, 8, 10, 12, 15]
SIZES = list(range(1, 31)) + [13.5]
CALLOUTS = [10, 13.5, 15, 20]

with contextlib.redirect_stdout(io.StringIO()):  # reuse battery.py's model + assumptions quietly
    B = runpy.run_path("battery.py")
simulate, summarise, base = B["simulate"], B["summarise"], B["base"]

rows = []
for cap in sorted(set(SIZES)):
    best = 0.0
    for gc in (False, True):
        imp, exp, _, gch = simulate(cap, gc)
        best = max(best, base.bill - summarise(cap, imp, exp, gch)["bill"])
    rows.append({"size": cap, "saving": best})
S = pd.DataFrame(rows).set_index("size").sort_index()
for n in PAYBACKS:
    S[f"max_total_{n}y"] = S.saving * n
    S[f"max_per_kwh_{n}y"] = S.saving * n / S.index
S.round(0).to_csv("payback_frontier.csv")

pd.set_option("display.width", 200)
print("Max installed cost (after rebates) for each payback target:\n")
tbl = pd.DataFrame({f"{n} yr": [f"${S.loc[c, f'max_total_{n}y']:,.0f} (${S.loc[c, f'max_per_kwh_{n}y']:,.0f}/kWh)" for c in CALLOUTS]
                    for n in PAYBACKS}, index=[f"{c:g} kWh (saves ${S.loc[c, 'saving']:,.0f}/yr)" for c in CALLOUTS])
print(tbl.to_string())

# ---------------- charts ----------------
OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
COL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]  # categorical slots 1-5, fixed order
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})
x = np.array([s for s in S.index if s == int(s)], float)  # smooth integer grid for lines

# P1: total installed cost frontier
fig, ax = plt.subplots(figsize=(11, 5.4))
for n, c in zip(PAYBACKS, COL):
    y = S.loc[x, f"max_total_{n}y"].values
    ax.plot(x, y, color=c, lw=2.2, label=f"{n}-year payback")
for per_kwh in (500, 700, 900):  # reference market-price lines
    ax.plot(x, x * per_kwh, color=INK2, lw=1, ls=":")
    ax.annotate(f"${per_kwh}/kWh", (x[-1], x[-1] * per_kwh), xytext=(6, 0), textcoords="offset points",
                color=INK2, fontsize=8.5, va="center", style="italic")
for cap in (10, 15):
    for n, c in zip((5, 10), (COL[0], COL[2])):
        v = S.loc[cap, f"max_total_{n}y"]
        ax.plot([cap], [v], "o", color=c, ms=8, mec=SURF, mew=2)
        ax.annotate(f"{cap} kWh, {n} yr: ≤ ${v:,.0f}", (cap, v), xytext=(8, -14 if n == 5 else 8),
                    textcoords="offset points", color=INK, fontsize=9.5)
ax.set_xlabel("Battery usable capacity (kWh)"); ax.set_ylabel("Max installed cost after rebates ($)")
ax.set_xlim(0, 30); ax.set_ylim(0); ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("${x:,.0f}"))
ax.legend(loc="upper left", ncol=1, fontsize=9.5)
ax.set_title("P1 · Payback frontier: the most a battery can cost")
ax.text(0, 1.02, "Below a line = pays back faster than that · dotted = typical price per kWh for comparison · "
        "your 15-min data, Nov 25 – Nov 26, assumed NSW TOU prices", transform=ax.transAxes, color=INK2, fontsize=9.5, va="bottom")
fig.tight_layout(); fig.savefig(OUT / "P1_payback_frontier_total.png", bbox_inches="tight"); plt.close(fig)

# P2: per-kWh frontier
fig, ax = plt.subplots(figsize=(11, 5.0))
for n, c in zip(PAYBACKS, COL):
    y = S.loc[x, f"max_per_kwh_{n}y"].values
    ax.plot(x, y, color=c, lw=2.2, label=f"{n}-year payback")
for per_kwh in (500, 700, 900):
    ax.axhline(per_kwh, color=INK2, lw=1, ls=":")
    ax.text(0.4, per_kwh + 25, f"${per_kwh}/kWh", color=INK2, fontsize=8.5, style="italic")
ax.set_xlabel("Battery usable capacity (kWh)"); ax.set_ylabel("Max price per usable kWh ($)")
ax.set_xlim(0, 30); ax.set_ylim(0); ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("${x:,.0f}"))
ax.legend(loc="upper right", ncol=5, fontsize=9.5)
ax.set_title("P2 · Payback frontier per kWh")
ax.text(0, 1.02, "Small batteries can be pricier per kWh and still pay back — every kWh of them gets used daily; "
        "big ones need to be cheap", transform=ax.transAxes, color=INK2, fontsize=9.5, va="bottom")
fig.tight_layout(); fig.savefig(OUT / "P2_payback_frontier_per_kwh.png", bbox_inches="tight"); plt.close(fig)
print("\nsaved charts/P1_payback_frontier_total.png, charts/P2_payback_frontier_per_kwh.png, payback_frontier.csv")
