"""Summarise the tested "new IP on a known network is low risk" change -> results/experiments/ip_known_asn.json

The change is the off-by-default option `--ip-known-asn-low-risk` (rba/scoring.py): the IP term of the
learned model is 0 when the login's IP is new for the user but its network (ASN) is already known.
Each dataset was run twice with `python -m rba.experiments`, once without (base) and once with the option
(variant): <dir>/{base_gen,base_pub,var_gen,var_pub}/{metrics.json,scored_logins.csv.gz}.
All numbers here are read from those files; nothing is typed in by hand.

The decision rule was fixed before the test split was looked at. It uses validation only:
ADOPT only if, on BOTH datasets, (1) the validation AUC of the learned model (no rules) drops by at most
0.005 and (2) the validation false-challenge rate at the baseline's detection level does not increase.

Usage: python -m rba.summarize_ip_experiment [RUNS_DIR] [--out results/experiments/ip_known_asn.json]
"""
import argparse
import json
import os
import warnings

import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.metrics import roc_auc_score

from rba.experiments import pick_threshold

DEFAULT_RUNS = "/private/tmp/claude-503/s/213242745557/scratchpad/exp"
DEPLOYED = "Proposed (model + rules)"
MODEL_ONLY = "Proposed model only (no rules)"
BASELINE = "Baseline (static rules)"
LEARNED = "Proposed (learned risk model)"
MAX_AUC_DROP = 0.005
DATASETS = {"generated": "gen", "public": "pub"}


def load(runs, name):
    with open(os.path.join(runs, name, "metrics.json")) as f:
        m = json.load(f)
    d = pd.read_csv(os.path.join(runs, name, "scored_logins.csv.gz"), low_memory=False)
    return m, d


def rate(a, b):
    return round(a / b, 4) if b else None


def validation(d):
    """Validation numbers for the learned model alone (no rules), as in rba.experiments."""
    v = d[d.split == "val"]
    y = v.is_ato.values == 1
    s = v.learned.values
    bf = v.baseline_flag.values == 1
    base_det, base_fcr = float(bf[y].mean()), float(bf[~y].mean())
    # same rule as the "iso_detection_model_only" operating point
    a = np.sort(s[y])
    t_det = float(a[int(np.floor((1 - base_det) * len(a)))])
    flag = s >= t_det
    fp, tp = int((flag & ~y).sum()), int((flag & y).sum())
    return {
        "auc": round(float(roc_auc_score(y, s)), 4),
        "n_takeovers": int(y.sum()), "n_legit": int((~y).sum()),
        "baseline_detection": round(base_det, 4), "baseline_fcr": round(base_fcr, 4),
        "threshold_at_baseline_detection": round(t_det, 4),
        "detection_at_baseline_detection": {"caught": tp, "of": int(y.sum()), "rate": rate(tp, int(y.sum()))},
        "fcr_at_baseline_detection": {"count": fp, "of": int((~y).sum()), "rate": rate(fp, int((~y).sum()))},
    }


def deployed_flags(m, d):
    """Deployed policy on the test split exactly as rba.experiments.by_history builds it (rounded threshold)."""
    t = d[d.split == "test"].reset_index(drop=True)
    thr = m["thresholds"]["deployed"]["step_up"]
    return t, (t.learned.values >= thr) | (t.rule_flag.values == 1)


def test_block(m):
    main, hist = m["main"][DEPLOYED], m["by_history"][DEPLOYED]
    ret = hist["known_user"]
    n_tk, n_lg = main["TP"] + main["FN"], main["FP"] + main["TN"]
    return {
        "auc_learned": m["ablation"][LEARNED]["auc"],
        "deployed": {
            "all_logins": {"TP": main["TP"], "n_takeovers": n_tk, "detection_rate": main["detection_rate"],
                           "FP": main["FP"], "n_legit": n_lg, "false_challenge_rate": main["false_challenge_rate"]},
            "returning_users": {"TP": ret["TP"], "n_takeovers": ret["TP"] + ret["FN"],
                                "detection_rate": ret["detection_rate"],
                                "FP": ret["FP"], "n_legit": ret["FP"] + ret["TN"],
                                "false_challenge_rate": ret["false_challenge_rate"]},
        },
    }


def baseline_block(m):
    main, ret = m["main"][BASELINE], m["by_history"][BASELINE]["known_user"]
    return {
        "all_logins": {"TP": main["TP"], "n_takeovers": main["TP"] + main["FN"],
                       "FP": main["FP"], "n_legit": main["FP"] + main["TN"],
                       "false_challenge_rate": main["false_challenge_rate"]},
        "returning_users": {"TP": ret["TP"], "n_takeovers": ret["TP"] + ret["FN"],
                            "FP": ret["FP"], "n_legit": ret["FP"] + ret["TN"],
                            "false_challenge_rate": ret["false_challenge_rate"]},
    }


