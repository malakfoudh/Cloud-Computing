"""Experiments: baseline vs. proposed risk-adaptive authentication.

E1  main comparison on the test split (model trained on warm-up period,
    thresholds chosen on validation, metrics reported on test only).
    The proposed policy is exactly what the live service runs: the learned
    model (its own validated threshold, not re-tuned) PLUS the hard rules (new user, impossible travel, new country,
    new device) and the
    account lockout (5 failed passwords in an hour -> 5 minutes). The model-only
    and rules-only rows show what each part contributes.
E2  ablation of the proposed score (UBA, UBA+context, learned model)
E3  detection per attack type and per compromised account
E4  batch scalability: throughput vs. number of users (optional --scaling)

Usage:
    python -m rba.experiments --processed data/processed/ --out results/
"""
import argparse
import json
import time
import warnings

import numpy as np
from sklearn.metrics import roc_auc_score, roc_curve  # noqa: E402

from rba import engine, envinfo, io_utils, scoring

BLOCK_FCR = 0.0        # hard-block budget: no legitimate validation login may be blocked
MODEL_VARIANT = "Proposed (learned risk model)"          # score variant (ablation / roc / thresholds keys)
PROPOSED = "Proposed (model + rules)"                     # main policy = what the live service runs
BASELINE = "Baseline (static rules)"
STRICT = "Baseline, strict device rule"
LOWFRIC = "Proposed, low-friction (model + rules)"
MODEL_ONLY = "Proposed model only (no rules)"
MODEL_ONLY_LF = "Proposed model only, low-friction (no rules)"
RULES_ONLY = "Rules only"
SIGNAL_COLS = ["new_asn", "new_ip", "new_city", "new_hour", "ip_shared", "recent_fails"]
RULE_COLS = ["rule_new_user", "rule_impossible_travel", "rule_new_country", "rule_new_device", "locked"]
VARIANTS = {
    "UBA only (unsupervised)": "uba",
    "UBA + context (unsupervised)": "unsupervised",
    "Learned model, unconstrained": "learned_unconstrained",
    MODEL_VARIANT: "learned",
}
SEED = 42
# numpy 2 + Apple Accelerate emits spurious matmul RuntimeWarnings on macOS
warnings.filterwarnings("ignore", message=".*encountered in matmul")


def fit_risk_model(train, monotone=True, l2=1.0):
    """Class-balanced, L2-regularised logistic regression over the UBA terms
    and context signals, trained on the warm-up period only.

    monotone=True constrains every weight to be >= 0: a stronger anomaly
    signal can never *lower* the risk. This is a security property (an
    attacker cannot buy a lower score by looking more anomalous) and guards
    against spurious correlations learned from few labelled takeovers.
    Returned as plain JSON so the Lambda engine needs no numpy/scikit-learn.
    """
    from scipy.optimize import minimize
    cols = ["x_" + c for c in scoring.MODEL_INPUTS]
    X = train[cols].values.astype(float)
    y = train.is_ato.values.astype(float)
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    sw = np.where(y == 1, 0.5 / y.mean(), 0.5 / (1 - y.mean()))  # balanced weights
    n, d = Z.shape

    def loss(theta):
        w, b = theta[:d], theta[d]
        z = Z @ w + b
        p = 1.0 / (1.0 + np.exp(-z))
        ll = sw * (np.logaddexp(0, z) - y * z)
        g = sw * (p - y)
        reg = 0.5 * l2 * (w @ w) / n
        return ll.mean() + reg, np.append(Z.T @ g / n + l2 * w / n, g.mean())

    bounds = [(0, None) if monotone else (None, None)] * d + [(None, None)]
    r = minimize(loss, np.zeros(d + 1), jac=True, method="L-BFGS-B", bounds=bounds,
                 options={"maxiter": 5000})
    return {"inputs": list(scoring.MODEL_INPUTS), "weights": r.x[:d].round(6).tolist(),
            "bias": round(float(r.x[d]), 6), "mean": mu.round(6).tolist(),
            "std": sd.round(6).tolist(), "monotone": monotone, "l2": l2,
            "trained_on": {"rows": int(n), "ato": int(y.sum())}, "converged": bool(r.success)}


