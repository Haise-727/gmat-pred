"""
Build the single column Word file from srep/manuscript.tex.

  * %%TABLE eaai:<label>%% and %%FIGURE eaai:<label>%% copy that table or figure from
    eaai/manuscript.tex, so the numbers are the checked ones. %%TABLE eaai:<label>|<caption>%%
    replaces the caption with a shorter one.
  * %%GENTABLE dataset|hyper|signif%% builds a table from the data and result files.
  * Sections, tables, figures, equations, algorithms and citations are numbered in order of
    appearance. Citations are written as [1], [2,3].
  * Equations and $...$ math become Word equations (srep/omml.py). Numbers like 3.11e-05
    are written as 3.11 x 10^-5, and P(fail) as a variable.
  * References are formatted in the Nature style from srep/references.bib.

    python srep/make_srep_docx.py            # writes OrbitGuard_SciRep.docx in the repo root
"""

import json
import re
import sys
from pathlib import Path

import numpy as np
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor, Cm

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omml import omath  # noqa: E402

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "OrbitGuard_SciRep.docx"
REPORTS = REPO / "reports"

src = (HERE / "manuscript.tex").read_text()
eaai = (REPO / "eaai" / "manuscript.tex").read_text()


# ── 1. pull shared tables and figures, build generated tables ───────────────
def braced(m, i):
    """Content of the balanced {...} that starts at m[i], and the index after it."""
    depth = 0
    for j in range(i, len(m)):
        if m[j] == "{":
            depth += 1
        elif m[j] == "}":
            depth -= 1
            if depth == 0:
                return m[i + 1:j], j + 1
    raise ValueError(m)


def env_with_label(text, kind, label):
    for m in re.finditer(r"\\begin\{(" + kind + r"\*?)\}.*?\\end\{\1\}", text, re.S):
        if "\\label{" + label + "}" in m.group(0):
            return m.group(0)
    raise KeyError(label)


