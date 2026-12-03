"""
Figure of the graded compression sweep (reports/graded_sweep.json, src/ml/extra_experiments.py).

One panel per target: validation AUC against the step a from global (a = 0) to grouped (a = 1)
statistics, one line per seed. Runs flagged by the spread check (S < 2.7e-3 on the test
missions) are marked in red. The mean signal ratio at each step is printed under the axis.

    python srep/sweep_figure.py      # writes srep/fig_sweep.png
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral", "DejaVu Serif"], "mathtext.fontset": "stix",
                     "font.size": 9, "axes.edgecolor": "#5a5a5a", "axes.linewidth": 0.6,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "xtick.color": "#5a5a5a", "ytick.color": "#5a5a5a"})
INK, SOFT, GRID, CRITICAL = "#111111", "#5a5a5a", "#d8d8d5", "#c02a2a"   # red is reserved for collapsed runs
TAU = 2.7e-3
SEED_STYLE = {42: "-", 0: "--", 1: ":"}

runs = json.loads((HERE.parent / "reports" / "graded_sweep.json").read_text())["runs"]
alphas = sorted({r["alpha"] for r in runs})          # the five labelled steps
fine_file = HERE.parent / "reports" / "fine_sweep.json"   # finer steps for Venus and Mercury, if run
fine = json.loads(fine_file.read_text())["runs"] if fine_file.exists() else []
fig, axes = plt.subplots(1, 4, figsize=(10.0, 3.3), dpi=300, sharey=True)
for ax, t in zip(axes, ["venus", "mars", "mercury", "jupiter"]):
    for s, ls in SEED_STYLE.items():
        r = sorted([x for x in runs + fine if x["planet"] == t and x["seed"] == s], key=lambda x: x["alpha"])
        if not r:
            continue
        ax.plot([x["alpha"] for x in r], [x["val_auc"] for x in r], ls, color=SOFT, lw=1.2, label=f"seed {s}")
        for x in r:
            bad = x["S_test"] < TAU
            ax.plot(x["alpha"], x["val_auc"], "o", ms=(6 if bad else 4) if x["alpha"] in alphas else (5 if bad else 3), color=CRITICAL if bad else INK,
                    mec="white", mew=0.8, zorder=3)
    sig = [np.mean([x["signal"] for x in runs if x["planet"] == t and x["alpha"] == a]) for a in alphas]
    ax.set_xticks(alphas, [f"{a:g}\n{v:.3f}" for a, v in zip(alphas, sig)], fontsize=7.5)
    ax.set_title(t.capitalize(), fontsize=10, color=INK)
    ax.axhline(0.5, color=SOFT, lw=0.6, ls=":")
    ax.set_ylim(0.45, 1.03)
    ax.grid(axis="y", color=GRID, lw=0.5)
axes[0].set_ylabel("validation AUC", color=INK)
axes[0].legend(frameon=False, fontsize=7.5, loc="lower left")
fig.text(0.5, 0.01, "compression step a (top) and mean signal ratio (bottom); red: run flagged by the spread check; unlabelled points: finer steps",
         ha="center", va="bottom", fontsize=8.5, color=SOFT)
fig.tight_layout(pad=0.4, rect=(0, 0.06, 1, 1))
fig.savefig(HERE / "fig_sweep.png", facecolor="white")
print("wrote", HERE / "fig_sweep.png")
