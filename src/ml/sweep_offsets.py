"""
Input statistics behind the graded compression sweep (src/ml/extra_experiments.py, sweep part).

For each target and step a of the sweep, rebuild the interpolated scaling statistics of seed 42
and measure, on the missions that reach the first 24 steps, two things about the scaled input:
how much it varies between missions (mean standard deviation over steps and features) and how far
its mean sits from zero (the largest mean absolute value of one feature). The second number is
the shared offset that every mission carries; the sweep showed that the variation alone does not
predict the collapse, and this script records both so the text can be checked.

Nothing is trained. Writes reports/sweep_offsets.json.

    python -m src.ml.sweep_offsets
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.ml.norm_ablation import group_of, grouped_stats
from src.ml.per_planet_train import apply_timestep_norm, fit_norm_stats
from src.ml.splits import train_val_test

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "per_planet"
T0 = 24                      # steps every mission reaches, as in mechanism_analysis.py
SEED = 42


def main() -> int:
    rows = []
    for planet in ["venus", "mars", "mercury", "jupiter"]:
        z = np.load(DATA / f"{planet}.npz")
        X, L = z["X"], z["lengths"]
        tr, _, _ = train_val_test(len(L), SEED)
        mk, qk = fit_norm_stats(X[tr], L[tr], "global")
        mG, qG = grouped_stats(planet, group_of(planet), DATA, SEED, X.shape[1])
        for a in (0.0, 0.25, 0.5, 0.75, 1.0):
            mu = (1 - a) * mk + a * mG                       # same interpolation as the sweep
            sd = qk ** (1 - a) * qG ** a
            Z = apply_timestep_norm(X, mu, sd)[L >= T0, :T0]  # (missions, steps, features)
            spread = Z.std(axis=0).mean()                    # variation between missions
            offset = np.abs(Z.mean(axis=0)).mean(axis=0)     # per feature: mean |shared value|
            rows.append(dict(planet=planet, alpha=a, input_sd=float(spread),
                             largest_offset=float(offset.max()), offset_norm=float(np.linalg.norm(offset)),
                             sd_to_offset=float(spread / np.linalg.norm(offset))))
            r = rows[-1]
            print(f"{planet:8} a={a:.2f}  input sd {r['input_sd']:.4f}  largest offset {r['largest_offset']:.3g}  "
                  f"sd/offset {r['sd_to_offset']:.2e}")
    (ROOT / "reports" / "sweep_offsets.json").write_text(json.dumps(dict(seed=SEED, steps=T0, rows=rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
