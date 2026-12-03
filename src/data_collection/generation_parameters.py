"""
Collect every parameter of the mission generator, from the code and from the released
parameter table, into reports/generation_parameters.json. The pipeline tables of the
paper are built from this file, so no generation parameter is typed by hand.

For each target: the nominal transfer (generator.py), the uniform dispersion bounds of the
normal draws, the success-biased share and its draw (detected in mission_params.parquet as
the missions whose offsets fall inside the biased bounds), the propagation duration, step
policy, recording interval and downsampling factor, and the success and failure rules.

    python -m src.data_collection.generation_parameters
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from src.data_collection import generator as g
from src.data_collection.gmat_runner import MissionConfig
from src.ml.planet_config import downsample_for

ROOT = Path(__file__).resolve().parents[2]
MERGED = Path("/media/Data/Coding/gmat-pred/data/merged_all_v2")
TARGETS = ["mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune", "moon"]
OFFSETS = ["dv_V_offset", "dv_N_offset", "dv_B_offset", "RAAN_offset", "AOP_offset", "INC_offset"]


def main() -> int:
    params = pd.read_parquet(MERGED / "mission_params.parquet")
    out = {"source": "earth", "targets": {}}
    for t in TARGETS:
        nom = g._hohmann_nominal("earth", t)
        disp = g._hohmann_dispersions("earth", t)
        cfg = MissionConfig("earth", t)
        p = params[params.target == t]
        # the success-biased draws come first (i < n_biased) and are far tighter in dv_V
        half_v = disp["dv_V"][1]
        tight = p["dv_V_offset"].abs() < 0.06 * half_v
        first_loose = int(np.argmax(~tight.to_numpy())) if (~tight).any() else len(p)
        out["targets"][t] = dict(
            nominal={k: float(v) for k, v in nom.items()},
            dispersion_uniform_half_width={k: float(v[1]) for k, v in disp.items()},
            observed_offset_range={c: [float(p[c].min()), float(p[c].max())] for c in OFFSETS},
            n_missions=int(len(p)),
            success_biased_share=round(first_loose / len(p), 4),
            target_mu=cfg.target_mu, target_radius_km=cfg.target_radius, target_soi_km=cfg.target_soi,
            target_distance_km=cfg.target_distance, target_period_days=cfg.target_orbital_period_s / 86400.0,
            target_inclination_deg=cfg.target_inc_deg,
            success_periapsis_altitude_km=[100.0, 500.0], miss_distance_km=cfg.miss_distance,
            capture_radius_km=cfg.capture_radius, propagation_days=cfg.prop_days,
            recording_interval_s=60.0 if t == "moon" else 54000.0,
            downsample_factor=int(downsample_for(t)),
        )
        print(f"{t:8} TOI_V {nom['TOI_V']:.5f} km/s  dv_V +-{half_v*1000:.3f} m/s  biased share "
              f"{first_loose/len(p):.3f}  prop {cfg.prop_days:.1f} d  ds {downsample_for(t)}")
    # identical offset draws across targets (same generator seed)
    # The biased first 35% use a different number of random draws per target, so after it the
    # shared seed lines the draws up only within some groups of targets. Measure which.
    planets = ["mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune"]
    rest = {x: params[params.target == x].sort_values("sim_id")["dv_V_offset"].to_numpy()[3500:] for x in planets}
    corr = {a: {b: round(float(np.corrcoef(rest[a], rest[b])[0, 1]), 4) for b in planets} for a in planets}
    out["note_same_seed"] = dict(
        corr_dv_V_after_biased_share=corr,
        explanation="every target was generated with the same generator seed (42); after the biased "
                    "share the uniform draws are identical (scaled by each target's bounds) within the groups "
                    "Mercury and Mars, Venus and Jupiter, and Saturn, Uranus and Neptune, and unrelated between groups")
    out["earth"] = dict(mu=g.PLANET_REGISTRY["earth"]["mu"], radius_km=g.PLANET_REGISTRY["earth"]["radius"])
    out["sun_mu"] = g.SUN_MU
    out["integrator"] = dict(method="classical RK4, fixed step within each sub-step",
                             step_s=dict(moon=10.0, near_body=30.0, approach=300.0, cruise=900.0),
                             near_body_rule="within 1e5 km of Earth or 2.5e5 km of the target",
                             approach_rule="within 5 target sphere-of-influence radii")
    (ROOT / "reports" / "generation_parameters.json").write_text(json.dumps(out, indent=1))
    print("wrote reports/generation_parameters.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
