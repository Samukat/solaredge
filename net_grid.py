"""Cumulative net grid energy (import - export) over the last X days, starting from 0.

Run:  python net_grid.py [X]          (default X = 30)
      python net_grid.py 90
Positive = you bought more than you sold; negative = you sold more than you bought.
Uses the last X *full* days in solar_data.csv (re-run fetch_solar.py first for the newest data).
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

X = int(sys.argv[1]) if len(sys.argv) > 1 else 30
OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
RED, BLUE, AQUA, YELLOW = "#e34948", "#2a78d6", "#1baf7a", "#eda100"
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})

d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert("Australia/Sydney")
d = d.set_index("t").sort_index(); d = d[~d.index.duplicated()]
g = pd.DataFrame({"import": d["importEnergy_Wh"], "export": d["exportEnergy_Wh"]}).fillna(0) / 1000  # kWh per 15 min

end = g.index.max().floor("D")                     # midnight starting the last (partial) day -> exclude it
start = end - pd.Timedelta(days=X)
w = g[(g.index >= start) & (g.index < end)].copy()
w["net"] = w["import"] - w["export"]
cum = w.cumsum()
cum = pd.concat([pd.DataFrame({"import": [0.0], "export": [0.0], "net": [0.0]}, index=[start]), cum])  # start from 0

tot_i, tot_e = w["import"].sum(), w["export"].sum(); net = tot_i - tot_e
print(f"Last {X} days ({start:%d %b %Y} to {(end - pd.Timedelta(days=1)):%d %b %Y}):")
print(f"  Imported {tot_i:,.1f} kWh   Exported {tot_e:,.1f} kWh   Net (import - export) {net:+,.1f} kWh")
print(f"  Average per day: net {net / X:+.1f} kWh  (import {tot_i / X:.1f}, export {tot_e / X:.1f})")

# daily table
daily = w[["import", "export", "net"]].resample("D").sum()
daily["cumulative_net"] = daily["net"].cumsum()
daily.index = daily.index.strftime("%Y-%m-%d")
daily.round(2).to_csv(f"net_grid_last_{X}_days.csv")
if X <= 31:
    print(daily.round(1).to_string())

# chart
fig, ax = plt.subplots(figsize=(11, 4.8))
y = cum["net"]
ax.fill_between(y.index, 0, y, where=y >= 0, color=RED, alpha=0.15, lw=0, interpolate=True)
ax.fill_between(y.index, 0, y, where=y < 0, color=BLUE, alpha=0.15, lw=0, interpolate=True)
ax.plot(y.index, y, color=INK, lw=2, label="Net: import − export")
ax.plot(cum.index, cum["import"], color=AQUA, lw=1.4, alpha=0.9, label="Imported (cumulative)")
ax.plot(cum.index, -cum["export"], color=YELLOW, lw=1.4, alpha=0.9, label="Exported (cumulative, shown negative)")
ax.axhline(0, color=INK2, lw=1)
for s, c in ((y, INK), (cum["import"], AQUA), (-cum["export"], YELLOW)):
    ax.annotate(f"{s.iloc[-1]:+,.0f} kWh", (s.index[-1], s.iloc[-1]), xytext=(6, 0), textcoords="offset points",
                color=INK2, va="center", fontsize=9.5)
ax.set_ylabel("kWh since start of window")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b" if X <= 120 else "%b %y"))
ax.legend(loc="upper left", ncol=3, fontsize=9.5)
ax.set_title(f"Net grid energy over the last {X} days")
ax.text(0, 1.02, f"{start:%d %b %Y} – {(end - pd.Timedelta(days=1)):%d %b %Y} · starts at 0 · "
        f"red area = net buying, blue = net selling · net {net:+,.1f} kWh ({net / X:+.1f}/day)",
        transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
fig.tight_layout()
name = OUT / f"net_grid_last_{X}_days.png"
fig.savefig(name, bbox_inches="tight"); plt.close(fig)
print(f"Saved {name} and net_grid_last_{X}_days.csv")
