"""Design check: which extra rule should catch the takeovers that model + 3 rules still miss?

Compares three candidate rules on the test split, each added on top of the first rule set
(model + new user + impossible travel + new country + lockout):
  new_ip      the IP was never used by the account owner before
  new_asn     the network (ASN) was never used by the account owner before
  new_device  the browser family or OS was never used by the account owner before

"Seen before" is replayed in time order from the owner's own successful logins (a simple
approximation of the behaviour profile, without its 64-value cap). The deployed new-device rule is
measured exactly by rba.experiments (metrics.json, rules_ablation); this file only explains the choice.

Usage:
    python -m rba.rule_candidates --processed s3://BUCKET/processed/events.csv.gz --results results/
"""
import argparse
import json
import os

import numpy as np
import pandas as pd

from rba import io_utils, scoring

FIRST_RULES = ["rule_new_user", "rule_impossible_travel", "rule_new_country", "locked"]


def seen_before(events):
    """Per successful login: was its IP / ASN / device new for the account owner?"""
    seen, rows = {}, []
    for r in events.sort_values("ts").itertuples(index=False):
        s = seen.setdefault(r.user_id, (set(), set(), set()))
        dev = (scoring.browser_family(str(r.browser)), str(r.os))
        rows.append((r.event_id, r.ip not in s[0], str(r.asn) not in s[1], dev not in s[2]))
        if r.is_ato == 0:  # the profile learns from the owner's logins
            s[0].add(r.ip); s[1].add(str(r.asn)); s[2].add(dev)
    return pd.DataFrame(rows, columns=["event_id", "new_ip", "new_asn", "new_device"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--processed", required=True, help="processed events.csv.gz (local or s3://)")
    ap.add_argument("--results", default="results/")
    a = ap.parse_args()
    ev = io_utils.read_csv(a.processed, dtype={"asn": str, "user_id": str})
    ev = ev[ev.success == 1]
    scored = pd.read_csv(os.path.join(a.results, "scored_logins.csv.gz"), dtype={"user_id": str})
    cfg = json.load(open(os.path.join(a.results, "model", "config.json")))
    t = scored[scored.split == "test"].merge(seen_before(ev), on="event_id")
    ato, legit = t.is_ato.values == 1, t.is_ato.values == 0
    first = (t.learned.values >= cfg["thresholds"]["step_up"]) | (t[FIRST_RULES].sum(axis=1).values > 0)
    targeted = (t.attack_type == "targeted").values

    def row(flag):
        return {"caught": int((flag & ato).sum()), "targeted_caught": int((flag & ato & targeted).sum()),
                "legit_challenged": int((flag & legit).sum()),
                "fcr": round(float((flag & legit).sum() / legit.sum()), 4)}

    out = {"method": __doc__.split("\n\n")[1].replace("\n", " "),
           "test_takeovers": int(ato.sum()), "test_targeted": int((ato & targeted).sum()),
           "test_legit": int(legit.sum()),
           "first_rule_set": row(first),
           "missed_by_first_rule_set": int((ato & ~first).sum()),
           "missed_targeted": int((ato & ~first & targeted).sum()),
           "legit_share_new": {c: round(float(t[c].values[legit].mean()), 4)
                               for c in ("new_ip", "new_asn", "new_device")},
           "candidates": {}}
    base = row(first)
    for c in ("new_ip", "new_asn", "new_device"):
        r = row(first | t[c].values)
        r["extra_caught"] = r["caught"] - base["caught"]
        r["extra_legit_challenged"] = r["legit_challenged"] - base["legit_challenged"]
        out["candidates"][c] = r
    dest = os.path.join(a.results, "rule_candidates.json")
    with open(dest, "w") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({k: out[k] for k in ("missed_by_first_rule_set", "legit_share_new", "candidates")}, indent=1))
    print("wrote", dest)


if __name__ == "__main__":
    main()
