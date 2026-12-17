"""Experiments: baseline vs. proposed risk-adaptive authentication.

E1  main comparison on the test split (model trained on warm-up period,
    thresholds chosen on validation, metrics reported on test only)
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

BLOCK_FCR = 0.0005     # hard-block budget: at most 0.05 % of legitimate logins blocked
PROPOSED = "Proposed (learned risk model)"
VARIANTS = {
    "UBA only (unsupervised)": "uba",
    "UBA + context (unsupervised)": "unsupervised",
    "Learned model, unconstrained": "learned_unconstrained",
    PROPOSED: "learned",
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
         "challenge_rate": round(flag.mean(), 4)}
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
    # ---- operating points of the learned model (all thresholds from validation) ----
    s_val, s_test = val.learned.values, test.learned.values
    b_val_fcr = float(val[yv == 0].baseline_flag.mean())
    b_val_tpr = float(val[yv == 1].baseline_flag.mean())
    t_iso_fcr = pick_threshold(s_val, yv, b_val_fcr)
    ato_val = np.sort(s_val[yv == 1])
    t_iso_tpr = float(ato_val[int(np.floor((1 - b_val_tpr) * len(ato_val)))])
    t_f1 = out["thresholds"][PROPOSED]["step_up"]
    ops = {"iso_fcr": ("Proposed, same challenge budget as baseline", t_iso_fcr),
           "iso_detection": ("Proposed, same detection as baseline", t_iso_tpr),
           "max_f1": ("Proposed, low-friction (max-F1)", t_f1)}
    out["operating_points"] = {}
    for key, (label, t) in ops.items():
        flag = s_test >= t
        acc, _ = account_detection(test, flag)
        out["operating_points"][key] = metrics(flag, yt, {
            "label": label, "threshold": round(t, 4), "auc": out["ablation"][PROPOSED]["auc"],
            "account_detection": acc, "compromised_accounts": n_acc})
    out["baseline_val"] = {"fcr": round(b_val_fcr, 4), "detection": round(b_val_tpr, 4)}
    # main proposed policy = same challenge budget as the baseline (iso-cost comparison)
    out["main"][PROPOSED] = out["operating_points"]["iso_fcr"]
    out["main"]["Proposed, low-friction (max-F1)"] = out["operating_points"]["max_f1"]
    out["thresholds"]["deployed"] = {"step_up": round(t_iso_fcr, 4),
                                     "block": out["thresholds"][PROPOSED]["block"]}

    # ---- per attack type ----
    for at in sorted(test[test.is_ato == 1].attack_type.unique()):
        m = (test.is_ato == 1).values & (test.attack_type == at).values
        out["by_attack"][at] = {
            "n": int(m.sum()),
            "baseline": round(float(test.baseline_flag.values[m].mean()), 4),
            "proposed": round(float((s_test[m] >= t_iso_fcr).mean()), 4),
            "proposed_low_friction": round(float((s_test[m] >= t_f1).mean()), 4),
        }
    t_step = t_iso_fcr
    out["uncertainty"] = uncertainty(test, s_test >= t_iso_fcr)

    # ---- why legit users get challenged ----
    legit = test[test.is_ato == 0]
    bfp = legit[legit.baseline_flag == 1]
    pfp = legit[legit.learned >= t_step]
    out["false_challenge_causes"] = {
        "baseline": {"new_country": int(bfp.new_country.sum()), "count": int(len(bfp))},
        "proposed": {"new_country": int(pfp.new_country.sum()), "count": int(len(pfp))},
    }
    out["scoring_latency_us"] = round(latency_us, 2)
    out["test_counts"] = {"legit": int((yt == 0).sum()), "ato": int((yt == 1).sum())}
    out["val_counts"] = {"legit": int((yv == 0).sum()), "ato": int((yv == 1).sum())}
    return out


def scaling(df, fractions=(0.25, 0.5, 1.0)):
    users = np.array(sorted(df.user_id.unique()))
    rng = np.random.default_rng(0)
    rng.shuffle(users)
    rows = []
    for f in fractions:
        keep = set(users[: max(1, int(len(users) * f))])
        sub = df[df.user_id.isin(keep)]
        t = time.perf_counter()
        res, _, _, _ = engine.run_stream(sub)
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
    a = ap.parse_args()

    t_all = time.perf_counter()
    t = time.perf_counter()
    df = io_utils.read_csv(io_utils.join(a.processed, "events.csv.gz"),
                           dtype={"asn": str, "hour_bin": str, "user_id": str})
    load_s = time.perf_counter() - t

    t = time.perf_counter()
    res, profiles, gstats, st = engine.run_stream(df)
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
        results["scaling"] = scaling(df)
    results["timing"]["total_s"] = round(time.perf_counter() - t_all, 2)
    results["environment"] = envinfo.collect()
    results["config"] = {"block_fcr": BLOCK_FCR, "seed": SEED, "scoring": scoring.DEFAULT_CONFIG}

    io_utils.write_json(results, io_utils.join(a.out, "metrics.json"))
    keep = ["event_id", "ts", "user_id", "split", "is_ato", "attack_type", "history",
            "baseline_flag", "baseline_strict_flag", "uba", "unsupervised", "learned",
            "learned_unconstrained"]
    io_utils.write_csv(res[keep], io_utils.join(a.out, "scored_logins.csv.gz"))
    # model artefacts for the online Lambda risk engine
    cfg = json.loads(json.dumps(scoring.DEFAULT_CONFIG))
    cfg["thresholds"] = results["thresholds"]["deployed"]
    cfg["model"] = model
    io_utils.write_json(cfg, io_utils.join(a.out, "model", "config.json"))
    io_utils.write_json(gstats, io_utils.join(a.out, "model", "global_stats.json"))
    io_utils.write_bytes(json.dumps(profiles).encode(), io_utils.join(a.out, "model", "profiles.json"))

    b = results["main"]["Baseline (static rules)"]
    p = results["main"][PROPOSED]
    print(json.dumps({"baseline": b, "proposed": p, "timing": results["timing"]}, indent=1))


if __name__ == "__main__":
    main()
