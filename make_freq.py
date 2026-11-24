"""Quick frequency analysis: spectra of solar/use/import + grid-frequency behaviour.  Run:  python make_freq.py"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "font.size": 10.5, "axes.titlesize": 14, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.titlepad": 26, "legend.frameon": False, "lines.linewidth": 1.6, "figure.dpi": 130,
})


def finish(fig, ax, name, title, sub):
    ax.set_title(title); ax.text(0, 1.02, sub, transform=ax.transAxes, color=INK2, fontsize=10, va="bottom")
    fig.tight_layout(); fig.savefig(OUT / name, bbox_inches="tight"); plt.close(fig); print("saved", OUT / name)


d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True)  # UTC: evenly spaced, no daylight-saving jumps
d = d.set_index("t").drop(columns="timestamp").sort_index()
d = d[~d.index.duplicated()]
H = pd.DataFrame({
    "Solar production": d["production_Wh"].fillna(0),
    "Household use": d["consumptionEnergy_Wh"],
    "Grid import": d["importEnergy_Wh"],
}).resample("1h").sum(min_count=1).interpolate(limit=6).fillna(0) / 1000  # kWh per hour
COL = {"Solar production": BLUE, "Household use": ORANGE, "Grid import": AQUA}

# F1. Amplitude spectrum (FFT) - which cycles dominate
fig, ax = plt.subplots(figsize=(11, 5))
for name, s in H.items():
    x = (s - s.mean()).values * np.hanning(len(s))
    amp = np.abs(np.fft.rfft(x)) / len(x) * 4  # ~kWh/h amplitude (Hann-corrected)
    f = np.fft.rfftfreq(len(x), d=1 / 24)  # cycles per day
    m = f > 0
    ax.plot(1 / f[m], amp[m], color=COL[name], label=name, alpha=0.9)
for p, lab in ((365.25, "1 year"), (7, "1 week"), (1, "24 h"), (0.5, "12 h"), (1 / 3, "8 h")):
    ax.axvline(p, color=INK2, ls=":", lw=1); ax.text(p, 1.0, f" {lab}", transform=ax.get_xaxis_transform(), color=INK2, fontsize=9, va="top")
ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlim(500, 2 / 24); ax.set_ylim(1e-4)
ax.set_xlabel("Cycle length (days, log scale)"); ax.set_ylabel("Amplitude (kWh/h, log)"); ax.legend(loc="lower left")
finish(fig, ax, "F1_spectrum.png", "F1 · Frequency spectrum: which cycles drive the data",
       "FFT of hourly data, Jan 2024 – Nov 2026 · peaks = repeating patterns; 12 h / 8 h = harmonics of the daily shape")

# F2. Strength of key cycles (bar summary)
def band_power(s, period_days, tol=0.03):
    x = (s - s.mean()).values; P = np.abs(np.fft.rfft(x)) ** 2; f = np.fft.rfftfreq(len(x), d=1 / 24)
    m = np.abs(f - 1 / period_days) <= max(tol / period_days, f[1] * 1.01)  # at least ±1 FFT bin
    return P[m].sum() / P[1:].sum() * 100

cycles = [("Yearly", 365.25), ("Weekly", 7), ("Daily", 1), ("12-hour", 0.5)]
fig, ax = plt.subplots(figsize=(11, 4.6)); w = 0.26; xi = np.arange(len(cycles))
for i, (name, s) in enumerate(H.items()):
    vals = [band_power(s, p) for _, p in cycles]
    bars = ax.bar(xi + (i - 1) * w, vals, w * 0.92, color=COL[name], label=name)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.6, f"{v:.0f}%", ha="center", color=INK2, fontsize=9)
ax.set_xticks(xi); ax.set_xticklabels([c for c, _ in cycles]); ax.set_ylabel("% of total variance")
ax.set_ylim(0, ax.get_ylim()[1] * 1.15); ax.legend(ncol=3, loc="upper left")
finish(fig, ax, "F2_cycle_strength.png", "F2 · How much of the variation each cycle explains",
       "Share of spectral power within ±3% of each cycle · weekly ≈ 0 means no weekday/weekend pattern")

# F3. Daily-cycle spectrogram-ish: daily amplitude of the 24 h cycle over time (house use vs solar)
fig, ax = plt.subplots(figsize=(11, 4.6))
for name in ("Solar production", "Household use"):
    s = H[name]
    daily_amp = s.groupby(s.index.floor("D")).agg(lambda v: v.max() - v.min() if len(v) >= 20 else np.nan)
    ax.plot(daily_amp.index, daily_amp.rolling(14, center=True, min_periods=5).mean(), color=COL[name], label=name, lw=2)
ax.set_ylabel("Daily swing (max − min hour, kWh/h)"); ax.set_ylim(0); ax.legend(loc="upper left")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
finish(fig, ax, "F3_daily_cycle_strength.png", "F3 · Strength of the 24-hour cycle over time",
       "14-day average of each day's peak-to-trough swing · gap in solar = Jan–Mar 2025 outage")

# F4. Grid frequency: daily median + spread over time
gf = d["inverter_frequency_Hz"].dropna(); gf = gf[(gf > 49) & (gf < 51)]
q = gf.groupby(gf.index.floor("D")).quantile([0.01, 0.5, 0.99]).unstack()
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.fill_between(q.index, q[0.01], q[0.99], color=BLUE, alpha=0.15, lw=0, label="Daily 1st–99th percentile")
ax.plot(q.index, q[0.5], color=BLUE, lw=1.2, label="Daily median")
ax.axhline(50, color=INK2, ls=":", lw=1)
ax.set_ylabel("Hz"); ax.legend(loc="upper left", ncol=2); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
finish(fig, ax, "F4_grid_freq_over_time.png", "F4 · Grid frequency over time",
       f"Daytime 15-min readings · mean {gf.mean():.3f} Hz, std {gf.std()*1000:.1f} mHz, range {gf.min():.2f}–{gf.max():.2f} Hz")

# F5. Grid frequency by local time of day
loc = gf.copy(); loc.index = loc.index.tz_convert("Australia/Sydney")
tod = loc.index.hour + loc.index.minute / 60
cnt = loc.groupby(tod).size()
g = loc.groupby(tod).agg(["mean", "std"])[cnt >= 300]
fig, ax = plt.subplots(figsize=(11, 4.6))
ax.fill_between(g.index, g["mean"] - g["std"], g["mean"] + g["std"], color=BLUE, alpha=0.15, lw=0, label="±1 std")
ax.plot(g.index, g["mean"], color=BLUE, lw=2, label="Mean")
ax.axhline(50, color=INK2, ls=":", lw=1)
ax.set_xticks(range(6, 21, 2)); ax.set_xticklabels([f"{h:02d}:00" for h in range(6, 21, 2)])
ax.set_ylabel("Hz"); ax.legend(loc="upper right")
finish(fig, ax, "F5_grid_freq_by_time.png", "F5 · Grid frequency by time of day",
       "Dips/rises often line up with demand ramps and the half-hourly market dispatch")
