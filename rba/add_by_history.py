"""Add the returning-user / first-login split ("by_history") to existing metrics.json files.

Reads results/<dir>/metrics.json and scored_logins.csv.gz, rebuilds the policy flags from the
stored thresholds, and writes metrics["by_history"]. Everything else in metrics.json is kept.
Stops if the split does not add up to the totals already stored in metrics["main"].

    python -m rba.add_by_history [results_dir ...]      (default: results results/real_data)
"""
import json
import sys

import pandas as pd

from rba.experiments import by_history, policy_flags


def add(folder):
    path = f"{folder}/metrics.json"
    with open(path) as f:
        m = json.load(f)
    res = pd.read_csv(f"{folder}/scored_logins.csv.gz", low_memory=False)
    test = res[res.split == "test"].reset_index(drop=True)
    bh = by_history(test, policy_flags(test, m))
    for key, v in bh.items():
        for cell in ("TP", "FP", "FN", "TN"):
            got = v["known_user"][cell] + v["first_login"][cell]
            want = m["main"][key][cell]
            assert got == want, f"{folder}: {key}: {cell} known+first = {got}, main = {want}"
    m["by_history"] = bh
    with open(path, "w") as f:           # same format as io_utils.write_json
        f.write(json.dumps(m, indent=2, default=str))
    return bh


if __name__ == "__main__":
    for d in sys.argv[1:] or ["results", "results/real_data"]:
        bh = add(d)
        print(d, "OK")
        for key, v in bh.items():
            k, fl = v["known_user"], v["first_login"]
            print(f"  {key:50s} known TP {k['TP']}/{k['TP'] + k['FN']} FP {k['FP']} "
                  f"({k['false_challenge_rate']:.1%}) p={k['mcnemar_exact_p_vs_baseline']} | "
                  f"first TP {fl['TP']}/{fl['TP'] + fl['FN']} FP {fl['FP']}/{fl['FP'] + fl['TN']}")