def mcnemar(mb, db, mv, dv):
    tb, fb = deployed_flags(mb, db)
    tv, fv = deployed_flags(mv, dv)
    assert (tb.event_id.values == tv.event_id.values).all(), "runs are not on the same test logins"
    ato = tb.is_ato.values == 1
    known = tb.history.values > 0
    out = {}
    for key, mask in (("all_takeovers", ato), ("returning_takeovers", ato & known)):
        only_b = int((mask & fb & ~fv).sum())
        only_v = int((mask & fv & ~fb).sum())
        p = float(binomtest(only_v, only_b + only_v, 0.5).pvalue) if only_b + only_v else 1.0
        out[key] = {"only_base_caught": only_b, "only_variant_caught": only_v, "exact_p": round(p, 4)}
    # the rebuilt flags must give the saved returning-user catches
    for m, f in ((mb, fb), (mv, fv)):
        assert int((ato & known & f).sum()) == m["by_history"][DEPLOYED]["known_user"]["TP"]
    return out


def breakdown(m):
    pol = m["false_challenge_breakdown"]["policies"][DEPLOYED]
    return {"returning_real_logins": m["false_challenge_breakdown"]["returning_real_logins"],
            "flagged": pol["flagged"], "changed": pol["changed"], "unchanged": pol["unchanged"],
            "new_ip": pol["unchanged_categories"]["new_ip"],
            "new_network": pol["unchanged_categories"]["new_network"]}


def main():
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="?", default=DEFAULT_RUNS,
                    help="folder with base_gen, base_pub, var_gen, var_pub")
    ap.add_argument("--out", default="results/experiments/ip_known_asn.json")
    a = ap.parse_args()

    out = {
        "experiment": "ip_known_asn_low_risk",
        "environment": "local run, same code and data as the AWS run; base reproduces results/ exactly",
        "variant": ("The IP term of the learned model is 0 when the login's IP is new for the user but its "
                    "network (ASN) is already known for the user. A known IP keeps its (negative) term, a new "
                    "network keeps its full IP term, users with no history are unaffected. The model is retrained "
                    "and all thresholds are set again on the validation split. Option: --ip-known-asn-low-risk "
                    "(default off)."),
        "decision_rule": {
            "text": ("Fixed before the test split was looked at. ADOPT only if, on BOTH datasets, (1) the validation "
                     "AUC of the learned model (no rules) drops by no more than 0.005, and (2) the validation "
                     "false-challenge rate at the baseline's detection level (iso_detection_model_only) does not "
                     "increase."),
            "max_val_auc_drop": MAX_AUC_DROP,
            "fcr_must_not_increase": True,
        },
        "datasets": {},
    }
    all_pass = True
    for name, short in DATASETS.items():
        mb, db = load(a.runs, f"base_{short}")
        mv, dv = load(a.runs, f"var_{short}")
        vb, vv = validation(db), validation(dv)
        auc_drop = round(vb["auc"] - vv["auc"], 4)
        ok_auc = auc_drop <= MAX_AUC_DROP
        ok_fcr = vv["fcr_at_baseline_detection"]["count"] <= vb["fcr_at_baseline_detection"]["count"]
        passed = bool(ok_auc and ok_fcr)
        all_pass &= passed
        ds = {
            "validation": {"base": vb, "variant": vv,
                           "auc_change": round(vv["auc"] - vb["auc"], 4),
                           "auc_drop": auc_drop,
                           "auc_ok": bool(ok_auc),
                           "fcr_change": vv["fcr_at_baseline_detection"]["count"] - vb["fcr_at_baseline_detection"]["count"],
                           "fcr_ok": bool(ok_fcr),
                           "pass": passed},
            "test": {
                "base": {**test_block(mb), "baseline_reference": baseline_block(mb)},
                "variant": test_block(mv),
                "mcnemar_variant_vs_base_deployed": mcnemar(mb, db, mv, dv),
            },
        }
        if name == "public":
            ds["test"]["false_challenge_breakdown"] = {"base": breakdown(mb), "variant": breakdown(mv)}
        out["datasets"][name] = ds
    out["decision"] = "ADOPT" if all_pass else "REJECT"
    out["decision_reason"] = {n: ("pass" if d["validation"]["pass"] else "fail")
                              for n, d in out["datasets"].items()}

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote", a.out, "decision:", out["decision"])
    for n, d in out["datasets"].items():
        v = d["validation"]
        print(f"  {n}: val AUC {v['base']['auc']} -> {v['variant']['auc']}; FCR at baseline detection "
              f"{v['base']['fcr_at_baseline_detection']['count']} -> {v['variant']['fcr_at_baseline_detection']['count']} "
              f"of {v['base']['fcr_at_baseline_detection']['of']}; pass={v['pass']}")


if __name__ == "__main__":
    main()
