"""
Inside the healthy and the collapsed Venus model (seed 42), from the checkpoints kept by
src/ml/extra_experiments.py (models/_extra/mechanism_venus_<mode>/).

For the test missions at 40% of the flight, restricted to the steps that every mission
reaches (so no padded row enters), the token of mission i at step t is split into its mean
over missions and the deviation from that mean. At each stage we report the size of the
deviation (what tells missions apart) against the size of the shared part:

  scaled input z            sd over missions, averaged over steps and features
  embedding  sqrt(d)(Wz+b)  |deviation| against |mean + position code|
  after the first LayerNorm the same ratio (Pre-LN normalises each token on its own)
  CLS output                |deviation| against |mean|
  outcome logit             standard deviation and mean

plus the size of the embedding weights and the validation AUC per epoch. Writes
reports/mechanism_analysis.json.

    python -m src.ml.mechanism_analysis
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import torch

from src.ml.model import TrajectoryTransformer
from src.ml.per_planet_train import apply_timestep_norm, make_prefix_batch
from src.ml.planet_config import N_FAILURE_CLASSES, OPERATING_FRAC
from src.ml.splits import train_val_test

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "models" / "_extra"


def ratio(t: torch.Tensor) -> tuple[float, float, float]:
    """t: (missions, steps, d). Mean over steps of |sd over missions| and |mean over missions|."""
    dev = t.std(dim=0).norm(dim=-1).mean().item()
    mean = t.mean(dim=0).norm(dim=-1).mean().item()
    return dev, mean, dev / mean


@torch.no_grad()
def analyse(mode: str, device) -> dict:
    work = WORK / f"mechanism_venus_{mode}"
    z = np.load(ROOT / "data" / "per_planet" / "venus.npz")
    X, y, lengths = z["X"], z["y"], z["lengths"]
    _, _, te = train_val_test(len(y), 42)
    st = np.load(work / "norm_stats.npz")
    Xn = torch.from_numpy(apply_timestep_norm(X, st["mu"], st["sd"]))
    model = TrajectoryTransformer(input_dim=13, output_dim=1, task="binary", aux_dim=N_FAILURE_CLASSES).to(device)
    model.load_state_dict(torch.load(work / "model.pt", map_location=device, weights_only=True))
    model.eval()
    x, m = make_prefix_batch(Xn, torch.from_numpy(lengths), te, OPERATING_FRAC, device)
    T0 = int((~m).sum(dim=1).min().item())                       # steps every mission reaches
    zin = x[:, :T0]
    d = model.d_model
    emb = model.embedding(zin) * math.sqrt(d)                     # (B, T0, d)
    pe_all = model.pos_encoder.pe
    pe = (pe_all[0] if pe_all.dim() == 3 else pe_all)[1:T0 + 1].to(device)
    tok = emb + pe                                                 # what the first layer receives (CLS aside)
    ln1 = model.transformer_encoder.layers[0].norm1(tok)
    cls = model.encode(x, m)
    logit = model.forward_multitask(x, m)[0]
    e_dev, e_mean, _ = ratio(emb)
    t_dev, t_mean, t_ratio = ratio(tok)
    l_dev, l_mean, l_ratio = ratio(ln1)
    W = model.embedding.weight
    hist = json.loads((work / "history.json").read_text())
    return dict(
        steps_used=T0,
        scaled_input_sd=float(zin.std(dim=0).mean().item()),
        embedding_deviation=e_dev, embedding_mean=e_mean, position_code_norm=float(pe.norm(dim=-1).mean().item()),
        token_deviation_to_shared=t_ratio, token_deviation=t_dev, token_shared=t_mean,
        after_layernorm_deviation_to_shared=l_ratio,
        cls_deviation=float(cls.std(dim=0).norm().item()), cls_mean=float(cls.mean(dim=0).norm().item()),
        cls_deviation_to_shared=float(cls.std(dim=0).norm().item() / cls.mean(dim=0).norm().item()),
        logit_sd=float(logit.std().item()), logit_mean=float(logit.mean().item()),
        p_fail_mean=float(1 - torch.sigmoid(logit).mean().item()),
        embedding_weight_fro=float(W.norm().item()), embedding_weight_spectral=float(torch.linalg.matrix_norm(W, 2).item()),
        val_auc_by_epoch=[h["val_auc"] for h in hist], loss_by_epoch=[h["loss"] for h in hist])


def main() -> int:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    out = {mode: analyse(mode, device) for mode in ("per-timestep", "grouped")}
    for mode, r in out.items():
        print(f"{mode:13} input sd {r['scaled_input_sd']:.2e}  token dev/shared {r['token_deviation_to_shared']:.2e}  "
              f"after LN {r['after_layernorm_deviation_to_shared']:.2e}  CLS dev/shared {r['cls_deviation_to_shared']:.2e}  "
              f"logit sd {r['logit_sd']:.2e}  |W|2 {r['embedding_weight_spectral']:.2f}  best val AUC {max(r['val_auc_by_epoch']):.4f}")
    (ROOT / "reports" / "mechanism_analysis.json").write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
