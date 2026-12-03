"""
Three experiments added after the Nov 2026 review, run one after another on the GPU.

  mechanism  Venus, seed 42, per timestep and grouped scaling, checkpoints kept. Measures
             inside the trained models where the mission to mission variation is lost:
             scaled input, embedded input next to the position code, the CLS output, the
             logit, and the training history (loss and validation AUC per epoch).
  sweep      Graded compression. The robust centre and scale move step by step from the
             target's own statistics (global setting) to the group's statistics (grouped
             setting): m = (1-a) m_k + a m_G and q = q_k^(1-a) q_G^a for a in 0..1.
             4 targets x 5 values of a x 3 seeds.
  lstm       The same ablation with an LSTM instead of the Transformer, per timestep and
             grouped scaling, 4 targets x 5 seeds.

Every run records validation and test AUC, the spread score S = 2 std(P(fail)) on the
validation and test missions, and the signal ratio over observed steps.

    python -m src.ml.extra_experiments --parts mechanism,sweep,lstm
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import time
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import roc_auc_score

from src.ml.model import TrajectoryLSTMMultitask, TrajectoryTransformer
from src.ml.norm_ablation import group_of, grouped_stats
from src.ml.per_planet_train import (apply_timestep_norm, fit_norm_stats, make_prefix_batch, predict,
                                     train_planet)
from src.ml.planet_config import N_FAILURE_CLASSES, OPERATING_FRAC
from src.ml.signal_ratio_valid import signal_ratio_observed
from src.ml.splits import train_val_test

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "per_planet"
REPORTS = ROOT / "reports"
WORK = ROOT / "models" / "_extra"
TARGETS = ["venus", "mars", "mercury", "jupiter"]


def load(planet):
    z = np.load(DATA / f"{planet}.npz")
    return z["X"], z["y"], z["lengths"]


def evaluate(work: Path, arch: str, X, y, lengths, mu, sd, seed, device) -> dict:
    _, va, te = train_val_test(len(y), seed)
    Xn = torch.from_numpy(apply_timestep_norm(X, mu, sd))
    lt = torch.from_numpy(lengths)
    if arch == "lstm":
        model = TrajectoryLSTMMultitask(input_dim=X.shape[2], aux_dim=N_FAILURE_CLASSES).to(device)
    else:
        model = TrajectoryTransformer(input_dim=X.shape[2], output_dim=1, task="binary",
                                      aux_dim=N_FAILURE_CLASSES).to(device)
    model.load_state_dict(torch.load(work / "model.pt", map_location=device, weights_only=True))
    pva = predict(model, Xn, lt, va, OPERATING_FRAC, device)[0]
    pte = predict(model, Xn, lt, te, OPERATING_FRAC, device)[0]
    return dict(val_auc=float(roc_auc_score(y[va], pva)), test_auc=float(roc_auc_score(y[te], pte)),
                S_val=float(2 * np.std(1 - pva)), S_test=float(2 * np.std(1 - pte)),
                signal=float(signal_ratio_observed(X, lengths, mu, sd)))


def run_one(planet, seed, mu, sd, arch, tag, device, keep=False) -> dict:
    X, y, lengths = load(planet)
    work = WORK / tag
    t0 = time.time()
    meta = train_planet(planet, DATA, work, epochs=60, seed=seed, device=device,
                        norm_mode="global", norm_stats=(mu, sd), arch=arch)
    res = evaluate(work, arch, X, y, lengths, mu, sd, seed, device)
    res.update(planet=planet, seed=seed, arch=arch, best_epoch=meta["best_epoch"],
               seconds=round(time.time() - t0, 1))
    if not keep:
        shutil.rmtree(work, ignore_errors=True)
    return res


def mechanism(device) -> dict:
    out = {}
    X, y, lengths = load("venus")
    tr, va, te = train_val_test(len(y), 42)
    stats = {"per-timestep": fit_norm_stats(X[tr], lengths[tr], "per-timestep"),
             "grouped": grouped_stats("venus", group_of("venus"), DATA, 42, X.shape[1])}
    for mode, (mu, sd) in stats.items():
        tag = f"mechanism_venus_{mode}"
        res = run_one("venus", 42, mu, sd, "transformer", tag, device, keep=True)
        work = WORK / tag
        model = TrajectoryTransformer(input_dim=13, output_dim=1, task="binary", aux_dim=N_FAILURE_CLASSES).to(device)
        model.load_state_dict(torch.load(work / "model.pt", map_location=device, weights_only=True))
        model.eval()
        Xn = torch.from_numpy(apply_timestep_norm(X, mu, sd))
        x, m = make_prefix_batch(Xn, torch.from_numpy(lengths), te, OPERATING_FRAC, device)
        with torch.no_grad():
            emb = model.embedding(x) * math.sqrt(model.d_model)              # (B, T, 128), input part
            pe_all = model.pos_encoder.pe
            pe = (pe_all[0] if pe_all.dim() == 3 else pe_all)[1:emb.size(1) + 1].to(device)   # position 0 is the CLS token
            cls = model.encode(x, m)                                          # (B, 128)
            logit = model.forward_multitask(x, m)[0]
        valid = ~m
        zin = x[valid]                                                        # rows of scaled input
        sd_in = x.std(dim=0)[1:].mean().item()                               # spread of scaled input across missions
        emb_spread = emb.std(dim=0)[1:].norm(dim=-1).mean().item()           # |sd over missions| of embedded token
        emb_mean = emb.mean(dim=0)[1:].norm(dim=-1).mean().item()            # |mean| of embedded token
        pe_norm = pe.norm(dim=-1).mean().item() if pe is not None else float("nan")
        cls_spread = cls.std(dim=0).norm().item()
        cls_mean = cls.mean(dim=0).norm().item()
        w = model.embedding.weight
        out[mode] = dict(res, history=json.loads((work / "history.json").read_text()),
                         scaled_input_sd=sd_in, scaled_input_abs_mean=float(zin.abs().mean().item()),
                         embedded_spread=emb_spread, embedded_mean_norm=emb_mean, position_code_norm=pe_norm,
                         cls_spread=cls_spread, cls_mean_norm=cls_mean,
                         logit_sd=float(logit.std().item()), logit_mean=float(logit.mean().item()),
                         embedding_weight_fro=float(w.norm().item()))
        print(f"mechanism {mode}: input sd {sd_in:.3e}  emb spread {emb_spread:.3e} vs mean {emb_mean:.3e} "
              f"pe {pe_norm:.3e}  cls spread {cls_spread:.3e}  logit sd {logit.std().item():.3e}", flush=True)
    return out


def sweep(device, seeds=(42, 0, 1), alphas=(0.0, 0.25, 0.5, 0.75, 1.0), targets=None,
          out="graded_sweep.json", tag="sweep") -> list:
    """targets: list of planets, or a dict planet -> its own alphas (used by the fine sweep)."""
    targets = targets or {t: alphas for t in TARGETS}
    if not isinstance(targets, dict):
        targets = {t: alphas for t in targets}
    rows = []
    for seed in seeds:
        for planet, planet_alphas in targets.items():
            X, y, lengths = load(planet)
            tr, _, _ = train_val_test(len(y), seed)
            mk, qk = fit_norm_stats(X[tr], lengths[tr], "global")
            mG, qG = grouped_stats(planet, group_of(planet), DATA, seed, X.shape[1])
            for a in planet_alphas:
                mu = (1 - a) * mk + a * mG
                sd = qk ** (1 - a) * qG ** a
                r = run_one(planet, seed, mu, sd, "transformer", f"{tag}_{planet}_s{seed}_a{a}", device)
                r["alpha"] = a
                rows.append(r)
                print(f"{tag} {planet:8} seed {seed:2} a={a:.2f}  signal {r['signal']:.4f}  val AUC {r['val_auc']:.4f}  "
                      f"S_test {r['S_test']:.2e}  ({r['seconds']}s)", flush=True)
                (REPORTS / out).write_text(json.dumps(dict(alphas={t: list(v) for t, v in targets.items()},
                                                          runs=rows), indent=1))
    return rows


FINE = {"venus": (0.8, 0.85, 0.9, 0.95),
        "mercury": (0.05, 0.1, 0.15, 0.2, 0.3, 0.35, 0.4, 0.45)}


def lstm(device, seeds=(42, 0, 1, 2, 3)) -> list:
    rows = []
    for seed in seeds:
        for planet in TARGETS:
            X, y, lengths = load(planet)
            tr, _, _ = train_val_test(len(y), seed)
            for mode in ("per-timestep", "grouped"):
                if mode == "grouped":
                    mu, sd = grouped_stats(planet, group_of(planet), DATA, seed, X.shape[1])
                else:
                    mu, sd = fit_norm_stats(X[tr], lengths[tr], mode)
                r = run_one(planet, seed, mu, sd, "lstm", f"lstm_{planet}_{mode}_s{seed}", device)
                r["norm_mode"] = mode
                rows.append(r)
                print(f"lstm {planet:8} seed {seed:2} {mode:13} val AUC {r['val_auc']:.4f}  test AUC {r['test_auc']:.4f}  "
                      f"S_test {r['S_test']:.2e}  ({r['seconds']}s)", flush=True)
                (REPORTS / "lstm_grouped.json").write_text(json.dumps(dict(runs=rows), indent=1))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default="mechanism,sweep,lstm")    # also: fine
    args = ap.parse_args()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    for part in args.parts.split(","):
        if part == "mechanism":
            (REPORTS / "mechanism.json").write_text(json.dumps(mechanism(device), indent=1))
        elif part == "sweep":
            sweep(device)
        elif part == "lstm":
            lstm(device)
        elif part == "fine":
            # Finer steps around the two collapses of the graded sweep, to locate where they start:
            # Venus between a = 0.75 (works) and 1 (collapses), Mercury between 0 and 0.5.
            sweep(device, targets=FINE, out="fine_sweep.json", tag="fine")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
