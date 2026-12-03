"""
Where a collapsed screen settles: the loss-optimal constant.

If the network output cannot depend on the input, training can only choose one logit z for
every mission. The sampler draws a mission of failure mode m with probability proportional
to n_m^(1 - alpha) (alpha = 0.5, src/ml/per_planet_train.py:mode_sample_weights), and the
outcome loss weights the success term by w = n_fail / n_success (pos_weight). The expected
loss  -w pi_s log s(z) - pi_f log(1 - s(z))  is minimised at

    s(z*) = w pi_s / (w pi_s + pi_f),      P(fail)* = 1 - s(z*)

where pi_s, pi_f are the sampled shares of successes and failures. This script computes
P(fail)* for Venus on every seed and compares it with the mean prediction of the grouped
runs (reports/diagnostic_runs.npz). Writes reports/constant_optimum.json.

    python -m src.ml.constant_optimum
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.ml.splits import train_val_test

ROOT = Path(__file__).resolve().parents[2]
ALPHA = 0.5


def main() -> int:
    z = np.load(ROOT / "data" / "per_planet" / "venus.npz")
    y, ft = z["y"], z["failure_type"]
    preds = np.load(ROOT / "reports" / "diagnostic_runs.npz")
    rows = []
    for seed in (42, 0, 1, 2, 3):
        tr, _, _ = train_val_test(len(y), seed)
        modes, counts = np.unique(ft[tr], return_counts=True)
        mass = {int(m): float(c) ** (1 - ALPHA) for m, c in zip(modes, counts)}
        succ_modes = set(np.unique(ft[tr][y[tr] == 1]).tolist())
        pi_s = sum(v for m, v in mass.items() if m in succ_modes) / sum(mass.values())
        w = float((y[tr] == 0).sum() / (y[tr] == 1).sum())
        p_succ = w * pi_s / (w * pi_s + 1 - pi_s)
        g = preds[f"venus__grouped__s{seed}__test"]
        rows.append(dict(seed=seed, pos_weight=w, sampled_success_share=pi_s,
                         raw_failure_share=float((y[tr] == 0).mean()),
                         predicted_constant_p_fail=1 - p_succ,
                         observed_mean_p_fail=float(g.mean()), observed_sd_p_fail=float(g.std()),
                         collapsed=bool(2 * g.std() < 2.7e-3)))
        print(f"seed {seed:2}: predicted P(fail)* {1 - p_succ:.4f}  observed {g.mean():.4f} (sd {g.std():.1e})  "
              f"raw failure share {(y[tr] == 0).mean():.3f}")
    (ROOT / "reports" / "constant_optimum.json").write_text(json.dumps(dict(alpha=ALPHA, runs=rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
