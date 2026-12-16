"""Streaming evaluation engine.

Replays the login stream in chronological order, exactly as the online
system would see it. For every successful-password login it computes the
baseline decision and every variant of the proposed risk score *before*
learning from the event; profiles are then updated only with verified
(legitimate) logins, which models a user passing the MFA step-up.
"""
import time
from collections import deque

from rba import scoring


def run_stream(df, cfg=scoring.DEFAULT_CONFIG):
    feats = list(cfg["features"])
    ctx = cfg["context"]
    profiles = {}
    gstats = scoring.new_global_stats()
    ip_window = {}       # ip -> deque[(ts, user)]
    fail_window = {}     # user -> deque[ts]
    out = []
    score_time = 0.0
    base_time = 0.0
    cols = ["event_id", "ts", "user_id", "ip", "lat", "lon", "success", "is_ato",
            "attack_type", "split"] + feats
    for row in df[cols].itertuples(index=False, name=None):
        ev = dict(zip(cols, row))
        ts, uid = ev["ts"], ev["user_id"]
        if ev["lat"] != ev["lat"]:  # NaN -> unknown location
            ev["lat"] = ev["lon"] = None

        # --- sliding-window context (all attempts, failed or not) ---
        dq = ip_window.setdefault(ev["ip"], deque())
        dq.append((ts, uid))
        while dq and dq[0][0] < ts - ctx["ip_fanout_window_s"]:
            dq.popleft()
        fq = fail_window.setdefault(uid, deque())
        while fq and fq[0] < ts - ctx["failed_window_s"]:
            fq.popleft()

        if not ev["success"]:
            fq.append(ts)
            continue

        prof = profiles.get(uid)
        if prof is None:
            prof = profiles[uid] = scoring.new_profile()

        t0 = time.perf_counter()
        fanout = len({u for _, u in dq})
        score, detail = scoring.risk_score(ev, prof, gstats, fanout, len(fq), cfg)
        score_time += time.perf_counter() - t0

        t1 = time.perf_counter()
        b_flag = scoring.baseline_rule(ev, prof)
        base_time += time.perf_counter() - t1

        c = detail["context"]
        out.append({
            "event_id": ev["event_id"], "ts": ts, "user_id": uid, "split": ev["split"],
            "is_ato": int(ev["is_ato"]), "attack_type": ev["attack_type"] if ev["attack_type"] == ev["attack_type"] else "",
            "history": prof["n"],
            "baseline_flag": int(b_flag),
            "new_country": int(prof["n"] > 0 and ev["country"] not in prof["counts"].get("country", {})),
            "baseline_strict_flag": int(scoring.baseline_rule_strict(ev, prof)),
            "uba": detail["uba"],
            "travel": c["impossible_travel"],
            "fanout": c["ip_fanout"],
            "fails": c["failed_attempts"],
            "unsupervised": detail["unsupervised"],
            "score": score,
            **{"x_" + k: v for k, v in detail["x"].items()},
        })

        scoring.update_global(gstats, ev, cfg)
        if not ev["is_ato"]:
            scoring.update_profile(prof, ev, cfg)
            fq.clear()  # successful verified login resets the failure counter

    import pandas as pd
    res = pd.DataFrame(out)
    stats = {"scored_logins": len(res),
             "mean_score_latency_us": 1e6 * score_time / max(len(res), 1),
             "mean_baseline_latency_us": 1e6 * base_time / max(len(res), 1),
             "score_time_s": score_time, "baseline_time_s": base_time}
    return res, profiles, gstats, stats
