"""
Build the folder that is uploaded to Zenodo (dataset licence: CC BY 4.0).

    release/
      README.md                     datasheet: what the data are, how they were made, caveats
      LICENSE.txt                   CC BY 4.0 notice
      SHA256SUMS                    checksums of every file
      mission_params.parquet        the six injection offsets and nominal values of all 80,000 missions
      summary.parquet               label, failure type and closest approach of every mission
      per_planet/<target>.npz       the downsampled arrays the experiments use (X, y, failure_type,
                                    lengths, mission_ids)
      missions/<target>.parquet     the full time series, one file per target (split from the 71 GB table)

The full table is read once, row group by row group (it is stored in mission order), and every
row is routed to its target's file, so memory stays small.

    python -m src.data_collection.release_dataset --out /media/Data/Coding/gmat-pred/zenodo_release
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
MERGED = Path("/media/Data/Coding/gmat-pred/data/merged_all_v2")
# mission_id ranges of the merged table (10,000 missions per target)
RANGES = {"mercury": 0, "venus": 10000, "mars": 20000, "jupiter": 30000,
          "saturn": 40000, "moon": 50000, "uranus": 60000, "neptune": 70000}


def split_table(out: Path) -> dict:
    f = pq.ParquetFile(MERGED / "missions.parquet")
    (out / "missions").mkdir(parents=True, exist_ok=True)
    writers, counts = {}, {t: 0 for t in RANGES}
    for i in range(f.metadata.num_row_groups):
        tab = f.read_row_group(i)
        block = tab["mission_id"].to_numpy() // 10000
        for t, lo in RANGES.items():
            part = tab.filter(pa.array(block == lo // 10000))
            if part.num_rows == 0:
                continue
            if t not in writers:
                writers[t] = pq.ParquetWriter(out / "missions" / f"{t}.parquet", tab.schema, compression="zstd")
            writers[t].write_table(part)
            counts[t] += part.num_rows
        if i % 50 == 0:
            print(f"  row group {i}/{f.metadata.num_row_groups}", flush=True)
    for w in writers.values():
        w.close()
    return counts


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()


def readme(out: Path, counts: dict) -> str:
    gp = json.loads((ROOT / "reports" / "generation_parameters.json").read_text())
    rows = []
    for t, d in gp["targets"].items():
        hw = d["dispersion_uniform_half_width"]
        rows.append(f"| {t} | {d['nominal']['TOI_V']:.5f} | {d['nominal']['AOP']:.4f} | "
                    f"{hw['dv_V']*1000:.1f} | {hw['dv_N']*1000:.2f} | {hw['AOP']:.3f} | {hw['INC']:.3f} | "
                    f"{d['success_biased_share']:.2f} | {d['propagation_days']:.1f} | {d['downsample_factor']} | "
                    f"{counts.get(t, 0):,} |")
    table = "\n".join(rows)
    return f"""# OrbitGuard simulated trajectory corpus

80,000 simulated Earth departure missions (10,000 to each of the Moon, Mercury, Venus, Mars,
Jupiter, Saturn, Uranus and Neptune), each labelled success or failure, with the full
telemetry time series. Made for the paper "Detecting Prediction Collapse Caused by Pooled
Feature Normalization in Space-Trajectory Screening" (OrbitGuard). The Moon is part of the
corpus but not of the paper's experiments.

Licence: CC BY 4.0 (see LICENSE.txt). Code: https://github.com/Haise-727/gmat-pred (MIT).

## How the data were made

