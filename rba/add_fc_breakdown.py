"""Add "false_challenge_breakdown" (why real returning users were challenged) to existing metrics.json files.

No retraining. For each dataset the engine replays the processed events with the SAVED config and
model (results/<dir>/model/config.json) to get the new per-login signal columns (new_asn, new_ip,
new_city, new_hour, ip_shared, recent_fails). They are joined to the saved scored_logins by event_id.
The replay must reproduce the saved test rows exactly (learned score, history, every rule column,
baseline flag) or the script stops and says what differs. Everything else in metrics.json is kept.

    python -m rba.add_fc_breakdown        (generated: results, data/processed; public: results/real_data, data/processed/real)
"""
import json
import sys

import numpy as np
import pandas as pd

from rba import engine
from rba.experiments import (BASELINE, MODEL_ONLY, PROPOSED, RULE_COLS, SIGNAL_COLS, apply_model,
                             false_challenge_breakdown, policy_flags)

DATASETS = [("results", "data/processed/events.csv.gz"),
            ("results/real_data", "data/processed/real/events.csv.gz")]
EXACT = ["history", "baseline_flag", "baseline_strict_flag", "is_ato", "rule_flag"] + RULE_COLS


def replay(folder, events):
    with open(f"{folder}/model/config.json") as f:
        cfg = json.load(f)
    df = pd.read_csv(events, dtype={"asn": str, "hour_bin": str, "user_id": str}, low_memory=False)
    res, _, _, _ = engine.run_stream(df, cfg)
    res["learned"] = apply_model(res, cfg["model"])
    return res


def check(folder, saved, res):
    """Assert that the replay equals the saved scores on every row of the test split."""
    new = res.set_index("event_id")
    old = saved[saved.split == "test"].set_index("event_id")
    missing = old.index.difference(new.index)
    assert len(missing) == 0, f"{folder}: {len(missing)} saved test logins are missing in the replay"
    new = new.loc[old.index]
    diff = np.abs(new.learned.values - old.learned.values)
    assert diff.max() < 1e-6, f"{folder}: learned differs, max abs diff {diff.max()} on {(diff >= 1e-6).sum()} rows"
    for c in EXACT:
        bad = (new[c].values != old[c].values).sum()
        assert bad == 0, f"{folder}: column {c} differs on {bad} test rows"
    return float(diff.max()), len(old)


def add(folder, events):
    res = replay(folder, events)
    saved = pd.read_csv(f"{folder}/scored_logins.csv.gz", low_memory=False)
    max_diff, n = check(folder, saved, res)
    test = saved[saved.split == "test"].reset_index(drop=True)
    test = test.drop(columns=[c for c in SIGNAL_COLS if c in test.columns]).merge(
        res[["event_id"] + SIGNAL_COLS], on="event_id", how="left", validate="one_to_one")
    assert test[SIGNAL_COLS].notna().all().all()
    path = f"{folder}/metrics.json"
    with open(path) as f:
        m = json.load(f)
    pf = policy_flags(test, m)
    fb = false_challenge_breakdown(test, {k: pf[k] for k in (BASELINE, MODEL_ONLY, PROPOSED)})
    # the flagged counts must match what by_history already stores for returning users
    for k, v in fb["policies"].items():
        want = m["by_history"][k]["known_user"]["FP"]
        assert v["flagged"] == want, f"{folder}: {k}: flagged real returning {v['flagged']} != by_history FP {want}"
    m["false_challenge_breakdown"] = fb
    with open(path, "w") as f:           # same format as io_utils.write_json
        f.write(json.dumps(m, indent=2, default=str))
    return fb, max_diff, n


if __name__ == "__main__":
    for folder, events in DATASETS:
        fb, max_diff, n = add(folder, events)
        print(f"{folder}: replay reproduces {n:,} saved test rows (max |learned diff| = {max_diff:.2e}, 0 mismatches)")
        print(json.dumps(fb, indent=1))