def gen_dataset():
    econ = {p["planet"]: p for p in json.loads((REPORTS / "prune_economics.json").read_text())["per_planet"]}
    rows = []
    for p in ["mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune"]:
        z = np.load(REPO / "data" / "per_planet" / f"{p}.npz")
        y = z["y"]
        group = "inner" if p in ("mercury", "venus", "mars") else "outer"
        rows.append(f"{p.capitalize()} & {group} & {len(y):,} & {100 * (y == 0).mean():.1f}\\% & {int(round(z['lengths'].mean()))} & {econ[p]['prop_days']:,.0f} \\\\")
    return ("\\begin{table}\n\\caption{The simulated missions of each target.}\n\\label{tab:dataset}\n\\begin{tabular}{llcccc}\n\\toprule\n"
            "Target & Group & Missions & Failure share & Steps & Flight time (days) \\\\\n\\midrule\n" + "\n".join(rows) +
            "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_hyper():
    rows = [
        ("Encoder", "Transformer, pre-layer normalization, CLS token"),
        ("Width, heads, layers", "128, 8, 4 (feed-forward size 512, dropout 0.1)"),
        ("Output heads", "failure probability, and failure type (loss weight 0.5)"),
        ("Loss", "binary cross-entropy weighted for class balance"),
        ("Optimizer", "AdamW, learning rate 0.001, weight decay 0.0001"),
        ("Schedule", "cosine annealing, 60 epochs, batch size 128"),
        ("Gradient clipping", "norm 1.0"),
        ("Training prefixes", "random length, 5\\% to 40\\% of each flight"),
        ("Failure-type sampling", "weights proportional to (1/count)\\textsuperscript{0.5}"),
        ("Model selection", "best validation AUC"),
        ("Baseline", "XGBoost, 300 trees, depth 5, learning rate 0.08"),
        ("Second dataset", "same Transformer, 20 epochs, batch size 256, window and horizon of 30 cycles; XGBoost with its default learning rate"),
    ]
    body = "\n".join(f"{a} & {b} \\\\" for a, b in rows)
    return ("\\begin{table}\n\\caption{Training settings of the models.}\n\\label{tab:hyper}\n"
            "\\begin{tabular}{ll}\n\\toprule\nSetting & Value \\\\\n\\midrule\n" + body + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_signif():
    s = json.loads((REPORTS / "significance.json").read_text())
    welch = {w["planet"]: w for w in s["welch_across_seeds"]}
    rows = []
    for p in ["venus", "mars", "mercury", "jupiter"]:
        r = [x for x in s["per_run"] if x["planet"] == p and x["seed"] == 42][0]
        w = welch[p]

        def pv(v):
            return "<0.001" if v < 0.001 else f"{v:.3f}"
        rows.append(f"{p.capitalize()} & {r['auc_per_timestep']:.4f} ({r['ci_per_timestep'][0]:.4f} to {r['ci_per_timestep'][1]:.4f}) & "
                    f"{r['auc_grouped']:.4f} ({r['ci_grouped'][0]:.4f} to {r['ci_grouped'][1]:.4f}) & "
                    f"{r['diff']:.4f} ({r['ci_diff'][0]:.4f} to {r['ci_diff'][1]:.4f}) & {r['mcnemar_b']}/{r['mcnemar_c']}, {pv(r['mcnemar_p'])} & "
                    f"{w['t']:.2f}, {pv(w['p'])} \\\\")
    return ("\\begin{table}\n\\caption{Statistical tests of per timestep against grouped scaling on the same test missions.}\n"
            "\\label{tab:signif}\n\\begin{tabular}{lccccc}\n\\toprule\n"
            "Target & Per timestep AUC & Grouped AUC & Difference & McNemar & Welch \\\\\n\\midrule\n" + "\n".join(rows) +
            "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_ablation():
    """The seed 42 ablation, with the signal ratio counted over observed steps only (src/ml/signal_ratio_valid.py)."""
    abl = {p["planet"]: p for p in json.loads((REPORTS / "normalisation_ablation.json").read_text())["paired"]}
    sig = {(r["planet"], r["norm_mode"]): r["signal_observed"]
           for r in json.loads((REPORTS / "signal_ratio_valid.json").read_text())["runs"] if r["seed"] == 42}
    rows = []
    for p in ["venus", "mars", "mercury", "jupiter"]:
        cells = [p.capitalize()]
        for m in ["per-timestep", "global", "grouped"]:
            cells += [f"{sig[(p, m)]:.4f}", f"{abl[p]['val_auc_' + m]:.4f}", f"{abl[p]['pred_std_' + m]:.2e}"]
        rows.append(" & ".join(cells) + " \\\\")
    return ("\\begin{table}\n\\caption{Scaling ablation on seed 42. sig: signal ratio; AUC: validation AUC; std: standard deviation of P(fail) "
            "on unseen missions.}\n\\label{tab:ablation}\n\\begin{tabular}{lccccccccc}\n\\toprule\n"
            " & \\multicolumn{3}{c}{per timestep} & \\multicolumn{3}{c}{global} & \\multicolumn{3}{c}{grouped} \\\\\n"
            "Target & sig & AUC & std & sig & AUC & std & sig & AUC & std \\\\\n\\midrule\n" + "\n".join(rows) +
            "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_dispersion():
    """Generation settings of every target, from reports/generation_parameters.json."""
    gp = json.loads((REPORTS / "generation_parameters.json").read_text())["targets"]
    rows = []
    for t in ["mercury", "venus", "mars", "jupiter", "saturn", "uranus", "neptune"]:
        d = gp[t]; hw = d["dispersion_uniform_half_width"]
        rows.append(f"{t.capitalize()} & {d['nominal']['TOI_V']:.4f} & {d['nominal']['AOP']:.3f} & {hw['dv_V']*1000:.1f} & "
                    f"{hw['dv_N']*1000:.2f} & {hw['RAAN']:.3f} & {hw['AOP']:.3f} & {hw['INC']:.3f} & "
                    f"{d['propagation_days']:,.0f} & {d['downsample_factor']} \\\\")
    return ("\\begin{table}\n\\caption{Generation settings of each target: nominal burn and AOP, and half-widths of the uniform offsets.}\n"
            "\\label{tab:dispersion}\n\\begin{tabular}{lccccccccc}\n\\toprule\n"
            "Target & $\\Delta v_V$ nominal (km/s) & AOP nominal (deg) & $b_{\\Delta v_V}$ (m/s) & $b_{\\Delta v_N}$, $b_{\\Delta v_B}$ (m/s) & "
            "$b_{\\mathrm{RAAN}}$ (deg) & $b_{\\mathrm{AOP}}$ (deg) & $b_{\\mathrm{INC}}$ (deg) & Duration (days) & $s_k$ \\\\\n\\midrule\n"
            + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_gmat():
    """The four simulator checks of reports/gmat_crosscheck.json."""
    g = json.loads((REPORTS / "gmat_crosscheck.json").read_text())
    t0, t1, t2, t3 = (g["test0_reproducibility"], g["test1_integrator_vs_gmat"], g["test2_step_convergence"],
                      g["test3_model_gap_vs_gmat"])
    e1 = [r["err_km"]["1"] for r in t3["runs"]]; e5 = [r["err_km"]["5"] for r in t3["runs"]]
    e30 = [r["err_km"]["30"] for r in t3["runs"]]; r30 = [r["rel_err"]["30"] for r in t3["runs"]]
    rows = [
        f"1. Reproducibility & re-run from stored offsets vs released labels & {t0['n']} & {t0['label_and_type_match']}/{t0['n']} labels and failure types identical \\\\",
        f"2. Integrator and frames & our RK4 vs GMAT PrinceDormand78, Earth gravity only, 2 days & {t1['n']} & largest position difference {t1['max_pos_err_km']:.2f} km \\\\",
        f"3. Step length & stored steps vs steps 10 times smaller, full flights & {t2['n']} & {t2['label_and_type_match']}/{t2['n']} labels identical, largest relative position change {t2['max_rel_pos_err']:.0e} \\\\",
        f"4. Model simplification & our Earth and target model vs GMAT with Sun, Moon and target on real ephemerides & {t3['n']} & "
        f"median gap {np.median(e1):.0f} km (1 day), {np.median(e5):,.0f} km (5 days), {np.median(e30):.1e} km or {100*np.median(r30):.0f}\\% (30 days) \\\\",
    ]
    return ("\\begin{table}\n\\caption{Checks of the mission simulator against GMAT R2026a and against itself.}\n\\label{tab:gmat}\n"
            "\\begin{tabular}{llcl}\n\\toprule\nTest & Comparison & Missions & Result \\\\\n\\midrule\n" + "\n".join(rows) +
            "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


TAU_S = 2.7e-3          # spread threshold set on validation (reports/diagnostic_eval.json)


def _sweep_rows(runs, targets):
    rows = []
    for t in targets:
        steps = sorted({x["alpha"] for x in runs if x["planet"] == t})
        for k, a in enumerate(steps):
            r = [x for x in runs if x["planet"] == t and x["alpha"] == a]
            sig = np.mean([x["signal"] for x in r]); va = [x["val_auc"] for x in r]
            flagged = sum(x["S_test"] < TAU_S for x in r); low = sum(x["val_auc"] <= 0.85 for x in r)
            rows.append(f"{t.capitalize() if k == 0 else ''} & {a:.2f} & {sig:.4f} & {min(va):.4f} to {max(va):.4f} & {low}/{len(r)} & {flagged}/{len(r)} \\\\")
    return rows


def _sweep_table(label, caption, rows):
    return ("\\begin{table}\n\\caption{" + caption + "}\n"
            "\\label{" + label + "}\n\\begin{tabular}{lccccc}\n\\toprule\n"
            "Target & $a$ & Signal ratio (mean) & Validation AUC (range) & AUC $\\le$ 0.85 & Flagged \\\\\n\\midrule\n"
            + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_sweep():
    runs = json.loads((REPORTS / "graded_sweep.json").read_text())["runs"]
    return _sweep_table("tab:sweep", "Graded compression between global ($a = 0$) and grouped ($a = 1$) statistics, over seeds 42, 0 and 1. "
                        "AUC $\\le$ 0.85 and Flagged count the runs below the AUC cutoff and below the spread threshold $\\tau_S$.",
                        _sweep_rows(runs, ["venus", "mars", "mercury", "jupiter"]))


def gen_fine():
    runs = json.loads((REPORTS / "fine_sweep.json").read_text())["runs"]
    return _sweep_table("tab:fine", "Finer steps of compression for Venus and Mercury, over seeds 42, 0 and 1. Columns as in Table~\\ref{tab:sweep}.",
                        _sweep_rows(runs, ["venus", "mercury"]))


def gen_lstm():
    runs = json.loads((REPORTS / "lstm_grouped.json").read_text())["runs"]
    rows = []
    for t in ["venus", "mars", "mercury", "jupiter"]:
        for mode in ["per-timestep", "grouped"]:
            r = [x for x in runs if x["planet"] == t and x["norm_mode"] == mode]
            if not r:
                continue
            va = np.array([x["val_auc"] for x in r]); te = np.array([x["test_auc"] for x in r])
            S = np.array([x["S_test"] for x in r])
            Sm = f"{S.min():.1e}" if S.min() < 0.01 else f"{S.min():.2f}"
            rows.append(f"{t.capitalize() if mode == 'per-timestep' else ''} & {mode.replace('-', ' ')} & {va.mean():.4f} ± {va.std():.4f} & "
                        f"{te.mean():.4f} ± {te.std():.4f} & {va.min():.3f} to {va.max():.3f} & {int((va <= 0.85).sum())}/{len(r)} & {Sm} & {int((S < TAU_S).sum())}/{len(r)} \\\\")
    return ("\\begin{table}\n\\caption{The LSTM in place of the Transformer, over five seeds (mean and standard deviation). Columns as in Table~\\ref{tab:sweep}.}\n"
            "\\label{tab:lstm}\n\\begin{tabular}{llcccccc}\n\\toprule\n"
            "Target & Scaling & Validation AUC & Test AUC & Validation AUC (range) & AUC $\\le$ 0.85 & Smallest $S$ & Flagged \\\\\n\\midrule\n"
            + "\n".join(rows) + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


def gen_mechanism():
    m = json.loads((REPORTS / "mechanism_analysis.json").read_text())
    c = json.loads((REPORTS / "constant_optimum.json").read_text())["runs"]
    c42 = [x for x in c if x["seed"] == 42][0]
    h, g = m["per-timestep"], m["grouped"]
    def f(v):
        return f"{v:.2e}" if abs(v) < 0.01 else f"{v:.3g}"
    rows = [
        ("Spread of the scaled input over missions", h["scaled_input_sd"], g["scaled_input_sd"]),
        ("Embedded token: deviation / shared part (Equation~\\ref{eq:embed})", h["token_deviation_to_shared"], g["token_deviation_to_shared"]),
        ("After the first layer normalization: deviation / shared part", h["after_layernorm_deviation_to_shared"], g["after_layernorm_deviation_to_shared"]),
        ("CLS output: deviation / shared part", h["cls_deviation_to_shared"], g["cls_deviation_to_shared"]),
        ("Standard deviation of the outcome logit", h["logit_sd"], g["logit_sd"]),
        ("Largest singular value of the embedding weights", h["embedding_weight_spectral"], g["embedding_weight_spectral"]),
        ("Mean P(fail) on test missions", h["p_fail_mean"], g["p_fail_mean"]),
    ]
    body = "\n".join(f"{a} & {f(b)} & {f(c_)} \\\\" for a, b, c_ in rows)
    body += f"\nLoss-optimal constant P(fail) (Equation~\\ref{{eq:constopt}}) & & {c42['predicted_constant_p_fail']:.3f} \\\\"
    return ("\\begin{table}\n\\caption{Inside the healthy and the collapsed Venus model (seed 42, test missions at 40\\% of the flight).}\n"
            "\\label{tab:mechanism}\n\\begin{tabular}{lcc}\n\\toprule\nQuantity & Per timestep (healthy) & Grouped (collapsed) \\\\\n\\midrule\n"
            + body + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


GEN = {"sweep": gen_sweep, "lstm": gen_lstm, "mechanism": gen_mechanism, "dispersion": gen_dispersion, "gmat": gen_gmat, "dataset": gen_dataset, "hyper": gen_hyper, "signif": gen_signif, "ablation": gen_ablation}
# ── tables that used to be copied by hand from eaai/manuscript.tex, now read from the result files ──
def _table(label, caption, cols, header, rows):
    return (f"\\begin{{table}}\n\\caption{{{caption}}}\n\\label{{{label}}}\n\\begin{{tabular}}{{{cols}}}\n\\toprule\n"
            + header + " \\\\\n\\midrule\n" + "\n".join(r + " \\\\" for r in rows) + "\n\\bottomrule\n\\end{tabular}\n\\end{table}")


ABL_SEEDS = {42: REPORTS / "normalisation_ablation.json",
             **{s: REPORTS / "multiseed_paper" / f"normalisation_ablation_seed{s}.json" for s in (0, 1, 2, 3)}}
XGB_SEEDS = {42: REPORTS / "baseline_invariance.json",
             **{s: REPORTS / "multiseed_paper" / f"baseline_invariance_seed{s}.json" for s in (0, 1, 2, 3)}}
FOUR = ["venus", "mars", "mercury", "jupiter"]


def gen_multiseed():
    runs = [dict(r, seed=s) for s, f in ABL_SEEDS.items() for r in json.loads(f.read_text())["runs"]]
    levels = json.loads((REPORTS / "diagnostic_eval.json").read_text())["runs"]
    rows = []
    for t in FOUR:
        pt = np.array([r["val_auc"] for r in runs if r["planet"] == t and r["norm_mode"] == "per-timestep"])
        gr = np.array([r["val_auc"] for r in runs if r["planet"] == t and r["norm_mode"] == "grouped"])
        col = sum(r["level"] == "collapsed" for r in levels if r["planet"] == t and r["norm_mode"] == "grouped")
        # population standard deviation over the five seeds (decided with the authors)
        rows.append(f"{t.capitalize()} & {pt.mean():.4f} ± {pt.std():.4f} & {gr.mean():.4f} ± {gr.std():.4f} & {col}/{len(gr)}")
    return _table("tab:multiseed", "Validation AUC over five seeds (mean and standard deviation) and the number of collapsed seeds.",
                  "lccc", "Target & Per timestep AUC & Grouped AUC & Collapsed", rows)


def gen_xgb():
    runs = json.loads((REPORTS / "baseline_invariance.json").read_text())["runs"]
    rows = []
    for t in FOUR:
        a = {r["norm_mode"]: r["tree_auc"] for r in runs if r["planet"] == t}
        v = [a["per-timestep"], a["global"], a["grouped"]]
        rows.append(f"{t.capitalize()} & {v[0]:.4f} & {v[1]:.4f} & {v[2]:.4f} & {max(v) - min(v):.4f}")
    return _table("tab:xgb", "XGBoost AUC on the same inputs for each scaling setting (seed 42).",
                  "lcccc", "Target & Per timestep & Global & Grouped & Spread", rows)


def gen_states():
    lv = json.loads((REPORTS / "diagnostic_eval.json").read_text())["levels"]
    def f(v):
        return f"{v:.2e}" if v < 0.01 else f"{v:.3f}"
    rows = [f"{k.capitalize()} & {lv[k]['n']} & {f(lv[k]['S_min'])} to {f(lv[k]['S_max'])} & {lv[k]['test_auc_median']:.4f}"
            for k in ("healthy", "mild", "severe", "collapsed")]
    return _table("tab:states", "The 60 runs grouped by state, with the spread score S and the median AUC on the test missions.",
                  "lccc", "State & Runs & $S$ (smallest to largest) & Median AUC", rows)


def gen_cutoffs():
    p = json.loads((REPORTS / "diagnostic_protocol.json").read_text())
    alt = p["alternative_summaries_roc_auc"]
    rows = []
    for c in p["cutoff_sweep"]:
        k = c["cutoff"]
        if k in (0.65, 0.75):
            continue
        sep = c["val_separable"]
        thr = f"{c['threshold']:.1e}" if sep else "none"
        miss, fa = (str(c["test_missed"]), str(c["test_false_alarms"])) if sep else ("n/a", "n/a")
        rows.append(f"{k:.2f} & {c['n_collapsed_val']}/{c['n_collapsed_test']} & {thr} & {miss} & {fa} & "
                    + " & ".join(f"{alt[s][str(k)]:.3f}" for s in ("S", "iqr", "range", "neg_entropy")))
    return _table("tab:cutoffs", "Effect of the AUC cutoff that defines a collapsed run.", "ccccccccc",
                  "Cutoff & Collapsed (val/test) & Threshold & Missed & False alarms & $S$ & IQR & Range & Entropy", rows)


def gen_cmapss():
    runs = json.loads((REPORTS / "second_dataset.json").read_text())["runs"]
    rows = []
    for sub in ("FD001", "FD002", "FD004"):
        for mode in ("pooled", "per-group"):
            r = [x for x in runs if x["subset"] == sub and x["mode"] == mode]
            if not r:
                continue
            te = np.array([x["test_auc"] for x in r])
            rows.append(f"{sub} & {mode} & {np.mean([x['signal_ratio'] for x in r]):.3f} & {te.mean():.4f} ± {te.std():.4f} & "
                        f"{np.mean([x['tree_test_auc'] for x in r]):.4f} & {np.mean([2 * x['pred_std_within_group'] for x in r]):.3f}")
    return _table("tab:cmapss", "Results on the turbofan data over five seeds. signal: signal ratio; AUC on test engines "
                  "(mean and standard deviation); S: spread score.", "llcccc",
                  "Subset & Scaling & signal & Transformer AUC & Tree AUC & $S$", rows)


def gen_economics():
    w = json.loads((REPORTS / "prune_economics.json").read_text())["weighted"]
    rows = [f"T0: six launch parameters, before propagating & {w['compute_saved_t0']:.1%} & {w['false_prune_rate_t0']:.2%} & {w['fail_recall_t0']:.2%}",
            f"T40: telemetry Transformer at 40\\% & {w['compute_saved_t40']:.1%} & {w['false_prune_rate_t40']:.2%} & {w['fail_recall_t40']:.2%}",
            f"Cascade: T0 where confident, else T40 & {w['cascade_saved']:.1%} & {w['cascade_false_prune']:.2%} & {w['cascade_recall']:.2%}"]
    rows = [r.replace("%", "\\%").replace("\\\\%", "\\%") for r in rows]
    return _table("tab:economics", "Compute saved by each screen on the test split, with thresholds set on validation.",
                  "lccc", "Screen & Compute saved & Good missions lost & Failure recall", rows)


GEN.update(fine=gen_fine, multiseed=gen_multiseed, xgb=gen_xgb, states=gen_states, cutoffs=gen_cutoffs, cmapss=gen_cmapss, economics=gen_economics)


src = "\n".join(l for l in src.split("\n") if not l.startswith("%%") or re.match(r"%%(TABLE|FIGURE|GENTABLE) ", l))
def pulled(kind, spec):
    """The eaai table or figure, with its caption replaced when the spec gives one after a |."""
    label, _, caption = spec.partition("|")
    block = env_with_label(eaai, kind, label.strip())
    if caption.strip():
        i = block.index("\\caption{") + len("\\caption")
        _, j = braced(block, i)
        block = block[:i] + "{" + caption.strip() + "}" + block[j:]
    return block


text = re.sub(r"%%TABLE eaai:([^%]+)%%", lambda m: pulled("table", m.group(1)), src)
text = re.sub(r"%%FIGURE eaai:([^%]+)%%", lambda m: pulled("figure", m.group(1)), text)
text = re.sub(r"%%GENTABLE (\w+)%%", lambda m: GEN[m.group(1)](), text)
text = text.replace("\\citep{", "\\cite{")
text = "\n".join(l for l in text.split("\n") if not l.lstrip().startswith("%"))

# American spelling for the text pulled from the British source; file names and labels are left alone
AMERICAN = [("NORMALISATION", "NORMALIZATION"), ("Normalisation", "Normalization"), ("normalisations", "normalizations"),
            ("normalisation", "normalization"), ("normalised", "normalized"), ("labelled", "labeled"), ("behaviour", "behavior"),
            ("initialisation", "initialization"), ("artefacts", "artifacts"), ("artefact", "artifact"), ("unmodelled", "unmodeled"),
            ("modelling", "modeling"), ("optimiser", "optimizer"), ("categorised", "categorized"), ("summarised", "summarized"),
            ("levelling", "leveling"), ("generalises", "generalizes"), ("standardisation", "standardization"),
            ("neighbourhood", "neighborhood"), ("whilst", "while"), ("centres", "centers")]
keep = re.compile(r"\\includegraphics(\[[^\]]*\])?\{[^}]*\}|\\label\{[^}]*\}|\\ref\{[^}]*\}|\\cite\{[^}]*\}")
parts, last = [], 0
for m in keep.finditer(text):
    seg = text[last:m.start()]
    for o, n in AMERICAN:
        seg = seg.replace(o, n)
    parts += [seg, m.group(0)]
    last = m.end()
seg = text[last:]
for o, n in AMERICAN:
    seg = seg.replace(o, n)
text = "".join(parts + [seg])

# ── 2. numbering ────────────────────────────────────────────────────────────
title = re.search(r"\\title\{(.*?)\}", text).group(1)
abstract = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S).group(1).strip()
keywords = re.search(r"\\begin\{keywords\}(.*?)\\end\{keywords\}", text, re.S).group(1).strip()
body = text[text.index("\\section{Introduction}"):]

LABELS = {}
sec = sub = 0
for m in re.finditer(r"\\(section|subsection)(\*?)\{([^}]*)\}(\s*\\label\{([^}]*)\})?", body):
    if m.group(2):
        continue
    if m.group(1) == "section":
        sec += 1; sub = 0; num = str(sec)
    else:
        sub += 1; num = f"{sec}.{sub}"
    if m.group(5):
        LABELS[m.group(5)] = num
for i, m in enumerate(re.finditer(r"\\begin\{table\*?\}.*?\\label\{([^}]*)\}", body, re.S), 1):
    LABELS[m.group(1)] = str(i)
for i, m in enumerate(re.finditer(r"\\begin\{figure\*?\}.*?\\label\{([^}]*)\}", body, re.S), 1):
    LABELS[m.group(1)] = str(i)
for i, m in enumerate(re.finditer(r"\\begin\{equation\}(.*?)\\end\{equation\}", body, re.S), 1):
    lab = re.search(r"\\label\{([^}]*)\}", m.group(1))
    if lab:
        LABELS[lab.group(1)] = str(i)
for i, m in enumerate(re.finditer(r"\\begin\{algorithm\}.*?\\label\{([^}]*)\}", body, re.S), 1):
    LABELS[m.group(1)] = str(i)

order = []
for m in re.finditer(r"\\cite\{([^}]*)\}", body):
    for k in m.group(1).split(","):
        k = k.strip()
        if k not in order:
            order.append(k)
CITE = {k: i + 1 for i, k in enumerate(order)}


def cite_str(keys):
    nums = sorted(CITE[k.strip()] for k in keys.split(","))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(f"{nums[i]}\u2013{nums[j]}" if j - i >= 2 else ",".join(str(n) for n in nums[i:j + 1]))
        i = j + 1
    return ",".join(out)


# ── 3. LaTeX to runs ────────────────────────────────────────────────────────
# A run is (text, format). A run with format {"math": latex} becomes a Word equation.
SCI = re.compile(r"(?<![\w.$])(\d+(?:\.\d+)?)e([-+]?)0*(\d+)(?!\w|\.\d)")


def sci_to_math(seg):
    """3.11e-05 -> $3.11\times10^{-5}$, outside math only."""
    out, pos = [], 0
    for m in re.finditer(r"\$[^$]*\$", seg):
        out.append(SCI.sub(lambda n: f"${n.group(1)}\\times10^{{{'-' if n.group(2) == '-' else ''}{n.group(3)}}}$",
                           seg[pos:m.start()]))
        out.append(m.group(0)); pos = m.end()
    out.append(SCI.sub(lambda n: f"${n.group(1)}\\times10^{{{'-' if n.group(2) == '-' else ''}{n.group(3)}}}$", seg[pos:]))
    return "".join(out)


def ref_num(label):
    return LABELS[label]


def sci_to_text(seg):
    """3.11e-05 -> 3.11x10 with a superscript -5, for table cells where an equation is too wide."""
    return SCI.sub(lambda n: f"{n.group(1)}\u00d710\\textsuperscript{{{'\u2212\u2060' if n.group(2) == '-' else ''}{n.group(3)}}}", seg)


def inline(s, base=None, table=False):
    base = base or {}
    s = re.sub(r"\\label\{[^}]*\}", "", s)
    s = re.sub(r"(Equations?|Eq\.)~\\ref\{([^}]*)\}", lambda m: f"{m.group(1)} ({ref_num(m.group(2))})", s)
    s = re.sub(r"(Section|Sections|Table|Tables|Fig\.|Figure|Figures|Algorithm)~\\ref\{([^}]*)\}",
               lambda m: f"{m.group(1)} {ref_num(m.group(2))}", s)
    s = re.sub(r"~\\ref\{(eq:[^}]*)\}", lambda m: f" ({ref_num(m.group(1))})", s)
    s = re.sub(r"~\\ref\{([^}]*)\}", lambda m: f" {ref_num(m.group(1))}", s)
    s = re.sub(r"\\ref\{([^}]*)\}", lambda m: f"{ref_num(m.group(1))}", s)      # bare refs in lists, "Tables 1, \\ref{b} and 2"
    s = re.sub(r"\s*\\cite\{([^}]*)\}", lambda m: " [" + cite_str(m.group(1)) + "]", s)
    s = re.sub(r"\\texttt\{([^}]*)\}", lambda m: m.group(1).replace("\\_", "_"), s)
    s = re.sub(r"\\emph\{([^}]*)\}", r"\\textit{\1}", s)
    s = re.sub(r"10\\textsuperscript\{(-?\d+)\}", r"$10^{\1}$", s)
    s = sci_to_text(s) if table else sci_to_math(s)
    s = re.sub(r"(?<![\w$])P\(fail\)", r"$P(\\mathrm{fail})$", s)
    parts = re.split(r"(\$[^$]*\$)", s)
    for k in range(0, len(parts), 2):
        t = parts[k]
        t = t.replace("\\_", "_").replace("\\%", "%").replace("\\&", "&").replace("~", "\u00a0")
        t = t.replace("---", "\u2014").replace("--", "\u2013")
        t = t.replace("``", "\u201c").replace("''", "\u201d")
        t = re.sub(r"(?<![A-Za-z0-9])`([^`']*)'", "\u2018\\1\u2019", t)
        t = re.sub(r'"([^"]*)"', "\u201c\\1\u201d", t)
        parts[k] = t.replace("'", "\u2019")
    s = "".join(parts)
    runs, pos = [], 0
    pat = re.compile(r"\\textbf\{([^}]*)\}|\\textit\{([^}]*)\}|\\textsuperscript\{([^}]*)\}|\$([^$]*)\$")
    for m in pat.finditer(s):
        if m.start() > pos:
            runs.append((s[pos:m.start()], dict(base)))
        if m.group(1) is not None:
            runs.append((m.group(1), dict(base, bold=True)))
        elif m.group(2) is not None:
            runs.append((m.group(2), dict(base, italic=True)))
        elif m.group(3) is not None:
            runs.append((m.group(3), dict(base, sup=True)))
        else:
            runs.append(("", dict(base, math=m.group(4))))
        pos = m.end()
    if pos < len(s):
        runs.append((s[pos:], dict(base)))
    merged = []
    for t, f in runs:
        if not f.get("math"):
            t = re.sub(r"[ \n]+", " ", t)
        if merged and merged[-1][1] == f and not f.get("math"):
            merged[-1] = (merged[-1][0] + t, f)
        else:
            merged.append((t, f))
    return merged


# ── 4. the Word document ────────────────────────────────────────────────────
d = Document()
sec0 = d.sections[0]
sec0.page_width, sec0.page_height = Cm(21.0), Cm(29.7)
for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
    setattr(sec0, side, Inches(1))
TEXT_W = 21.0 / 2.54 - 2.0          # inches

FONT = "Times New Roman"
st = d.styles["Normal"]
st.font.name = FONT; st.font.size = Pt(12)
st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
st.paragraph_format.line_spacing = 1.5
st.paragraph_format.space_after = Pt(6)
CAP = 12                            # caption size, same as the text
for name, size in (("Heading 1", 12), ("Heading 2", 12), ("Title", 14)):
    h = d.styles[name]
    h.font.name = FONT; h.font.size = Pt(size); h.font.bold = True; h.font.italic = False
    h.font.color.rgb = RGBColor(0, 0, 0)
    rpr = h.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rf.set(qn(a), FONT)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rf.get(qn(a)) is not None:
            del rf.attrib[qn(a)]
    h.paragraph_format.space_before = Pt(12 if name != "Title" else 0)
    h.paragraph_format.space_after = Pt(6)
    h.paragraph_format.line_spacing = 1.15
d.styles["Heading 2"].font.italic = False


def add_runs(p, runs, size=None):
    for t, f in runs:
        if f.get("math"):
            p._p.append(omath(f["math"], size=size or 12))
            continue
        r = p.add_run(t)
        if f.get("bold"): r.bold = True
        if f.get("italic"): r.italic = True
        if f.get("sub"): r.font.subscript = True
        if f.get("sup"): r.font.superscript = True
        if size: r.font.size = Pt(size)
    return p


def para(runs, align=WD_ALIGN_PARAGRAPH.JUSTIFY, size=None, style=None):
    p = d.add_paragraph(style=style)
    p.alignment = align
    return add_runs(p, runs, size)


# title block
t = d.add_paragraph(style="Title"); t.alignment = WD_ALIGN_PARAGRAPH.CENTER; t.add_run(title)
p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
for i, nm in enumerate(["Harsha Vardan M Sakamuri", "Rohit Michael Raj", "Valarmathi P."]):
    p.add_run(nm)
    r = p.add_run("1" + ("*" if nm.startswith("Valarmathi") else "")); r.font.superscript = True
    if i < 2:
        p.add_run(", ")
p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("1"); r.font.superscript = True
r = p.add_run("School of Computer Science and Engineering (SCOPE), Vellore Institute of Technology, Chennai 600127, India"); r.italic = True
p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.add_run("*Corresponding author: valarmathi.sudhakar@vit.ac.in")

d.add_paragraph("Abstract", style="Heading 1")
para(inline(abstract))
p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
r = p.add_run("Keywords: "); r.bold = True
p.add_run(keywords.replace(";", ","))


def set_cell_border(cell, **kw):
    tcPr = cell._tc.get_or_add_tcPr()
    b = tcPr.find(qn("w:tcBorders"))
    if b is None:
        b = OxmlElement("w:tcBorders"); tcPr.append(b)
    for edge, val in kw.items():
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), val); e.set(qn("w:sz"), "8"); e.set(qn("w:color"), "000000"); e.set(qn("w:space"), "0")
        b.append(e)


def parse_tabular(block):
    inner = re.search(r"\\toprule(.*?)\\bottomrule", block, re.S).group(1)
    inner = re.sub(r"\\cmidrule(\([a-z]+\))?\{[^}]*\}", "", inner)
    lines = [ln for ln in re.split(r"\\\\", inner.replace("\\midrule", "\\\\")) if ln.strip()]
    rows = []
    for ln in lines:
        cells = []
        for c in ln.strip().split("&"):
            c = c.strip()
            m = re.match(r"\\multicolumn\{(\d+)\}\{[a-z]\}\{(.*)\}$", c, re.S)
            cells.append(dict(text=m.group(2), span=int(m.group(1))) if m else dict(text=c, span=1))
        rows.append(cells)
    return rows


def add_table(block):
    cap = re.search(r"\\caption\{(.*?)\}\s*\\label\{([^}]*)\}", block, re.S)
    num = LABELS[cap.group(2)]
    cp = d.add_paragraph(); cp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    cp.paragraph_format.keep_with_next = True; cp.paragraph_format.line_spacing = 1.15
    r = cp.add_run(f"Table {num}. "); r.bold = True; r.font.size = Pt(CAP)
    add_runs(cp, inline(cap.group(1)), size=CAP)
    rows = parse_tabular(block)
    ncol = max(sum(c["span"] for c in r_) for r_ in rows)
    tb = d.add_table(rows=len(rows), cols=ncol)
    tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    tb.autofit = True
    size = 10 if ncol <= 6 else 9
    nhead = 2 if any(c["span"] > 1 for c in rows[0]) else 1
    numeric = re.compile(r"^[\s\d.,%()$\\a-z/<>+\-]*$")
    col_numeric = [True] * ncol
    for r_ in rows[nhead:]:
        cc = 0
        for c in r_:
            txt = c["text"].strip()
            if c["span"] == 1 and txt not in ("none", "n/a") and not re.fullmatch(r"[\d\s.,%()<>+/\-]*(e-?\d+)?[\d\s.,%()<>+/\-]*(to[\d\s.,%()e\-]*)?|\$?[\d.]+\s*\\pm\s*[\d.]+\$?|[\d/]+, ?[<\d.]+|[\d.\-]+, ?[<\d.e\-]+", txt):
                col_numeric[cc] = False
            cc += c["span"]
    # column widths in proportion to the widest content (longest word for text columns), so no word is split
    def plain(t):
        return re.sub(r"\\[a-z]+\{([^}]*)\}|[\\{}$]", r"\1", t)
    need = [0.0] * ncol
    for ri_, r_ in enumerate(rows):
        cc = 0
        for c in r_:
            if c["span"] == 1:
                t = plain(c["text"]).strip()
                longest = max((len(w) for w in t.split()), default=1)
                need[cc] = max(need[cc], longest + 1, min(len(t), 18) if ri_ >= nhead else 0)
            cc += c["span"]
    need = [n + 3 for n in need]          # room for the cell margins
    tot = sum(need)
    widths = [Inches(TEXT_W * n / tot) for n in need]
    tb.autofit = False
    for j, gc in enumerate(tb._tbl.tblGrid.findall(qn("w:gridCol"))):
        gc.set(qn("w:w"), str(int(widths[j].twips)))
    for row in tb.rows:
        for j, cell in enumerate(row.cells):
            cell.width = widths[j]
    for ri in range(nhead):
        trpr = tb.rows[ri]._tr.get_or_add_trPr()
        trpr.append(OxmlElement("w:tblHeader"))
    for ri, row in enumerate(rows):
        trpr = tb.rows[ri]._tr.get_or_add_trPr()
        trpr.append(OxmlElement("w:cantSplit"))
        col = 0
        for c in row:
            cell = tb.cell(ri, col)
            if c["span"] > 1:
                cell = cell.merge(tb.cell(ri, col + c["span"] - 1))
            cell.text = ""
            p_ = cell.paragraphs[0]
            p_.paragraph_format.line_spacing = 1.0; p_.paragraph_format.space_after = Pt(1)
            # short tables stay on one page; long ones may break, with the header repeated
            p_.paragraph_format.keep_with_next = ri < len(rows) - 1 and (len(rows) <= 12 or ri < nhead)
            p_.alignment = WD_ALIGN_PARAGRAPH.CENTER if (c["span"] > 1 or col_numeric[col]) else WD_ALIGN_PARAGRAPH.LEFT
            add_runs(p_, [(tx, dict(f, bold=f.get("bold") or ri < nhead)) for tx, f in inline(c["text"], table=True)], size=size)
            edges = {}
            if ri == 0:
                edges["top"] = "single"
            if ri == nhead - 1:
                edges["bottom"] = "single"
            if ri == len(rows) - 1:
                edges["bottom"] = "single"
            if edges:
                set_cell_border(cell, **edges)
            col += c["span"]
    gap = d.add_paragraph(); gap.paragraph_format.space_after = Pt(0); gap.paragraph_format.line_spacing = 1.0
    gap.add_run(" ").font.size = Pt(4)


WIDTH = {"fig_mechanism.png": 6.2, "fig_sweep.png": 6.2, "fig_data.png": 6.2, "fig_pipeline.png": 6.2, "fig1.png": 6.0, "fig_modes.png": 6.0, "fig2.png": 6.2, "fig3.png": 4.3, "fig4.png": 4.3, "fig5.png": 4.3, "fig6.png": 6.0}


def add_figure(block):
    png = re.search(r"\\includegraphics(\[[^\]]*\])?\{([^}]*)\}", block).group(2)
    path = HERE / png if (HERE / png).exists() else REPO / "eaai" / png
    cap = re.search(r"\\caption\{(.*?)\}\s*\\label\{([^}]*)\}", block, re.S)
    ip = d.add_paragraph(); ip.alignment = WD_ALIGN_PARAGRAPH.CENTER
    ip.paragraph_format.keep_with_next = True
    ip.add_run().add_picture(str(path), width=Inches(min(WIDTH.get(png, 5.5), TEXT_W)))
    cp = d.add_paragraph(); cp.alignment = WD_ALIGN_PARAGRAPH.CENTER; cp.paragraph_format.line_spacing = 1.15
    r = cp.add_run(f"Figure {LABELS[cap.group(2)]}. "); r.bold = True; r.font.size = Pt(CAP)
    add_runs(cp, inline(cap.group(1)), size=CAP)


def equation_paragraph(latex, n=None):
    """A centered Word equation, with its number at the right margin when n is given."""
    p = d.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf = p.paragraph_format
    pf.tab_stops.add_tab_stop(Inches(TEXT_W / 2), WD_TAB_ALIGNMENT.CENTER)
    pf.tab_stops.add_tab_stop(Inches(TEXT_W), WD_TAB_ALIGNMENT.RIGHT)
    pf.keep_with_next = True
    p.add_run("\t")
    p._p.append(omath(latex, size=12))
    if n is not None:
        p.add_run(f"\t({n})")
    return p


def add_equation(block, n):
    latex = re.sub(r"\\label\{[^}]*\}", "", block)
    equation_paragraph(" ".join(latex.split()).rstrip(",. "), n)


def add_algorithm(block):
    """A boxed algorithm: caption row, then numbered steps. \\EQ lines are centered equations."""
    cap = re.search(r"\\caption\{(.*?)\}\s*\\label\{([^}]*)\}", block, re.S)
    lines = re.findall(r"\\(REQUIRE|ENSURE|STATE|EQ|RETURN)\s+(.*?)(?=\n\s*\\(?:REQUIRE|ENSURE|STATE|EQ|RETURN)\s|\Z)",
                       block[cap.end():].strip(), re.S)
    tb = d.add_table(rows=2, cols=1); tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    c0, c1 = tb.cell(0, 0), tb.cell(1, 0)
    p = c0.paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.LEFT; p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    for row in tb.rows:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    r = p.add_run(f"Algorithm {LABELS[cap.group(2)]}. "); r.bold = True
    add_runs(p, [(t, dict(f, bold=True)) for t, f in inline(cap.group(1))])
    set_cell_border(c0, top="single", bottom="single"); set_cell_border(c1, bottom="single")
    first, step = True, 0
    for kind, txt in lines:
        txt = " ".join(txt.split())
        p = c1.paragraphs[0] if first else c1.add_paragraph()
        first = False
        pf = p.paragraph_format; pf.line_spacing = 1.15; pf.space_after = Pt(2); pf.keep_with_next = True
        if kind == "EQ":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p._p.append(omath(txt, size=11))
            continue
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pf.left_indent = Inches(0.4); pf.first_line_indent = Inches(-0.4)
        if kind in ("REQUIRE", "ENSURE"):
            r = p.add_run("Input: " if kind == "REQUIRE" else "Output: "); r.bold = True
        else:
            step += 1
            p.add_run(f"{step}.\t")
            pf.tab_stops.add_tab_stop(Inches(0.4))
            if kind == "RETURN":
                r = p.add_run("return "); r.bold = True
        add_runs(p, inline(txt), size=11)
        for r_ in p.runs:
            r_.font.size = Pt(11)
    gap = d.add_paragraph(); gap.paragraph_format.space_after = Pt(0); gap.add_run(" ").font.size = Pt(4)


# ── 5. references in Nature style ───────────────────────────────────────────
bibtxt = (HERE / "references.bib").read_text()
BIB = {}
for typ, key, bodytxt in re.findall(r"@(\w+)\{([^,]+),(.*?)\n\}", bibtxt, re.S):
    f = {k.lower(): " ".join(v.split()) for k, v in re.findall(r"(\w+)\s*=\s*\{((?:[^{}]|\{[^{}]*\})*)\}", bodytxt)}
    f["type"] = typ.lower()
    BIB[key.strip()] = f
ACC = {r"{\~o}": "õ", r"{\'i}": "í", r"{\'a}": "á", r'{\"u}': "ü", r'{\"a}': "ä", r"{\'e}": "é", r'{\"o}': "ö"}


def clean(s):
    for a, b in ACC.items():
        s = s.replace(a, b)
    s = s.replace("\\&", "&").replace("--", "\u2013")
    return re.sub(r"[{}]", "", s)


def ref_runs(k):
    f = BIB[k]
    authors = [a.strip() for a in clean(f.get("author", "")).split(" and ")]
    if len(authors) > 5 or "others" in authors:
        au = authors[0] + " et al."
    elif len(authors) > 1:
        au = ", ".join(authors[:-1]) + " & " + authors[-1]
    else:
        au = authors[0]
    runs = [(au + " ", {}), (clean(f.get("title", "")).rstrip(".") + ". ", {})]
    venue = clean(f.get("journal") or f.get("booktitle") or "")
    if f["type"] == "inproceedings":
        runs.append(("In ", {}))
    runs.append((venue, dict(italic=True)))
    if f.get("volume"):
        runs += [(" ", {}), (f["volume"], dict(bold=True))]
    if f.get("pages"):
        runs.append((", " + clean(f["pages"]), {}))
    runs.append((f" ({f.get('year', '')}).", {}))
    if f.get("doi"):
        runs.append((" https://doi.org/" + f["doi"], {}))
    elif f.get("url"):
        runs.append((" " + f["url"], {}))
    return runs


# ── 6. body ─────────────────────────────────────────────────────────────────
SCAN = re.compile(r"\\section(\*?)\{([^}]*)\}|\\subsection\{([^}]*)\}|\\begin\{(equation|itemize|algorithm|table\*?|figure\*?)\}")
eq_no = 0
refs_done = False


def write_refs():
    d.add_paragraph("References", style="Heading 1")
    for k in order:
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT          # justified lines with long DOIs leave wide gaps
        p.paragraph_format.line_spacing = 1.15; p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.left_indent = Inches(0.45); p.paragraph_format.first_line_indent = Inches(-0.45)
        p.paragraph_format.tab_stops.add_tab_stop(Inches(0.45))
        add_runs(p, [(f"[{CITE[k]}]\t", {})] + ref_runs(k), size=12)


def paragraphs(chunk):
    for c in re.split(r"\n\s*\n", chunk):
        c = c.strip()
        if c:
            para(inline(c))


pos = 0
while pos < len(body):
    m = SCAN.search(body, pos)
    if not m:
        paragraphs(body[pos:]); break
    paragraphs(body[pos:m.start()])
    pos = m.end()
    if m.group(2) is not None:
        name = m.group(2)
        if m.group(1):
            if name == "Funding" and not refs_done:
                write_refs(); refs_done = True
            d.add_paragraph(name, style="Heading 1")
        else:
            lab = re.match(r"\s*\\label\{([^}]*)\}", body[pos:])
            num = LABELS[lab.group(1)] if lab else ""
            d.add_paragraph(f"{num} {name}".strip(), style="Heading 1")
        lab = re.match(r"\s*\\label\{[^}]*\}", body[pos:])
        if lab:
            pos += lab.end()
    elif m.group(3) is not None:
        lab = re.match(r"\s*\\label\{([^}]*)\}", body[pos:])
        if lab:
            num = LABELS[lab.group(1)]; pos += lab.end()
        else:
            # unlabeled subsection: find its number by position
            k = sum(1 for _ in re.finditer(r"\\section\{", body[:m.start()]))
            j = sum(1 for _ in re.finditer(r"\\subsection\{", body[body.rfind("\\section{", 0, m.start()):m.start()])) + 1
            num = f"{k}.{j}"
        d.add_paragraph(f"{num} {m.group(3)}", style="Heading 2")
    else:
        env = m.group(4)
        end = body.index("\\end{" + env + "}", pos)
        block = body[pos:end]
        pos = end + len("\\end{" + env + "}")
        if env == "equation":
            eq_no += 1; add_equation(block, eq_no)
        elif env == "itemize":
            for item in re.split(r"\\item\s+", block)[1:]:
                p = para(inline(item), style="List Bullet")
        elif env == "algorithm":
            add_algorithm(block)
        elif env.startswith("table"):
            add_table(block)
        else:
            add_figure(block)
if not refs_done:
    write_refs()

# page numbers in the footer
fp = d.sections[0].footer.paragraphs[0]; fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
run = fp.add_run()
for tag, txt in (("begin", None), (None, "PAGE"), ("end", None)):
    if tag:
        e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), tag); run._r.append(e)
    else:
        e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = txt; run._r.append(e)

d.save(str(OUT))
unused = sorted(set(BIB) - set(order))
print("saved", OUT, "| citations", len(order), "| bib entries not cited:", unused)