The missions were generated with the project's own deterministic propagator
(`src/data_collection/gmat_runner.py`, function `run_synthetic`), not by running GMAT.
GMAT (NASA General Mission Analysis Tool, https://sourceforge.net/projects/gmat/) was
the design reference for the Earth to Moon transfer, and the propagator was cross-checked
against GMAT R2026a (see the paper and `reports/gmat_crosscheck.json` in the code repository).

- Dynamics: restricted three-body problem with two point masses, the Earth (fixed at the
  origin, mu = {gp['earth']['mu']} km^3/s^2) and the target. The target moves on a circular
  orbit about the Earth of radius |a_target - a_Earth| with the target's own orbital period
  (the Moon at 384,400 km, inclined 18 degrees). There is no solar gravity. The corpus is a
  controlled, simplified benchmark, not mission-grade dynamics.
- Departure: circular parking orbit (SMA 6571 km, ECC 0.001; Moon: 6563 km), then an
  impulsive trans-target burn in the velocity-normal-binormal (VNB) frame.
- Integrator: classical fourth-order Runge-Kutta with step 30 s within 1e5 km of the Earth
  or 2.5e5 km of the target, 300 s within 5 sphere-of-influence radii of the target, 900 s
  otherwise (Moon: 10 s). Duration 1.2 times the Hohmann transfer time (Moon: 6 days).
  States are recorded every 54,000 s (Moon: 60 s).
- Labels: from the closest approach to the target. Success if the target-relative
  periapsis altitude is between 100 and 500 km (a close flyby). Failures: missed_target
  (closest approach beyond 0.227 sphere-of-influence radii), surface_impact (periapsis
  altitude below 100 km), orbit_too_high (above 500 km), source_impact (hits the Earth).
- Dispersions: uniform (not Gaussian) offsets added to the nominal values. 35% of the
  missions of every planet target (the first 3,500 of each) were drawn from a much tighter,
  success-biased range to balance the classes; the Moon has no biased subset. Every target
  was generated with the same generator seed (42). After the biased share, the uniform draws
  are the same numbers (scaled by each target's bounds) within the groups Mercury and Mars,
  Venus and Jupiter, and Saturn, Uranus and Neptune, and unrelated between groups.

| target | TOI_V nominal (km/s) | AOP nominal (deg) | dv_V half-width (m/s) | dv_N, dv_B half-width (m/s) | AOP half-width (deg) | INC half-width (deg) | success-biased share | propagation (days) | downsample factor | rows in full table |
|---|---|---|---|---|---|---|---|---|---|---|
{table}

## Files

- `mission_params.parquet`: one row per mission: sim_id (= mission_id), target, the burn
  components TOI_V, TOI_N, TOI_B (km/s), parking orbit RAAN, AOP, INC (deg), SMA (km), ECC,
  the six offsets from nominal, and three context features (mu_ratio, soi_ratio, dist_ratio).
- `summary.parquet`: mission_id, label (1 success, 0 failure), failure_type, min_target_rmag (km).
- `missions/<target>.parquet`: the full time series, one row per recorded step: positions
  and velocities (km, km/s, Earth-centred inertial), the 13 model features (rel_x, rel_y,
  rel_z, spec_energy, fpa_deg, norm_target_dist, radial_vel, vel_mag, earth_rmag, ecc,
  mu_ratio, soi_ratio, dist_ratio), and the label columns repeated on every row.
  (`luna_rmag` is the distance to the target for every target, a historical column name.)
- `per_planet/<target>.npz`: the arrays used in the paper: X (missions x steps x 13,
  downsampled to about 100 steps, zero padded), y (1 success, 0 failure), failure_type
  (integer code), lengths (true number of steps), mission_ids.

## Regenerating

The propagator is deterministic. `python -m src.data_collection.build_database --target <t>
--num-missions 10000 --seed 42 --success-ratio 0.35 --time-step 54000` in the code
repository regenerates a target's missions; the paper's checks re-ran 48 sampled missions
and all 48 reproduced the stored labels.
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/media/Data/Coding/gmat-pred/zenodo_release")
    ap.add_argument("--skip-split", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("mission_params.parquet", "summary.parquet"):
        shutil.copyfile(MERGED / name, out / name)
    (out / "per_planet").mkdir(exist_ok=True)
    for npz in sorted((ROOT / "data" / "per_planet").glob("*.npz")):
        shutil.copyfile(npz, out / "per_planet" / npz.name)
    counts_file = out / "row_counts.json"
    if args.skip_split and counts_file.exists():
        counts = json.loads(counts_file.read_text())
    else:
        counts = split_table(out)
        counts_file.write_text(json.dumps(counts, indent=1))
    (out / "README.md").write_text(readme(out, counts))
    (out / "LICENSE.txt").write_text(
        "This dataset is licensed under the Creative Commons Attribution 4.0 International licence "
        "(CC BY 4.0).\nhttps://creativecommons.org/licenses/by/4.0/\n\n"
        "Copyright (c) 2026 Harsha Vardan M Sakamuri, Rohit Michael Raj and Valarmathi P.\n")
    files = sorted(p for p in out.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    with open(out / "SHA256SUMS", "w") as fh:
        for p in files:
            fh.write(f"{sha256(p)}  {p.relative_to(out)}\n")
            print("  sha256", p.relative_to(out), flush=True)
    print("done:", out, "| total rows", sum(counts.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
