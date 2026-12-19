"""Streaming evaluation engine.

Replays the login stream in chronological order, exactly as the online
system would see it. For every successful-password login it computes the
baseline decision and every variant of the proposed risk score *before*
learning from the event; profiles are then updated only with verified
(legitimate) logins, which models a user passing the MFA step-up.
It also evaluates the live hard rules (scoring.apply_rules) and the account
lockout (5 failed passwords in an hour -> 5 minutes) with the same constants
as the Lambda handler; these only add columns, the model inputs are untouched.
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
    # Account lockout, same logic and constants as lambda_fn/handler.py::login_failed:
    # the Nth failed password within failed_window_s locks the account for lockout_s
    # (dataset timestamps play the role of the server clock). Kept apart from fail_window,
    # which feeds the model and must not change.
    max_fails = int(ctx.get("lockout_failures", 5))
    lock_s = int(ctx.get("lockout_s", 300))
    lock_fails = {}      # user -> deque[ts] failures counted towards the lock
    locked_until = {}    # user -> ts until which the account is locked
    n_locks = 0
    seen_city = {}       # user -> set of cities of verified logins (city is not a profile feature)
    out = []
    score_time = 0.0
    base_time = 0.0
    cols = ["event_id", "ts", "user_id", "ip", "lat", "lon", "success", "is_ato",
            "attack_type", "split", "city"] + feats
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
            if ts >= locked_until.get(uid, 0):  # failures during a lock are not recorded
                lf = lock_fails.setdefault(uid, deque())
                while lf and lf[0] < ts - ctx["failed_window_s"]:
                    lf.popleft()
                lf.append(ts)
                if len(lf) >= max_fails:
                    locked_until[uid] = ts + lock_s
                    n_locks += 1
                    lf.clear()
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
        # what was unusual about this login, read from the profile BEFORE it learns from the event
        # (first logins have nothing to compare with, so these stay 0 for them)
        known = prof["n"] > 0
        pc = prof["counts"]
        city = ev["city"]
        cities = seen_city.get(uid, ())
        city_known = isinstance(city, str) and city not in ("", "-")
        # hard rules: the very function the live handler applies on top of the model
        _, reasons = scoring.apply_rules("ALLOW", ev, prof, c)
        locked = ts < locked_until.get(uid, 0)
        r_new_user, r_travel, r_country, r_device = (
            "new_user" in reasons, "impossible_travel" in reasons,
            "new_country" in reasons, "new_device" in reasons)
        out.append({
            "event_id": ev["event_id"], "ts": ts, "user_id": uid, "split": ev["split"],
            "is_ato": int(ev["is_ato"]), "attack_type": ev["attack_type"] if ev["attack_type"] == ev["attack_type"] else "",
            "history": prof["n"],
            "baseline_flag": int(b_flag),
            "new_country": int(prof["n"] > 0 and ev["country"] not in prof["counts"].get("country", {})),
            "rule_new_user": int(r_new_user), "rule_impossible_travel": int(r_travel),
            "rule_new_country": int(r_country), "rule_new_device": int(r_device),
            "locked": int(locked),
            "rule_flag": int(r_new_user or r_travel or r_country or r_device or locked),
            "baseline_strict_flag": int(scoring.baseline_rule_strict(ev, prof)),
            "new_asn": int(known and ev["asn"] not in pc.get("asn", {})),
            "new_ip": int(known and ev["ip"] not in pc.get("ip", {})),
            "new_city": int(known and city_known and city not in cities),
            "new_hour": int(known and ev["hour_bin"] not in pc.get("hour_bin", {})),
            "ip_shared": int(c["ip_fanout"] > 0),          # >= 2 accounts on this IP in the last hour
            "recent_fails": int(c["failed_attempts"] > 0),  # >= 1 failed password on this account in the last hour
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
            if city_known:
                seen_city.setdefault(uid, set()).add(city)
            fq.clear()  # successful verified login resets the failure counter
            if not locked:
                lock_fails.get(uid, deque()).clear()

    import pandas as pd
    res = pd.DataFrame(out)
    stats = {"scored_logins": len(res),
             "mean_score_latency_us": 1e6 * score_time / max(len(res), 1),
             "mean_baseline_latency_us": 1e6 * base_time / max(len(res), 1),
             "lockouts": n_locks,
             "score_time_s": score_time, "baseline_time_s": base_time}
    return res, profiles, gstats, stats
