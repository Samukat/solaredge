"""Spectrogram heatmaps (frequency x time) of solar production and household usage.
Run:  python make_spectrogram.py

Method: hourly energy -> sliding 28-day Hann window, stepped 3 days -> FFT of each window
-> power in dB. Rows = cycles per day, columns = window centre date.
"""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.colors import LinearSegmentedColormap

OUT = Path("charts"); OUT.mkdir(exist_ok=True)
SURF, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
SEQ_B = LinearSegmentedColormap.from_list("b", ["#f4f8fd", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"])
SEQ_O = LinearSegmentedColormap.from_list("o", ["#fdf6f2", "#fbd9c8", "#f3a47f", "#eb6834", "#b8461b", "#7a2b0d"])
SEQ_A = LinearSegmentedColormap.from_list("a", ["#f2fbf7", "#c5ecdc", "#7fd3b2", "#1baf7a", "#11815a", "#08533a"])
plt.rcParams.update({
    "figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "text.color": INK, "font.size": 10.5, "axes.titlesize": 12.5, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "figure.dpi": 130, "axes.spines.top": False, "axes.spines.right": False,
})

WIN_DAYS, STEP_DAYS = 28, 3
FS = 24  # samples per day (hourly)

d = pd.read_csv("solar_data.csv")
d["t"] = pd.to_datetime(d["timestamp"], utc=True)  # UTC = evenly spaced, no DST jumps
d = d.set_index("t").sort_index()
d = d[~d.index.duplicated()]
H = pd.DataFrame({
    "Solar production": d["production_Wh"].fillna(0),
    "Household usage": d["consumptionEnergy_Wh"],
    "Grid import": d["importEnergy_Wh"],
}).resample("1h").sum(min_count=1).interpolate(limit=12).fillna(0) / 1000  # kWh per hour


def spectrogram(s):
    x = s.values; n = WIN_DAYS * FS; step = STEP_DAYS * FS; w = np.hanning(n)
    starts = range(0, len(x) - n + 1, step)
    P = np.array([np.abs(np.fft.rfft((x[i:i + n] - x[i:i + n].mean()) * w)) ** 2 for i in starts]).T
    f = np.fft.rfftfreq(n, d=1 / FS)  # cycles per day
    t = s.index[[i + n // 2 for i in starts]].tz_convert("Australia/Sydney").tz_localize(None)
    db = 10 * np.log10(P + 1e-9)
    return f, t, db


def draw(ax, name, cmap, fig):
    f, t, db = spectrogram(H[name])
    keep = f >= 1 / 10  # show cycles from 10 days down to 2 hours
    f, db = f[keep], db[keep]
    lo, hi = np.percentile(db, 5), np.percentile(db, 99.7)
    im = ax.pcolormesh(t, f, db, cmap=cmap, vmin=lo, vmax=hi, shading="nearest", rasterized=True)
    ax.set_yscale("log"); ax.set_ylim(1 / 10, 12)
    ticks = [1 / 7, 1 / 2, 1, 2, 3, 4, 6, 12]
    labels = ["7 days", "2 days", "24 h", "12 h", "8 h", "6 h", "4 h", "2 h"]
    ax.set_yticks(ticks); ax.set_yticklabels(labels); ax.minorticks_off()
    ax.set_ylabel("Cycle length")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    cb = fig.colorbar(im, ax=ax, pad=0.01); cb.set_label("Power (dB)")
    ax.set_title(name, pad=6)
    return f, t, db


# ---- S1: production & usage stacked (shared time axis) ----
fig, axes = plt.subplots(2, 1, figsize=(12, 8.2), sharex=True)
draw(axes[0], "Solar production", SEQ_B, fig)
draw(axes[1], "Household usage", SEQ_O, fig)
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.suptitle("S1 · Spectrogram: which cycles are active, and when", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.955, f"Sliding {WIN_DAYS}-day FFT of hourly energy, stepped every {STEP_DAYS} days · darker = stronger cycle · "
         "horizontal bands = repeating patterns (24 h + harmonics)", color=INK2, fontsize=10)
fig.savefig(OUT / "S1_spectrogram_prod_usage.png", bbox_inches="tight"); plt.close(fig); print("saved S1")

# ---- S2: grid import on its own ----
fig, ax = plt.subplots(figsize=(12, 4.4))
draw(ax, "Grid import", SEQ_A, fig)
ax.set_title("S2 · Spectrogram of grid import", fontsize=14, pad=22)
ax.text(0, 1.015, "What you buy: daily cycle strengthens in winter evenings", transform=ax.transAxes, color=INK2, fontsize=10)
fig.tight_layout(); fig.savefig(OUT / "S2_spectrogram_import.png", bbox_inches="tight"); plt.close(fig); print("saved S2")

# ---- S3: average spectrum by calendar month (heatmap: frequency x month) ----
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
for ax, name, cmap in ((axes[0], "Solar production", SEQ_B), (axes[1], "Household usage", SEQ_O)):
    f, t, db = spectrogram(H[name])
    keep = f >= 1 / 10; f, db = f[keep], db[keep]
    lin = 10 ** (db / 10)
    months = pd.DatetimeIndex(t).month
    M = np.array([10 * np.log10(lin[:, months == m].mean(axis=1)) for m in range(1, 13)]).T
    im = ax.pcolormesh(np.arange(1, 13), f, M, cmap=cmap, shading="nearest",
                       vmin=np.percentile(M, 5), vmax=np.percentile(M, 99.7))
    ax.set_yscale("log"); ax.set_ylim(1 / 10, 12)
    ax.set_yticks([1 / 7, 1 / 2, 1, 2, 3, 4, 6, 12]); ax.set_yticklabels(["7 days", "2 days", "24 h", "12 h", "8 h", "6 h", "4 h", "2 h"])
    ax.minorticks_off()
    ax.set_xticks(range(1, 13)); ax.set_xticklabels(list("JFMAMJJASOND"))
    ax.set_title(name, pad=6); fig.colorbar(im, ax=ax, pad=0.01).set_label("Power (dB)")
axes[0].set_ylabel("Cycle length")
fig.tight_layout(rect=(0, 0, 1, 0.9))
fig.suptitle("S3 · Typical frequency content by calendar month", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.925, "All years averaged · solar: clean 24 h harmonics strongest in summer · usage: energy spreads across many cycles in winter",
         color=INK2, fontsize=10)
fig.savefig(OUT / "S3_spectrum_by_month.png", bbox_inches="tight"); plt.close(fig); print("saved S3")


# ================= Smoothed versions =================
# Same sliding FFT, but stepped daily, then a 2-D Gaussian blur on the *linear* power
# (time sigma ~ SMOOTH_T_DAYS days, frequency sigma ~ SMOOTH_F_BINS FFT bins) before converting to dB.
from scipy.ndimage import gaussian_filter

SMOOTH_T_DAYS, SMOOTH_F_BINS = 10, 1.5


def spectrogram_smooth(s):
    global STEP_DAYS
    old = STEP_DAYS; STEP_DAYS = 1
    f, t, db = spectrogram(s)
    STEP_DAYS = old
    lin = gaussian_filter(10 ** (db / 10), sigma=(SMOOTH_F_BINS, SMOOTH_T_DAYS), mode="nearest")
    return f, t, 10 * np.log10(lin + 1e-9)


def draw_smooth(ax, name, cmap, fig):
    f, t, db = spectrogram_smooth(H[name])
    keep = f >= 1 / 10; f, db = f[keep], db[keep]
    im = ax.pcolormesh(t, f, db, cmap=cmap, vmin=np.percentile(db, 5), vmax=np.percentile(db, 99.7),
                       shading="gouraud", rasterized=True)
    ax.set_yscale("log"); ax.set_ylim(1 / 10, 12)
    ax.set_yticks([1 / 7, 1 / 2, 1, 2, 3, 4, 6, 12]); ax.set_yticklabels(["7 days", "2 days", "24 h", "12 h", "8 h", "6 h", "4 h", "2 h"])
    ax.minorticks_off(); ax.set_ylabel("Cycle length")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    fig.colorbar(im, ax=ax, pad=0.01).set_label("Power (dB)")
    ax.set_title(name, pad=6)


fig, axes = plt.subplots(2, 1, figsize=(12, 8.2), sharex=True)
draw_smooth(axes[0], "Solar production", SEQ_B, fig)
draw_smooth(axes[1], "Household usage", SEQ_O, fig)
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.suptitle("S4 · Smoothed spectrogram: production vs usage", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.955, f"{WIN_DAYS}-day FFT stepped daily + Gaussian smoothing (±{SMOOTH_T_DAYS} days in time, ±{SMOOTH_F_BINS} bins in frequency)",
         color=INK2, fontsize=10)
fig.savefig(OUT / "S4_spectrogram_smoothed.png", bbox_inches="tight"); plt.close(fig); print("saved S4")

fig, ax = plt.subplots(figsize=(12, 4.4))
draw_smooth(ax, "Grid import", SEQ_A, fig)
ax.set_title("S5 · Smoothed spectrogram of grid import", fontsize=14, pad=22)
ax.text(0, 1.015, f"Same smoothing as S4", transform=ax.transAxes, color=INK2, fontsize=10)
fig.tight_layout(); fig.savefig(OUT / "S5_spectrogram_import_smoothed.png", bbox_inches="tight"); plt.close(fig); print("saved S5")


# ================= Collapsed over time =================
# Average the spectrogram's linear power across all time windows -> one spectrum per series.
# Top: raw spectrogram (S1/S2) collapsed. Bottom: smoothed spectrogram (S4/S5) collapsed.
LINEC = {"Solar production": "#2a78d6", "Household usage": "#eb6834", "Grid import": "#1baf7a"}
fig, axes = plt.subplots(2, 1, figsize=(12, 8.2), sharex=True, sharey=True)
for ax, fn, lab in ((axes[0], spectrogram, "Raw spectrogram, averaged over time"),
                    (axes[1], spectrogram_smooth, "Smoothed spectrogram, averaged over time")):
    for name in ("Solar production", "Household usage", "Grid import"):
        f, t, db = fn(H[name])
        keep = f >= 1 / 10
        mean_db = 10 * np.log10((10 ** (db[keep] / 10)).mean(axis=1))
        ax.plot(f[keep], mean_db, color=LINEC[name], lw=1.8, label=name)
    for p, txt in ((1 / 7, "7 d"), (1, "24 h"), (2, "12 h"), (3, "8 h"), (4, "6 h")):
        ax.axvline(p, color=INK2, ls=":", lw=1)
        ax.text(p, 1.0, f" {txt}", transform=ax.get_xaxis_transform(), color=INK2, fontsize=9, va="top")
    ax.set_xscale("log"); ax.set_xlim(1 / 10, 12); ax.minorticks_off()
    ax.set_ylabel("Mean power (dB)"); ax.grid(True, color=GRID, lw=0.8)
    ax.spines["left"].set_visible(False)
    ax.set_title(lab, pad=6)
axes[0].legend(loc="lower left", frameon=False)
axes[1].set_xticks([1 / 7, 1 / 2, 1, 2, 3, 4, 6, 12])
axes[1].set_xticklabels(["7 days", "2 days", "24 h", "12 h", "8 h", "6 h", "4 h", "2 h"])
axes[1].set_xlabel("Cycle length")
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.suptitle("S6 · Spectrum collapsed over time: raw vs smoothed", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.955, f"Mean of every {WIN_DAYS}-day window's power (Jan 2024 – Nov 2026) · peaks = cycles present all year round",
         color=INK2, fontsize=10)
fig.savefig(OUT / "S6_spectrum_collapsed.png", bbox_inches="tight"); plt.close(fig); print("saved S6")


# ================= Echo (harmonic) filtering =================
# A 24 h cycle that isn't a pure sine wave shows up again at 12 h, 8 h, 6 h ... (2, 3, 4 ... cycles/day).
# These "echoes" are notched out: bins within ±NOTCH_BINS of k cycles/day (k = 2..12) are replaced by a
# straight line (in dB) between the bins either side. The 24 h fundamental (k = 1) is kept.
NOTCH_BINS = 3  # Hann main lobe is ±2 bins; ±3 covers it with a little margin


def notch_echoes(f, lin):
    out = lin.copy(); df = f[1] - f[0]; logp = np.log10(out + 1e-12)
    for k in range(2, 13):
        c = int(round(k / df))
        lo, hi = c - NOTCH_BINS, min(c + NOTCH_BINS, len(f) - 1)
        a, b = lo - 1, min(hi + 1, len(f) - 1)
        if a < 0 or a >= b:
            continue
        w = (np.arange(lo, hi + 1) - a) / (b - a)
        logp[lo:hi + 1] = (1 - w)[:, None] * logp[a] + w[:, None] * logp[b]
    return 10 ** logp


def spec_filtered(s, smooth):
    global STEP_DAYS
    old = STEP_DAYS; STEP_DAYS = 1 if smooth else old
    f, t, db = spectrogram(s); STEP_DAYS = old
    lin = notch_echoes(f, 10 ** (db / 10))
    if smooth:
        lin = gaussian_filter(lin, sigma=(SMOOTH_F_BINS, SMOOTH_T_DAYS), mode="nearest")
    return f, t, 10 * np.log10(lin + 1e-9)


YT = ([1 / 7, 1 / 2, 1, 2, 3, 4, 6, 12], ["7 days", "2 days", "24 h", "12 h", "8 h", "6 h", "4 h", "2 h"])

# S7: collapsed spectrum, echoes removed (raw + smoothed), with the unfiltered line faint for reference
fig, axes = plt.subplots(2, 1, figsize=(12, 8.2), sharex=True, sharey=True)
echo_share = {}
for ax, smooth, lab in ((axes[0], False, "Raw, echoes removed"), (axes[1], True, "Smoothed, echoes removed")):
    for name in ("Solar production", "Household usage", "Grid import"):
        base = spectrogram_smooth(H[name]) if smooth else spectrogram(H[name])
        f, t, dbf = spec_filtered(H[name], smooth)
        keep = f >= 1 / 10
        m_orig = (10 ** (base[2][keep] / 10)).mean(axis=1); m_filt = (10 ** (dbf[keep] / 10)).mean(axis=1)
        ax.plot(f[keep], 10 * np.log10(m_orig), color=LINEC[name], lw=1, alpha=0.25)
        ax.plot(f[keep], 10 * np.log10(m_filt), color=LINEC[name], lw=1.9, label=name)
        if not smooth:
            echo_share[name] = 100 * (1 - m_filt.sum() / m_orig.sum())
    for k in range(2, 7):
        ax.axvline(k, color=INK2, ls=":", lw=0.8, alpha=0.6)
    ax.axvline(1, color=INK2, ls=":", lw=1)
    ax.set_xscale("log"); ax.set_xlim(1 / 10, 12); ax.minorticks_off()
    ax.set_ylabel("Mean power (dB)"); ax.grid(True, color=GRID, lw=0.8); ax.spines["left"].set_visible(False)
    ax.set_title(lab, pad=6)
axes[0].legend(loc="lower left", frameon=False)
axes[1].set_xticks(YT[0]); axes[1].set_xticklabels(YT[1]); axes[1].set_xlabel("Cycle length")
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.suptitle("S7 · Spectrum with daily echoes filtered out", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.955, "Notched at 12 h, 8 h, 6 h, … 2 h (±%d bins) and bridged · faint lines = before filtering · echoes held "
         % NOTCH_BINS + ", ".join(f"{v:.0f}% ({k.split()[0].lower()})" for k, v in echo_share.items()) + " of power",
         color=INK2, fontsize=10)
fig.savefig(OUT / "S7_spectrum_echoes_removed.png", bbox_inches="tight"); plt.close(fig); print("saved S7", echo_share)

# S8: smoothed spectrogram heatmaps with echoes removed
fig, axes = plt.subplots(2, 1, figsize=(12, 8.2), sharex=True)
for ax, name, cmap in ((axes[0], "Solar production", SEQ_B), (axes[1], "Household usage", SEQ_O)):
    f, t, db = spec_filtered(H[name], smooth=True)
    keep = f >= 1 / 10; f, db = f[keep], db[keep]
    im = ax.pcolormesh(t, f, db, cmap=cmap, vmin=np.percentile(db, 5), vmax=np.percentile(db, 99.7),
                       shading="gouraud", rasterized=True)
    ax.set_yscale("log"); ax.set_ylim(1 / 10, 12); ax.set_yticks(YT[0]); ax.set_yticklabels(YT[1]); ax.minorticks_off()
    ax.set_ylabel("Cycle length"); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    fig.colorbar(im, ax=ax, pad=0.01).set_label("Power (dB)"); ax.set_title(name, pad=6)
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.suptitle("S8 · Smoothed spectrogram, daily echoes removed", x=0.01, ha="left", fontweight="bold", fontsize=14, y=0.995)
fig.text(0.01, 0.955, "Same as S4 but with 12 h, 8 h, 6 h … bands notched out · what's left = the 24 h cycle + genuinely irregular variation",
         color=INK2, fontsize=10)
fig.savefig(OUT / "S8_spectrogram_echoes_removed.png", bbox_inches="tight"); plt.close(fig); print("saved S8")
