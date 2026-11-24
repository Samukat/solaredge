"""Make 10 charts from solar_data.csv into charts/.  Run:  python make_charts.py"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.colors import LinearSegmentedColormap

OUT = Path("charts"); OUT.mkdir(exist_ok=True)

# ---- palette (dataviz reference, light mode) ----
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
C = {"production": BLUE, "consumption": ORANGE, "import": AQUA, "export": YELLOW}
SEQ = LinearSegmentedColormap.from_list("blue", ["#f4f8fd", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"])
SEQ_O = LinearSegmentedColormap.from_list("orange", ["#fdf6f2", "#fbd9c8", "#f3a47f", "#eb6834", "#b8461b", "#7a2b0d"])

plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 2, "figure.dpi": 130,
})


def finish(fig, ax, name, subtitle):
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
    fig.tight_layout()
    fig.savefig(OUT / name, bbox_inches="tight")
    plt.close(fig)
    print("saved", OUT / name)


# ---- load ----
d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True).dt.tz_convert("Australia/Sydney")
d = d.set_index("t").drop(columns="timestamp").sort_index()
d = d[~d.index.duplicated()]
d = d[d.index < d.index.max().floor("D")]  # drop today's partial day
E = pd.DataFrame({
    "production": d["production_Wh"].fillna(0),
    "consumption": d["consumptionEnergy_Wh"],
    "import": d["importEnergy_Wh"],
    "export": d["exportEnergy_Wh"],
}) / 1000  # kWh per 15 min
daily = E.resample("D").sum(min_count=1)
monthly = E.resample("MS").sum(min_count=1)
kw = d["production_Wh"] * 4 / 1000  # average kW in each 15-min slot
span = f"{daily.index.min():%d %b %Y} – {daily.index.max():%d %b %Y}"

# 1. Daily production vs consumption trend
fig, ax = plt.subplots(figsize=(11, 4.8))
for k in ("production", "consumption"):
    ax.plot(daily.index, daily[k], color=C[k], alpha=0.18, lw=1)
    r = daily[k].rolling(30, center=True, min_periods=10).mean()
    ax.plot(r.index, r, color=C[k], label=f"{k.title()} (30-day avg)")
    ax.annotate(k.title(), (r.dropna().index[-1], r.dropna().iloc[-1]), xytext=(6, 0),
                textcoords="offset points", color=INK2, va="center", fontsize=10)
ax.set_ylabel("kWh per day"); ax.set_ylim(0)
ax.legend(loc="upper left", ncol=2)
ax.set_title("1 · Daily solar production vs household use")
finish(fig, ax, "01_daily_trend.png", f"Faint lines = each day, bold = 30-day average · {span}")

# 2. Monthly energy balance
fig, ax = plt.subplots(figsize=(11, 4.8))
m = monthly.iloc[:]
x = np.arange(len(m)); w = 0.2
for i, k in enumerate(["production", "consumption", "import", "export"]):
    ax.bar(x + (i - 1.5) * w, m[k], w * 0.9, color=C[k], label=k.title())
ax.set_xticks(x[::2]); ax.set_xticklabels([f"{t:%b %y}" for t in m.index[::2]], rotation=45, ha="right")
ax.set_ylabel("kWh per month"); ax.legend(ncol=4, loc="upper left")
ax.set_title("2 · Monthly energy balance")
finish(fig, ax, "02_monthly_balance.png", "Production, house use, bought from grid (import), sold to grid (export)")

# 3. 12:00 production over time — distribution per month
dead_days = daily.index[daily.production < 0.5].date  # system-off days (outage)
noon = kw[(kw.index.hour == 12) & (kw.index.minute == 0)].dropna()
noon = noon[~pd.Index(noon.index.date).isin(dead_days)]
outage_txt = (f"{len(dead_days)} system-off days excluded ({min(dead_days):%d %b %y} – {max(dead_days):%d %b %y})"
              if len(dead_days) else "")
fig, ax = plt.subplots(figsize=(11, 4.8))
ax.scatter(noon.index, noon, s=9, color=BLUE, alpha=0.35, lw=0, label="Each day at 12:00")
mq = noon.resample("MS").quantile([0.1, 0.5, 0.9]).unstack()
mid = mq.index + pd.Timedelta(days=14)
ax.fill_between(mid, mq[0.1], mq[0.9], color=BLUE, alpha=0.12, lw=0, label="Monthly 10th–90th percentile")
ax.plot(mid, mq[0.5], color="#1c5cab", label="Monthly median")
ax.set_ylabel("Average kW, 12:00–12:15"); ax.set_ylim(0)
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
ax.legend(loc="upper left", ncol=3)
ax.set_title("3 · Solar output at 12:00 over time")
finish(fig, ax, "03_noon_over_time.png", f"Summer peaks, winter dips; low dots are cloudy days · {outage_txt}")

# 4. General distribution of production (all daytime slots vs 12:00 slot)
day_kw = kw[kw > 0.02].dropna()
bins = np.linspace(0, max(day_kw.max(), noon.max()) * 1.02, 45)
fig, ax = plt.subplots(figsize=(11, 4.8))
ax.hist(day_kw, bins=bins, density=True, color=BLUE, alpha=0.55, label=f"All daytime 15-min slots (n={len(day_kw):,})",
        edgecolor=SURF, linewidth=1)
ax.hist(noon, bins=bins, density=True, histtype="step", color=ORANGE, lw=2, label=f"12:00 slot only (n={len(noon):,})")
for s, c, lab in ((day_kw, BLUE, "all"), (noon, ORANGE, "12:00")):
    ax.axvline(s.median(), color=c, ls="--", lw=1.2)
    ax.text(s.median(), ax.get_ylim()[1] * (0.93 if lab == "12:00" else 0.85), f" median {lab}: {s.median():.2f} kW",
            color=INK2, fontsize=9.5)
ax.set_xlabel("Average production power in a 15-min slot (kW)"); ax.set_ylabel("Share of slots (density)")
ax.legend(loc="upper right")
ax.set_title("4 · Distribution of solar output")
finish(fig, ax, "04_production_distribution.png",
       f"System peak rating 7.08 kWp · max observed {day_kw.max():.2f} kW · {outage_txt}")

# 5. Heatmap: production by time of day × date
piv = (kw.fillna(0).to_frame("kw").assign(date=lambda x: x.index.date, tod=lambda x: x.index.hour + x.index.minute / 60)
       .pivot_table(index="tod", columns="date", values="kw", aggfunc="mean"))
piv = piv.loc[4:21]
fig, ax = plt.subplots(figsize=(11, 4.8))
im = ax.imshow(piv.values, aspect="auto", cmap=SEQ, origin="lower", interpolation="nearest",
               extent=[mdates.date2num(piv.columns[0]), mdates.date2num(piv.columns[-1]), piv.index[0], piv.index[-1] + .25])
ax.xaxis_date(); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y")); ax.grid(False)
ax.set_ylabel("Time of day"); ax.set_yticks(range(5, 22, 2)); ax.set_yticklabels([f"{h:02d}:00" for h in range(5, 22, 2)])
fig.colorbar(im, ax=ax, label="kW", pad=0.01)
ax.set_title("5 · When the sun produces: every 15 minutes since 2024")
finish(fig, ax, "05_production_heatmap.png", "Longer, stronger days in summer; daylight-saving shifts visible as steps")

# 6. Average daily profile, summer vs winter
prof = E[["production", "consumption"]].copy() * 4  # kWh/15min -> avg kW
prof["tod"] = prof.index.hour + prof.index.minute / 60
prof["season"] = np.select([prof.index.month.isin([12, 1, 2]), prof.index.month.isin([6, 7, 8])], ["Summer", "Winter"], "")
fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), sharey=True)
for ax, s in zip(axes, ["Summer", "Winter"]):
    p = prof[prof.season == s].groupby("tod")[["production", "consumption"]].mean()
    for k in ("production", "consumption"):
        ax.plot(p.index, p[k], color=C[k], label=k.title())
    ax.fill_between(p.index, np.minimum(p.production, p.consumption), color=AQUA, alpha=0.15, lw=0, label="Solar used at home")
    ax.set_title(f"{s} (Dec–Feb)" if s == "Summer" else f"{s} (Jun–Aug)", fontsize=12, pad=8)
    ax.set_xticks(range(0, 25, 4)); ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 25, 4)]); ax.set_xlim(0, 24)
axes[0].set_ylabel("Average kW"); axes[0].legend(loc="upper left")
fig.suptitle("6 · Typical day: production vs household use", x=0.01, ha="left", fontweight="bold", fontsize=14)
fig.tight_layout(); fig.savefig(OUT / "06_daily_profile_seasons.png", bbox_inches="tight"); plt.close(fig)
print("saved", OUT / "06_daily_profile_seasons.png")

# 7. Self-sufficiency & self-consumption per month
self_used = (monthly.production - monthly.export).clip(lower=0)
ss = 100 * self_used / monthly.consumption
sc = 100 * self_used / monthly.production
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.plot(ss.index, ss, color=AQUA, marker="o", ms=5, label="Self-sufficiency: % of house use covered by solar")
ax.plot(sc.index, sc, color=BLUE, marker="o", ms=5, label="Self-consumption: % of solar used at home (rest exported)")
ax.set_ylim(0, 100); ax.set_ylabel("%"); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
ax.legend(loc="upper left")
ax.set_title("7 · How much of your solar you use, and how much of your use is solar")
finish(fig, ax, "07_self_sufficiency.png", f"Overall: {100*self_used.sum()/monthly.consumption.sum():.0f}% self-sufficient, "
       f"{100*self_used.sum()/monthly.production.sum():.0f}% of solar used at home")

# 8. Household consumption heatmap: time of day × month
cp = (E["consumption"] * 4).to_frame("kw").assign(m=lambda x: x.index.month, tod=lambda x: x.index.hour)
cpiv = cp.pivot_table(index="tod", columns="m", values="kw", aggfunc="mean")
fig, ax = plt.subplots(figsize=(11, 4.8))
im = ax.imshow(cpiv.values, aspect="auto", cmap=SEQ_O, origin="lower")
ax.set_xticks(range(12)); ax.set_xticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
ax.set_yticks(range(0, 24, 3)); ax.set_yticklabels([f"{h:02d}:00" for h in range(0, 24, 3)]); ax.grid(False)
fig.colorbar(im, ax=ax, label="Average kW", pad=0.01)
ax.set_title("8 · When the house uses power (all years averaged)")
finish(fig, ax, "08_consumption_heatmap.png", "Darker = higher average household demand")

# 9. Grid voltage rises as you export
v = d[["inverter_voltage_V", "exportPower_W"]].dropna()
v = v[v.inverter_voltage_V > 150]
fig, ax = plt.subplots(figsize=(11, 4.8))
hb = ax.hexbin(v.exportPower_W / 1000, v.inverter_voltage_V, gridsize=60, cmap=SEQ, mincnt=1, bins="log")
fig.colorbar(hb, ax=ax, label="Number of 15-min slots (log)", pad=0.01)
ax.axhline(253, color="#d03b3b", lw=1.2, ls="--"); ax.text(0.02, 253.3, "253 V – top of Australian limit (230 V +10%)", color=INK2, fontsize=9.5)
ax.set_xlabel("Export power (kW)"); ax.set_ylabel("Inverter AC voltage (V)"); ax.grid(False)
ax.set_title("9 · Grid voltage vs export")
finish(fig, ax, "09_voltage_vs_export.png", f"Voltage stays well under the limit (max {v.inverter_voltage_V.max():.0f} V); exporting lifts it only a few volts")

# 10. Cumulative import vs export
cum = daily[["import", "export"]].cumsum()
fig, ax = plt.subplots(figsize=(11, 4.6))
for k in ("import", "export"):
    ax.plot(cum.index, cum[k], color=C[k], label=f"{'Bought from grid' if k == 'import' else 'Sold to grid'}")
    ax.annotate(f"{cum[k].iloc[-1]:,.0f} kWh", (cum.index[-1], cum[k].iloc[-1]), xytext=(6, 0),
                textcoords="offset points", color=INK2, va="center")
ax.set_ylabel("Cumulative kWh"); ax.set_ylim(0); ax.legend(loc="upper left")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
ax.set_title("10 · Running total: grid imports vs exports")
finish(fig, ax, "10_cumulative_grid.png", f"Since {daily.index.min():%d %b %Y}")

# summary
tot = daily.sum()
print("\nTotals kWh:", tot.round(0).to_dict())
print("Best day:", daily.production.idxmax().date(), round(daily.production.max(), 1), "kWh;",
      "noon median kW:", round(noon.median(), 2), "max slot kW:", round(day_kw.max(), 2))
print("Voltage pct >253V:", round(100 * (v.inverter_voltage_V > 253).mean(), 2))