def apply_model(res, model):
    cols = ["x_" + c for c in model["inputs"]]
    X = (res[cols].values - np.array(model["mean"])) / np.array(model["std"])
    return model["bias"] + X @ np.array(model["weights"])


def f1_threshold(scores, labels):
    """Threshold maximising F1 on the validation split."""
    order = np.argsort(-scores)
    s, y = scores[order], labels[order]
    tp = np.cumsum(y); fp = np.cumsum(1 - y)
    f1 = 2 * tp / (tp + fp + y.sum())
    i = int(np.argmax(f1))
    return float(s[i])


def pick_threshold(scores, labels, max_fcr):
    """Lowest threshold whose false-challenge rate on legit logins <= max_fcr."""
    legit = np.sort(scores[labels == 0])
    if len(legit) == 0:
        return float("inf")
    k = int(np.floor(max_fcr * len(legit)))
    # threshold strictly above the (n-k)-th legit score
    idx = len(legit) - k - 1
    return float(np.nextafter(legit[idx], np.inf)) if idx >= 0 else float(legit[0])


def metrics(flag, y, extra=None):
    flag = np.asarray(flag).astype(bool)
    y = np.asarray(y).astype(bool)
    tp = int((flag & y).sum()); fp = int((flag & ~y).sum())
    fn = int((~flag & y).sum()); tn = int((~flag & ~y).sum())
    tpr = tp / max(tp + fn, 1)
    fcr = fp / max(fp + tn, 1)
    prec = tp / max(tp + fp, 1)
    f1 = 2 * prec * tpr / max(prec + tpr, 1e-12)
    m = {"TP": tp, "FP": fp, "FN": fn, "TN": tn,
         "detection_rate": round(tpr, 4), "false_challenge_rate": round(fcr, 4),
         "precision": round(prec, 4), "f1": round(f1, 4),
         "challenge_rate": round(float(flag.mean()) if flag.size else 0.0, 4)}
    if extra:
        m.update(extra)
    return m


def account_detection(test, flag):
    ato = test[test.is_ato == 1].assign(flag=np.asarray(flag)[test.is_ato.values == 1])
    per_acc = ato.groupby("user_id").flag.max()
    return round(float(per_acc.mean()), 4) if len(per_acc) else 0.0, int(len(per_acc))


def wilson(k, n, z=1.96):
    """95 % confidence interval of a proportion (good for small n)."""
    if not n:
        return [None, None]
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(float(mid - half), 4), round(float(mid + half), 4)]


def uncertainty(test, proposed_flag):
    """How sure are we? Intervals, paired exact test, and takeovers with / without history."""
    from scipy.stats import binomtest
    ato = (test.is_ato == 1).values
    b, p = test.baseline_flag.values.astype(bool), np.asarray(proposed_flag).astype(bool)
    only_b, only_p = int((ato & b & ~p).sum()), int((ato & p & ~b).sum())
    out = {"takeovers_only_baseline_caught": only_b, "takeovers_only_proposed_caught": only_p,
           "mcnemar_exact_p": round(float(binomtest(only_p, only_b + only_p).pvalue), 4) if only_b + only_p else 1.0}
    known = test.history.values > 0
    for name, m in (("all", np.ones(len(test), bool)), ("known_user", known), ("first_login", ~known)):
        g = {}
        for who, f in (("baseline", b), ("proposed", p)):
            k, n, fp, legit = int((m & ato & f).sum()), int((m & ato).sum()), int((m & ~ato & f).sum()), int((m & ~ato).sum())
            g[who] = {"caught": k, "takeovers": n, "detection": round(k / max(n, 1), 4), "detection_ci95": wilson(k, n),
                      "false_challenges": fp, "legit": legit, "fcr": round(fp / max(legit, 1), 4)}
        out[name] = g
    return out


