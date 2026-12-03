"""
Result figures 2, 4 and 5 of the paper, drawn from the result files.

    fig2.png  P(fail) of the 1,500 Venus test missions under each scaling setting (seed 42),
              from reports/diagnostic_runs.npz (src/ml/diagnostic_runs.py)
    fig4.png  Transformer against XGBoost AUC under grouped scaling (seed 42),
              from reports/normalisation_ablation.json and reports/baseline_invariance.json
    fig5.png  validation AUC of all 60 runs, one point per seed,
              from reports/normalisation_ablation.json and reports/multiseed_paper/

    python srep/result_figures.py
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parent / "reports"
plt.rcParams.update({"font.family": "serif", "font.serif": ["STIXGeneral", "DejaVu Serif"], "mathtext.fontset": "stix",
                     "font.size": 11, "axes.edgecolor": "#5a5a5a", "axes.linewidth": 0.8,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "xtick.color": "#5a5a5a", "ytick.color": "#5a5a5a", "hatch.linewidth": 1.2})
INK, SOFT, GRID, CRITICAL = "#111111", "#5a5a5a", "#e4e4e2", "#c02a2a"
COLOR = {"per-timestep": "#2a78d6", "global": "#eb6834", "grouped": "#1baf7a"}   # same colours as the other figures
MARK = {"per-timestep": "o", "global": "s", "grouped": "D"}
TARGETS = ["venus", "mars", "mercury", "jupiter"]
MODES = ["per-timestep", "global", "grouped"]


def ablation_runs():
    """All 60 ablation runs: seed 42 from the main file, seeds 0 to 3 from multiseed_paper."""
    files = {42: REPORTS / "normalisation_ablation.json",
             **{s: REPORTS / "multiseed_paper" / f"normalisation_ablation_seed{s}.json" for s in (0, 1, 2, 3)}}
    return [dict(r, seed=s) for s, f in files.items() for r in json.loads(f.read_text())["runs"]]


def fig2():
    z = np.load(REPORTS / "diagnostic_runs.npz")
    y = z["venus__s42__y_test"]                      # 1 = success
    fig, axes = plt.subplots(1, 4, figsize=(12.5, 3.6), dpi=300)
    panels = [("(a)  per timestep", "per-timestep", None), ("(b)  global", "global", None),
              ("(c)  grouped", "grouped", None), ("(d)  grouped, magnified", "grouped", "zoom")]
    for ax, (title, mode, zoom) in zip(axes, panels):
        p = z[f"venus__{mode}__s42__test"]
        lo, hi = (p.min(), p.max()) if zoom else (0.0, 1.0)
        bins = np.linspace(lo, hi, 41)
        ax.hist(p[y == 1], bins=bins, color=COLOR[mode], label="success")
        ax.hist(p[y == 0], bins=bins, color=COLOR[mode], alpha=0.4, hatch="//", edgecolor=COLOR[mode], lw=0,
                bottom=None, label="failure")
        bad = mode == "grouped"
        ax.set_title(title, color=CRITICAL if bad else INK, fontsize=13)
        ax.set_xlabel("P(fail), test missions", color=INK)
        ax.grid(axis="y", color=GRID, lw=0.6)
        if zoom:
            ax.set_xticks([lo, hi], [f"{lo:.6f}", f"{hi:.6f}"], fontsize=9)
            ax.text(0.5, 0.88, f"all {len(p):,} missions inside\na window of {hi - lo:.1e}", transform=ax.transAxes,
                    ha="center", va="top", color=CRITICAL, fontsize=11)
        else:
            ax.set_xticks([0, 0.5, 1])
            ax.text(0.5, 0.95, f"range {p.max() - p.min():.1e}", transform=ax.transAxes, ha="center", va="top",
                    color=CRITICAL if bad else SOFT, fontsize=11)
    axes[0].set_ylabel("missions", color=INK)
    axes[0].legend(frameon=False, loc="center", fontsize=11)
    fig.tight_layout(pad=0.4, w_pad=1.2)
    fig.savefig(HERE / "fig2.png", facecolor="white")


def fig4():
    abl = {r["planet"]: r["val_auc"] for r in json.loads((REPORTS / "normalisation_ablation.json").read_text())["runs"]
           if r["norm_mode"] == "grouped"}
    tree = {r["planet"]: r["tree_auc"] for r in json.loads((REPORTS / "baseline_invariance.json").read_text())["runs"]
            if r["norm_mode"] == "grouped"}
    fig, ax = plt.subplots(figsize=(6.2, 4.5), dpi=300)
    x = np.arange(len(TARGETS)); w = 0.36
    ax.bar(x - w / 2, [abl[t] for t in TARGETS], w, color=COLOR["grouped"], label="Transformer")
    ax.bar(x + w / 2, [tree[t] for t in TARGETS], w, color="white", edgecolor=INK, hatch="//", lw=1.2,
           label="XGBoost, same array")
    for xi, t in zip(x, TARGETS):
        ax.text(xi - w / 2, abl[t] + 0.008, f"{abl[t]:.3f}", ha="center", va="bottom", fontsize=10, color=INK)
        ax.text(xi + w / 2, tree[t] + 0.008, f"{tree[t]:.3f}", ha="center", va="bottom", fontsize=10, color=INK)
    gap = tree["venus"] - abl["venus"]
    ax.annotate("", xy=(0, abl["venus"]), xytext=(0, tree["venus"]),
                arrowprops=dict(arrowstyle="<->", color=CRITICAL, lw=1.6))
    ax.text(-0.04, (abl["venus"] + tree["venus"]) / 2, f"{gap:.2f} AUC\napart", ha="right", va="center",
            color=CRITICAL, fontsize=11)
    ax.axhline(0.5, color=SOFT, lw=0.8, ls=":")
    ax.text(-0.72, 0.505, "chance", ha="left", va="bottom", fontsize=10, color=SOFT)
    ax.set_xticks(x, [t.capitalize() for t in TARGETS])
    ax.set_ylim(0.4, 1.1)
    ax.set_xlim(-0.75, 3.6)
    ax.set_ylabel("AUC under grouped scaling", color=INK)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.12), ncol=2)
    fig.tight_layout(pad=0.4)
    fig.savefig(HERE / "fig4.png", facecolor="white")


def fig5():
    runs = ablation_runs()
    fig, ax = plt.subplots(figsize=(6.2, 4.6), dpi=300)
    rng = np.random.default_rng(0)                   # small horizontal jitter so equal points stay visible
    for i, t in enumerate(TARGETS):
        for j, m in enumerate(MODES):
            v = [r["val_auc"] for r in runs if r["planet"] == t and r["norm_mode"] == m]
            ax.scatter(i + (j - 1) * 0.27 + rng.uniform(-0.04, 0.04, len(v)), v, marker=MARK[m], s=40,
                       color=COLOR[m], edgecolor="white", lw=0.8, zorder=3, label=m.replace("-", " ") if i == 0 else None)
    ax.axhline(0.5, color=SOFT, lw=0.8, ls=":")
    ax.text(3.5, 0.505, "chance", ha="right", va="bottom", fontsize=10, color=SOFT)
    ax.set_xticks(range(len(TARGETS)), [t.capitalize() for t in TARGETS])
    ax.set_xlabel("one point per seed (n = 5)", color=INK)
    ax.set_ylabel("validation AUC", color=INK)
    ax.set_ylim(0.48, 1.02)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3)
    fig.tight_layout(pad=0.4)
    fig.savefig(HERE / "fig5.png", facecolor="white")


if __name__ == "__main__":
    for f in (fig2, fig4, fig5):
        f()
        print("wrote", f.__name__)
