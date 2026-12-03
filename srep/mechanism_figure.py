"""
Figure of the mechanism (reports/mechanism_analysis.json, src/ml/mechanism_analysis.py).

(a) Validation AUC per epoch of the healthy (per timestep) and collapsed (grouped) Venus model.
(b) At each stage of the screen, the part of the representation that differs between missions,
    relative to the part they share, on a log scale.

    python srep/mechanism_figure.py      # writes srep/fig_mechanism.png
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral", "DejaVu Serif"], "mathtext.fontset": "stix",
                     "font.size": 10, "axes.edgecolor": "#5a5a5a", "axes.linewidth": 0.6,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "xtick.color": "#5a5a5a", "ytick.color": "#5a5a5a"})
INK, SOFT, GRID = "#111111", "#5a5a5a", "#d8d8d5"
COLOR = {"per-timestep": "#2a78d6", "grouped": "#1baf7a"}     # same colours as the other figures
LABEL = {"per-timestep": "per timestep (healthy)", "grouped": "grouped (collapsed)"}

m = json.loads((HERE.parent / "reports" / "mechanism_analysis.json").read_text())
fig, (a, b) = plt.subplots(1, 2, figsize=(10.0, 3.8), dpi=300, gridspec_kw={"width_ratios": [1, 1.15]})

for mode in ("per-timestep", "grouped"):
    auc = m[mode]["val_auc_by_epoch"]
    a.plot(range(1, len(auc) + 1), auc, color=COLOR[mode], lw=2, label=LABEL[mode])
a.axhline(0.5, color=SOFT, lw=0.8, ls=":")
a.text(59, 0.47, "chance", ha="right", va="top", fontsize=9, color=SOFT)
a.set_xlabel("epoch", color=INK)
a.set_ylabel("validation AUC", color=INK)
a.set_ylim(0.45, 1.03)
a.set_title("(a) training of the two Venus models", fontsize=11, color=INK, loc="left")
a.grid(axis="y", color=GRID, lw=0.5)
a.legend(frameon=False, loc="center right", fontsize=9)

stages = [("scaled input\n(sd)", "scaled_input_sd"), ("embedded token\n(dev / shared)", "token_deviation_to_shared"),
          ("after first LN\n(dev / shared)", "after_layernorm_deviation_to_shared"),
          ("CLS output\n(dev / shared)", "cls_deviation_to_shared"), ("logit\n(sd)", "logit_sd")]
x = np.arange(len(stages))
for j, mode in enumerate(("per-timestep", "grouped")):
    vals = [m[mode][k] for _, k in stages]
    b.bar(x + (j - 0.5) * 0.36, vals, width=0.34, color=COLOR[mode], label=LABEL[mode])
    for xi, v in zip(x + (j - 0.5) * 0.36, vals):
        b.text(xi, v * 1.25, f"{v:.0e}" if v < 0.01 else f"{v:.2g}", ha="center", va="bottom", fontsize=7.5, color=INK)
b.set_yscale("log")
b.set_ylim(3e-5, 2e3)
b.set_xticks(x, [s for s, _ in stages], fontsize=8.5)
b.set_ylabel("variation between missions", color=INK)
b.set_title("(b) where the variation between missions is lost", fontsize=11, color=INK, loc="left")
b.grid(axis="y", color=GRID, lw=0.5)
b.legend(frameon=False, loc="upper left", fontsize=9, ncol=2)

fig.tight_layout(pad=0.4, w_pad=2.0)
fig.savefig(HERE / "fig_mechanism.png", facecolor="white")
print("wrote", HERE / "fig_mechanism.png")