def policy_flags(test, m):
    """Rebuild the test flag of every main policy from the thresholds stored in metrics `m`."""
    main, th = m["main"], m["thresholds"]
    learned, rules = test.learned.values, test.rule_flag.values == 1
    return {
        BASELINE: test.baseline_flag.values == 1,
        STRICT: test.baseline_strict_flag.values == 1,
        "Always MFA (reference)": np.ones(len(test), bool),
        PROPOSED: (learned >= th["deployed"]["step_up"]) | rules,
        LOWFRIC: (learned >= th["deployed_low_friction"]["step_up"]) | rules,
        MODEL_ONLY: learned >= main[MODEL_ONLY]["threshold"],
        MODEL_ONLY_LF: learned >= main[MODEL_ONLY_LF]["threshold"],
        RULES_ONLY: rules,
    }


def by_history(test, flags_by_key):
    """Metrics of each main policy on returning users and on first logins.

    A first login (history == 0) has nothing to compare with, so every policy challenges it
    (first logins always need MFA). The detector is judged on returning users (history > 0).
    flags_by_key maps a main-policy name to its boolean flag over `test`. For known users the
    paired exact McNemar test against the baseline is added (same method as uncertainty()).
    """
    from scipy.stats import binomtest
    y = test.is_ato.values.astype(bool)
    known = test.history.values > 0
    base = np.asarray(flags_by_key[BASELINE]).astype(bool)
    out = {}
    for key, flag in flags_by_key.items():
        flag = np.asarray(flag).astype(bool)
        mk = metrics(flag[known], y[known])
        only_b = int((y & known & base & ~flag).sum())
        only_p = int((y & known & flag & ~base).sum())
        mk["takeovers_only_baseline_caught"] = only_b
        mk["takeovers_only_policy_caught"] = only_p
        mk["mcnemar_exact_p_vs_baseline"] = (
            round(float(binomtest(only_p, only_b + only_p).pvalue), 4) if only_b + only_p else 1.0)
        out[key] = {"known_user": mk, "first_login": metrics(flag[~known], y[~known])}
    return out

CHANGED_REASONS = ["new_country", "new_device", "impossible_travel"]
UNCHANGED_CATS = ["new_network", "new_ip", "new_city", "unusual_hour", "shared_or_failed", "nothing_new"]


def false_challenge_breakdown(test, flags_by_key):
    """Why were real returning users challenged? One count per policy.

    Looks at real (is_ato == 0) logins of returning users (history > 0) that the policy flagged.
      changed    the user's behaviour changed: new country, new device or impossible travel
                 (any of the three; `reasons` counts each one, a login can have several)
      unchanged  none of the three; split by what WAS unusual, first match wins, so they add up:
                 new_network (ASN never seen) > new_ip (IP never seen, ASN seen) >
                 new_city (city never seen, IP and ASN seen) > unusual_hour (hour_bin never seen) >
                 shared_or_failed (IP used by 2+ accounts in the last hour, or a failed password
                 on the account in the last hour) > nothing_new (flagged on the weights alone)
    The "seen" columns come from the user's profile at scoring time (see engine.run_stream).
    A policy that has no flagged login in a group gets zeros. If the dataset has no city
    (every value missing), new_city is None (not available).
    """
    real = test.is_ato.values == 0
    ret = real & (test.history.values > 0)
    chg = {r: test["rule_" + r].values == 1 for r in CHANGED_REASONS}
    changed = chg["new_country"] | chg["new_device"] | chg["impossible_travel"]
    has_city = bool(test.new_city.sum() > 0)
    cat, taken = {}, np.zeros(len(test), bool)
    for name, col in (("new_network", test.new_asn.values == 1),
                      ("new_ip", test.new_ip.values == 1),
                      ("new_city", test.new_city.values == 1),
                      ("unusual_hour", test.new_hour.values == 1),
                      ("shared_or_failed", (test.ip_shared.values == 1) | (test.recent_fails.values == 1)),
                      ("nothing_new", np.ones(len(test), bool))):
        cat[name] = col & ~taken
        taken |= col
    out = {"returning_real_logins": int(ret.sum()), "real_logins": int(real.sum()),
           "city_available": has_city, "policies": {}}
    for key, flag in flags_by_key.items():
        f = np.asarray(flag).astype(bool) & ret
        ato_caught = int((np.asarray(flag).astype(bool) & (test.is_ato.values == 1)).sum())
        row = {"flagged": int(f.sum()), "takeovers_caught": ato_caught,
               "changed": int((f & changed).sum()),
               "changed_reasons": {r: int((f & chg[r]).sum()) for r in CHANGED_REASONS},
               "unchanged": int((f & ~changed).sum()),
               "unchanged_categories": {c: (int((f & ~changed & m).sum()) if has_city or c != "new_city" else None)
                                        for c, m in cat.items()}}
        assert row["changed"] + row["unchanged"] == row["flagged"]
        assert sum(v or 0 for v in row["unchanged_categories"].values()) == row["unchanged"], key
        out["policies"][key] = row
    return out


