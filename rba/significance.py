"""Exact McNemar tests on the generated data: is the gain over the baseline more than luck?

Reads the scored logins that the AWS run wrote (seed 42 and the repeat seeds) and compares, for the
same takeovers, which method caught them at the deployed policy (learned model at its threshold + the hard rules and lockout) -> results/significance.json

Usage: python -m rba.significance [--results results]
"""
import argparse
import glob
import json
import os

import pandas as pd

from rba.experiments import uncertainty


def one(folder):
    r = pd.read_csv(os.path.join(folder, "scored_logins.csv.gz"))
    with open(os.path.join(folder, "metrics.json")) as f:
        t = json.load(f)["thresholds"]["deployed"]["step_up"]
    test = r[r.split == "test"]
    if "rule_flag" not in test:
        raise SystemExit(f"{folder}: scored_logins.csv.gz has no rule columns, re-run rba.experiments")
    # deployed policy = model + rules
    return uncertainty(test, (test["learned"].values >= t) | (test["rule_flag"].values == 1))


def main():
    from scipy.stats import binomtest
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default="results")
    a = ap.parse_args()
    runs = {"seed-42": one(a.results)}
    for d in sorted(glob.glob(os.path.join(a.results, "seeds", "seed-*"))):
        runs[os.path.basename(d)] = one(d)
    b = sum(r["takeovers_only_baseline_caught"] for r in runs.values())
    p = sum(r["takeovers_only_proposed_caught"] for r in runs.values())
    out = {"runs": runs, "all_seeds": {
        "takeovers": sum(r["all"]["proposed"]["takeovers"] for r in runs.values()),
        "only_baseline_caught": b, "only_proposed_caught": p,
        "mcnemar_exact_p": float(binomtest(p, p + b).pvalue) if p + b else 1.0}}
    with open(os.path.join(a.results, "significance.json"), "w") as f:
        json.dump(out, f, indent=1)
    for k, r in runs.items():
        print(k, r["takeovers_only_baseline_caught"], r["takeovers_only_proposed_caught"], r["mcnemar_exact_p"],
              r["all"]["baseline"]["caught"], r["all"]["proposed"]["caught"])
    print(out["all_seeds"])


if __name__ == "__main__":
    main()