def evaluate(res, latency_us):
    val = res[res.split == "val"]
    test = res[res.split == "test"]
    yv, yt = val.is_ato.values, test.is_ato.values
    out = {"thresholds": {}, "main": {}, "ablation": {}, "by_attack": {}, "roc": {}}

    # ---- baselines (static rules): no threshold to tune ----
    for name, col in (("Baseline (static rules)", "baseline_flag"),
                      ("Baseline, strict device rule", "baseline_strict_flag")):
        bflag = test[col].values
        acc, n_acc = account_detection(test, bflag)
        out["main"][name] = metrics(bflag, yt, {
            "auc": None, "account_detection": acc, "compromised_accounts": n_acc})
    out["main"]["Always MFA (reference)"] = metrics(np.ones_like(yt), yt, {
        "auc": None, "account_detection": 1.0, "compromised_accounts": n_acc})

    # ---- proposed variants: thresholds chosen on validation only ----
    for name, col in VARIANTS.items():
        t_step = f1_threshold(val[col].values, yv)
        t_block = pick_threshold(val[col].values, yv, BLOCK_FCR)
        s = test[col].values
        flag = s >= t_step
        acc, _ = account_detection(test, flag)
        m = metrics(flag, yt, {
            "auc": round(float(roc_auc_score(yt, s)), 4),
            "account_detection": acc, "compromised_accounts": n_acc,
            "block_rate_ato": round(float((s[yt == 1] >= t_block).mean()), 4),
            "block_rate_legit": round(float((s[yt == 0] >= t_block).mean()), 4)})
        out["thresholds"][name] = {"step_up": round(t_step, 4), "block": round(t_block, 4)}
        out["ablation"][name] = m
        fpr, tpr, _ = roc_curve(yt, s)
        keep = np.unique(np.linspace(0, len(fpr) - 1, min(len(fpr), 400)).astype(int))
        out["roc"][name] = {"fpr": fpr[keep].round(5).tolist(), "tpr": tpr[keep].round(5).tolist()}
    # ---- operating points (all thresholds from validation) ----
    s_val, s_test = val.learned.values, test.learned.values
    r_val, r_test = val.rule_flag.values.astype(bool), test.rule_flag.values.astype(bool)
    lock_test = test.locked.values.astype(bool)
    b_val_fcr = float(val[yv == 0].baseline_flag.mean())
    b_val_tpr = float(val[yv == 1].baseline_flag.mean())
    t_block = out["thresholds"][MODEL_VARIANT]["block"]
    big = np.nanmax(res.learned.values) + 1e6

    # model only (ablation)
    t_m_iso = pick_threshold(s_val, yv, b_val_fcr)
    t_m_f1 = out["thresholds"][MODEL_VARIANT]["step_up"]
    ato_val = np.sort(s_val[yv == 1])
    t_m_tpr = float(ato_val[int(np.floor((1 - b_val_tpr) * len(ato_val)))])
    # model + rules: the model keeps its own validated thresholds, the rules sit on top
    # (same as the live handler); the threshold is NOT re-tuned for the combined policy
    t_iso, t_f1 = t_m_iso, t_m_f1
    auc_model = out["ablation"][MODEL_VARIANT]["auc"]
    comb_test_score = np.where(r_test, big, s_test)
    auc_comb = round(float(roc_auc_score(yt, comb_test_score)), 4)
    fpr, tpr, _ = roc_curve(yt, comb_test_score)
    keep = np.unique(np.linspace(0, len(fpr) - 1, min(len(fpr), 400)).astype(int))
    out["roc"][PROPOSED] = {"fpr": fpr[keep].round(5).tolist(), "tpr": tpr[keep].round(5).tolist()}

    def op(label, t, with_rules):
        flag = (s_test >= t) | (r_test if with_rules else False)
        blocked = (s_test >= t_block) | (lock_test if with_rules else False)
        acc, _ = account_detection(test, flag)
        return flag, metrics(flag, yt, {
            "label": label, "threshold": round(t, 4),
            "auc": auc_comb if with_rules else auc_model,
            "account_detection": acc, "compromised_accounts": n_acc,
            "block_rate_ato": round(float(blocked[yt == 1].mean()), 4),
            "block_rate_legit": round(float(blocked[yt == 0].mean()), 4)})

    flags, out["operating_points"] = {}, {}
    for key, (label, t, w) in {
            "iso_fcr": ("Proposed (model + rules), same challenge budget as baseline", t_iso, True),
            "max_f1": ("Proposed (model + rules), low-friction (max-F1)", t_f1, True),
            "iso_fcr_model_only": ("Model only, same challenge budget as baseline", t_m_iso, False),
            "max_f1_model_only": ("Model only, low-friction (max-F1)", t_m_f1, False),
            "iso_detection_model_only": ("Model only, same detection as baseline", t_m_tpr, False)}.items():
        flags[key], out["operating_points"][key] = op(label, t, w)
    out["baseline_val"] = {"fcr": round(b_val_fcr, 4), "detection": round(b_val_tpr, 4)}
    # information only: what the rules add on the validation split (no threshold is tuned on it)
    comb_v = (s_val >= t_iso) | r_val
    out["rules_validation"] = {
        "budget_fcr": round(b_val_fcr, 4),
        "rules_alone_fcr": round(float(r_val[yv == 0].mean()), 4),
        "rules_alone_detection": round(float(r_val[yv == 1].mean()), 4),
        "model_only_fcr": round(float((s_val >= t_iso)[yv == 0].mean()), 4),
        "model_only_detection": round(float((s_val >= t_iso)[yv == 1].mean()), 4),
        "model_plus_rules_fcr": round(float(comb_v[yv == 0].mean()), 4),
        "model_plus_rules_detection": round(float(comb_v[yv == 1].mean()), 4)}

    # main table: baselines, always-MFA, proposed (model + rules), low-friction, ablations
    out["main"][PROPOSED] = out["operating_points"]["iso_fcr"]
    out["main"][LOWFRIC] = out["operating_points"]["max_f1"]
    out["main"][MODEL_ONLY] = out["operating_points"]["iso_fcr_model_only"]
    out["main"][MODEL_ONLY_LF] = out["operating_points"]["max_f1_model_only"]
    acc_r, _ = account_detection(test, r_test)
    out["main"][RULES_ONLY] = metrics(r_test, yt, {
        "label": "Hard rules + lockout only (no model)", "auc": None, "account_detection": acc_r,
        "compromised_accounts": n_acc,
        "block_rate_ato": round(float(lock_test[yt == 1].mean()), 4),
        "block_rate_legit": round(float(lock_test[yt == 0].mean()), 4)})
    # deployed = the model's own validated thresholds; the live handler adds the rules on top
    out["thresholds"]["deployed"] = {"step_up": round(t_iso, 4), "block": t_block}
    out["thresholds"]["deployed_low_friction"] = {"step_up": round(t_f1, 4), "block": t_block}

    # ---- per attack type ----
    for at in sorted(test[test.is_ato == 1].attack_type.unique()):
        m = (test.is_ato == 1).values & (test.attack_type == at).values
        out["by_attack"][at] = {
            "n": int(m.sum()),
            "baseline": round(float(test.baseline_flag.values[m].mean()), 4),
            "proposed": round(float(flags["iso_fcr"][m].mean()), 4),
            "proposed_low_friction": round(float(flags["max_f1"][m].mean()), 4),
            "proposed_model_only": round(float(flags["iso_fcr_model_only"][m].mean()), 4),
            "rules_only": round(float(r_test[m].mean()), 4),
        }
    out["uncertainty"] = uncertainty(test, flags["iso_fcr"])
    out["uncertainty_model_only"] = uncertainty(test, flags["iso_fcr_model_only"])
    out["by_history"] = by_history(test, policy_flags(test, out))
    pf = policy_flags(test, out)
    out["false_challenge_breakdown"] = false_challenge_breakdown(
        test, {k: pf[k] for k in (BASELINE, MODEL_ONLY, PROPOSED)})

    # ---- why legit users get challenged ----
    legit = test[test.is_ato == 0]
    lflag = flags["iso_fcr"][(test.is_ato == 0).values]
    pfp = legit[lflag]
    mfp = legit[flags["iso_fcr_model_only"][(test.is_ato == 0).values]]
    bfp = legit[legit.baseline_flag == 1]
    out["false_challenge_causes"] = {
        "baseline": {"new_country": int(bfp.new_country.sum()), "count": int(len(bfp))},
        # a login can have several causes, so the causes may add up to more than count
        "proposed": {"new_country": int(pfp.rule_new_country.sum()),
                     "new_user": int(pfp.rule_new_user.sum()),
                     "impossible_travel": int(pfp.rule_impossible_travel.sum()),
                     "new_device": int(pfp.rule_new_device.sum()),
                     "locked": int(pfp.locked.sum()),
                     "model_only": int(((pfp[RULE_COLS].sum(axis=1)) == 0).sum()),
                     "count": int(len(pfp))},
        "proposed_model_only": {"new_country": int(mfp.new_country.sum()), "count": int(len(mfp))},
    }
    # each rule on its own (test split): what does every rule cost and what does it catch?
    out["rules_ablation"] = {}
    for name, f in (("new_user", test.rule_new_user), ("new_country", test.rule_new_country),
                    ("new_device", test.rule_new_device),
                    ("impossible_travel", test.rule_impossible_travel), ("locked", test.locked),
                    ("new_user + new_country", test.rule_new_user | test.rule_new_country),
                    ("new_user + new_country + new_device",
                     test.rule_new_user | test.rule_new_country | test.rule_new_device),
                    ("all rules + lockout", test.rule_flag)):
        out["rules_ablation"][name] = metrics(f.values, yt)
    # how often each rule fires on the test split
    ato_t = test[test.is_ato == 1]
    out["rule_stats"] = {c: {"takeovers": int(ato_t[c].sum()), "legit": int(legit[c].sum())}
                         for c in RULE_COLS + ["rule_flag"]}
    out["lockout"] = {
        "constants": {"failures": int(scoring.DEFAULT_CONFIG["context"].get("lockout_failures", 5)),
                      "window_s": scoring.DEFAULT_CONFIG["context"]["failed_window_s"],
                      "lock_s": int(scoring.DEFAULT_CONFIG["context"].get("lockout_s", 300))},
        "test_locked_logins_legit": int(legit.locked.sum()),
        "test_locked_logins_takeover": int(ato_t.locked.sum())}
    out["scoring_latency_us"] = round(latency_us, 2)
    out["test_counts"] = {"legit": int((yt == 0).sum()), "ato": int((yt == 1).sum())}
    out["val_counts"] = {"legit": int((yv == 0).sum()), "ato": int((yv == 1).sum())}
    return out


def scaling(df, fractions=(0.25, 0.5, 1.0), cfg=scoring.DEFAULT_CONFIG):
    users = np.array(sorted(df.user_id.unique()))
    rng = np.random.default_rng(0)
    rng.shuffle(users)
    rows = []
    for f in fractions:
        keep = set(users[: max(1, int(len(users) * f))])
        sub = df[df.user_id.isin(keep)]
        t = time.perf_counter()
        res, _, _, _ = engine.run_stream(sub, cfg)
        dt = time.perf_counter() - t
        rows.append({"fraction": f, "users": len(keep), "events": int(len(sub)),
                     "scored": int(len(res)), "seconds": round(dt, 3),
                     "events_per_s": round(len(sub) / dt, 1)})
        print(f"  scaling {f:>4}: {len(sub):,} events in {dt:.2f}s")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--processed", default="data/processed/")
    ap.add_argument("--out", default="results/")
    ap.add_argument("--scaling", action="store_true")
    ap.add_argument("--ip-known-asn-low-risk", action="store_true",
                    help="experimental: IP term = 0 for a new IP on an ASN the user already uses "
                         "(default off; saved in the model config)")
    a = ap.parse_args()
    cfg_scoring = json.loads(json.dumps(scoring.DEFAULT_CONFIG))
    cfg_scoring["ip_known_asn_low_risk"] = bool(a.ip_known_asn_low_risk)

    t_all = time.perf_counter()
    t = time.perf_counter()
    df = io_utils.read_csv(io_utils.join(a.processed, "events.csv.gz"),
                           dtype={"asn": str, "hour_bin": str, "user_id": str})
    load_s = time.perf_counter() - t

    t = time.perf_counter()
    res, profiles, gstats, st = engine.run_stream(df, cfg_scoring)
    stream_s = time.perf_counter() - t

    t = time.perf_counter()
    model = fit_risk_model(res[res.split == "warmup"], monotone=True)
    train_s = time.perf_counter() - t
    res["learned"] = apply_model(res, model)
    model_u = fit_risk_model(res[res.split == "warmup"], monotone=False)
    res["learned_unconstrained"] = apply_model(res, model_u)
    # sanity check: the pure-Python scorer used by Lambda gives identical scores
    row = res.iloc[len(res) // 2]
    x = {c: row["x_" + c] for c in model["inputs"]}
    assert abs(scoring.linear_score(x, model) - row.learned) < 1e-6

    results = evaluate(res, st["mean_score_latency_us"])
    results["model"] = model
    results["engine"] = {k: round(v, 4) if isinstance(v, float) else v for k, v in st.items()}
    results["model_unconstrained"] = model_u
    results["timing"] = {"load_s": round(load_s, 2), "stream_s": round(stream_s, 2),
                         "train_s": round(train_s, 3),
                         "events": int(len(df)), "events_per_s": round(len(df) / stream_s, 1)}
    if a.scaling:
        results["scaling"] = scaling(df, cfg=cfg_scoring)
    results["timing"]["total_s"] = round(time.perf_counter() - t_all, 2)
    results["environment"] = envinfo.collect()
    results["config"] = {"block_fcr": BLOCK_FCR, "seed": SEED, "scoring": cfg_scoring}

    io_utils.write_json(results, io_utils.join(a.out, "metrics.json"))
    keep = ["event_id", "ts", "user_id", "split", "is_ato", "attack_type", "history",
            "baseline_flag", "baseline_strict_flag", "uba", "unsupervised", "learned",
            "learned_unconstrained"] + RULE_COLS + ["rule_flag"] + SIGNAL_COLS
    io_utils.write_csv(res[keep], io_utils.join(a.out, "scored_logins.csv.gz"))
    # model artefacts for the online Lambda risk engine
    cfg = json.loads(json.dumps(cfg_scoring))
    # the live handler applies scoring.apply_rules on top of these model thresholds
    cfg["thresholds"] = dict(results["thresholds"]["deployed"])
    cfg["context"].setdefault("lockout_failures", 5)
    cfg["context"].setdefault("lockout_s", 300)
    cfg["rules"] = ["new_user", "impossible_travel", "new_country", "new_device"]
    cfg["model"] = model
    io_utils.write_json(cfg, io_utils.join(a.out, "model", "config.json"))
    io_utils.write_json(gstats, io_utils.join(a.out, "model", "global_stats.json"))
    io_utils.write_bytes(json.dumps(profiles).encode(), io_utils.join(a.out, "model", "profiles.json"))

    print(json.dumps({"baseline": results["main"]["Baseline (static rules)"],
                      "proposed": results["main"][PROPOSED],
                      "model_only": results["main"][MODEL_ONLY],
                      "rules_only": results["main"][RULES_ONLY],
                      "rules_validation": results["rules_validation"],
                      "timing": results["timing"]}, indent=1))


if __name__ == "__main__":
    main()
