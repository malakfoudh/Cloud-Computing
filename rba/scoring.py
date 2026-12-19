"""Risk-adaptive authentication scoring core.

Pure Python (no numpy) on purpose: the SAME module is imported by the batch
experiments (EC2) and by the real-time AWS Lambda risk engine, so the scores
measured offline are exactly the scores served online.

Data structures
---------------
profile  (per user, stored in DynamoDB online / dict offline):
    {"n": int, "counts": {feature: {value: count}}, "last": {...} | None,
     "fails": [ts, ...]}
global_stats (population statistics, stored in S3 online):
    {"total": int, "counts": {feature: {value: count}}}
event: dict with keys user_id, ts (epoch seconds), ip, asn, country, city,
       lat, lon, device_type, os, browser, hour_bin
"""
import math

# Behavioural features used by the user-behaviour-analytics (UBA) score and
# their weights. Hierarchical network features (ip -> asn -> country) and
# device features (browser, os, device_type) follow Freeman et al. (NDSS'16).
DEFAULT_CONFIG = {
    "features": {
        "ip": 1.0,
        "asn": 1.0,
        "country": 1.0,
        "browser": 1.0,
        "os": 1.0,
        "device_type": 0.5,
        "hour_bin": 0.5,
    },
    "alpha": 1.0,               # smoothing strength towards the global prior
    "term_clip": [-3.0, 6.0],   # clip each per-feature log-likelihood ratio
    "max_values_per_feature": 64,
    # Experimental, default OFF. When True, a login from an IP this user has never used
    # but from a network (ASN) the user already uses gets an IP term of 0 instead of the
    # "rare value" penalty (dynamic ISP / mobile addresses change often). Logins from a
    # known IP keep their (negative) term; a new ASN keeps its full IP term; users with no
    # history are unaffected. The flag is part of the scoring config saved with the model
    # (model/config.json), so the live service scores with the same definition it was
    # trained with. A model trained with one setting must be served with the same setting.
    "ip_known_asn_low_risk": False,
    # Zero-trust context signals (proposed approach, beyond pure UBA)
    "context": {
        "impossible_travel_kmh": 900.0,
        "impossible_travel_weight": 4.0,
        "ip_fanout_window_s": 3600,
        "ip_fanout_weight": 2.0,
        "failed_window_s": 3600,
        "failed_weight": 1.5,
    },
    # Learned risk model: logistic regression over the feature vector below.
    # None -> unsupervised score (sum of UBA terms + context terms).
    "model": None,
    # Decision thresholds on the risk score (set from the validation split)
    "thresholds": {"step_up": 8.0, "block": 20.0},
}

# Order of the inputs of the learned risk model
MODEL_INPUTS = ["ip", "asn", "country", "browser", "os", "device_type", "hour_bin",
                "impossible_travel", "log_speed", "ip_fanout", "failed_attempts",
                "log_history", "log_hours_since_last"]


def new_profile():
    return {"n": 0, "counts": {}, "last": None, "fails": []}


def new_global_stats():
    return {"total": 0, "counts": {}}


def _clip(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def feature_term(value, feat, profile, gstats, alpha):
    """log( p(value) / p(value | user) ) with Bayesian smoothing.

    Positive  -> value is unusual for this user (riskier).
    Negative  -> value is habitual for this user (safer).
    """
    gcounts = gstats["counts"].get(feat, {})
    gtotal = gstats["total"]
    p_global = (gcounts.get(value, 0) + 1.0) / (gtotal + len(gcounts) + 1.0)
    ucounts = profile["counts"].get(feat, {})
    n = profile["n"]
    p_user = (ucounts.get(value, 0) + alpha * p_global) / (n + alpha)
    return math.log(p_global / p_user)


def uba_score(event, profile, gstats, cfg=DEFAULT_CONFIG):
    """Weighted sum of per-feature log-likelihood ratios (Freeman-style)."""
    lo, hi = cfg["term_clip"]
    terms = {}
    total = 0.0
    known_asn_low_risk = cfg.get("ip_known_asn_low_risk", False)
    for feat, w in cfg["features"].items():
        t = _clip(feature_term(event[feat], feat, profile, gstats, cfg["alpha"]), lo, hi)
        if (known_asn_low_risk and feat == "ip"
                and event["ip"] not in profile["counts"].get("ip", {})
                and event["asn"] in profile["counts"].get("asn", {})):
            t = 0.0  # new IP on a network the user already uses: neutral, not rare
        terms[feat] = round(w * t, 4)
        total += w * t
    return total, terms


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def travel_speed_kmh(event, profile):
    last = profile.get("last")
    if not last or event.get("lat") is None or last.get("lat") is None:
        return 0.0
    dist = haversine_km(last["lat"], last["lon"], event["lat"], event["lon"])
    hours = max((event["ts"] - last["ts"]) / 3600.0, 1.0 / 60)
    if dist < 50:  # same metro area / geo-IP noise
        return 0.0
    return dist / hours


def context_terms(event, profile, ip_fanout, recent_fails, cfg=DEFAULT_CONFIG):
    """Zero-trust context signals evaluated on every request.

    ip_fanout    : number of distinct accounts seen from this IP in the window
    recent_fails : failed password attempts on this account in the window
    """
    c = cfg["context"]
    speed = travel_speed_kmh(event, profile)
    t_travel = c["impossible_travel_weight"] if speed > c["impossible_travel_kmh"] else 0.0
    t_fanout = c["ip_fanout_weight"] * math.log1p(max(0, ip_fanout - 1))
    t_fails = c["failed_weight"] * math.log1p(max(0, recent_fails))
    return {
        "impossible_travel": round(t_travel, 4),
        "ip_fanout": round(t_fanout, 4),
        "failed_attempts": round(t_fails, 4),
        "speed_kmh": round(speed, 1),
    }


def feature_vector(terms, ctx, event, profile):
    """Inputs of the learned risk model (see MODEL_INPUTS)."""
    last = profile.get("last")
    hours = (event["ts"] - last["ts"]) / 3600.0 if last else 24 * 365.0
    x = dict(terms)
    x.update({
        "impossible_travel": 1.0 if ctx["impossible_travel"] > 0 else 0.0,
        "log_speed": math.log1p(ctx["speed_kmh"]),
        "ip_fanout": ctx["ip_fanout"],
        "failed_attempts": ctx["failed_attempts"],
        "log_history": math.log1p(profile["n"]),
        "log_hours_since_last": math.log1p(max(hours, 0.0)),
    })
    return x


def linear_score(x, model):
    """Logit of the learned risk model: b + sum_i w_i * (x_i - mu_i) / sd_i."""
    z = model["bias"]
    for name, w, mu, sd in zip(model["inputs"], model["weights"], model["mean"], model["std"]):
        z += w * (x[name] - mu) / sd
    return z


def risk_score(event, profile, gstats, ip_fanout=1, recent_fails=0, cfg=DEFAULT_CONFIG):
    """Proposed risk score.

    Without a trained model: UBA score + zero-trust context terms.
    With a trained model (cfg["model"]): logistic-regression logit over the
    UBA per-feature terms and the context signals.
    """
    uba, terms = uba_score(event, profile, gstats, cfg)
    ctx = context_terms(event, profile, ip_fanout, recent_fails, cfg)
    unsup = uba + ctx["impossible_travel"] + ctx["ip_fanout"] + ctx["failed_attempts"]
    x = feature_vector(terms, ctx, event, profile)
    score = linear_score(x, cfg["model"]) if cfg.get("model") else unsup
    return score, {"uba": round(uba, 4), "unsupervised": round(unsup, 4),
                   "features": terms, "context": ctx, "x": x}


def decide(score, thresholds):
    """Map a risk score to a zero-trust access decision."""
    if score >= thresholds["block"]:
        return "BLOCK"
    if score >= thresholds["step_up"]:
        return "STEP_UP"  # require MFA (e.g. TOTP / push)
    return "ALLOW"


DECISION_ORDER = {"ALLOW": 0, "STEP_UP": 1, "BLOCK": 2}


def apply_rules(decision, event, profile, ctx):
    """Hard rules that can only RAISE the model decision, never lower it.

    Returns (decision, reasons); reasons = codes of every rule that fired:
      new_user           profile has no history          -> at least STEP_UP
      impossible_travel  travel speed over the limit     -> at least STEP_UP
      new_country        country never seen for account  -> at least STEP_UP
      new_device         browser family or OS never seen -> at least STEP_UP
    """
    reasons = []
    if profile["n"] == 0:
        reasons.append("new_user")
    if ctx.get("impossible_travel", 0) > 0:
        reasons.append("impossible_travel")
    if profile["n"] > 0 and event["country"] not in profile["counts"].get("country", {}):
        reasons.append("new_country")
    if is_new_device(event, profile):
        reasons.append("new_device")
    floor = "STEP_UP" if reasons else "ALLOW"
    if DECISION_ORDER[floor] > DECISION_ORDER[decision]:
        decision = floor
    return decision, reasons


def risk_percent(score, thresholds):
    """Human-friendly 0-100 risk value for dashboards (50 == step-up threshold)."""
    s0 = thresholds["step_up"]
    scale = max((thresholds["block"] - s0) / 3.0, 1e-6)
    return round(100.0 / (1.0 + math.exp(-(score - s0) / scale)), 1)


def is_new_device(event, profile):
    """Device = browser family (version ignored) + OS, never seen for this account.

    Shared by the baseline rule and the proposed hard rule `new_device`, so both
    use exactly the same device definition. Accounts without history are not
    "new device" (they are handled by new_user).
    """
    if profile["n"] == 0:
        return False
    families = {browser_family(b) for b in profile["counts"].get("browser", {})}
    oses = profile["counts"].get("os", {})
    return browser_family(event["browser"]) not in families or event["os"] not in oses


def baseline_rule(event, profile):
    """Static rule-based policy used as the baseline.

    Challenge (MFA) when the login comes from a country never seen for the
    account, or from a device (browser family + OS) never seen for the account.
    Accounts with no history are always challenged (first login).
    """
    if profile["n"] == 0:
        return True
    new_country = event["country"] not in profile["counts"].get("country", {})
    return new_country or is_new_device(event, profile)


def baseline_rule_strict(event, profile):
    """Stricter rule variant: device = exact browser version + OS (fingerprint-like)."""
    if profile["n"] == 0:
        return True
    c = profile["counts"]
    return (event["country"] not in c.get("country", {})
            or event["browser"] not in c.get("browser", {})
            or event["os"] not in c.get("os", {}))


def browser_family(browser):
    """'Chrome Mobile 131' -> 'Chrome Mobile'."""
    head, _, tail = browser.rpartition(" ")
    return head if head and tail.isdigit() else browser


def _bump(d, key, cap):
    d[key] = d.get(key, 0) + 1
    if len(d) > cap:  # keep profiles bounded (DynamoDB item size limit)
        drop = min(d, key=d.get)
        if drop != key:
            del d[drop]


def update_profile(profile, event, cfg=DEFAULT_CONFIG):
    """Learn from a verified (legitimate) login."""
    cap = cfg["max_values_per_feature"]
    for feat in cfg["features"]:
        _bump(profile["counts"].setdefault(feat, {}), event[feat], cap)
    profile["n"] += 1
    profile["last"] = {"ts": event["ts"], "lat": event.get("lat"),
                       "lon": event.get("lon"), "country": event["country"]}


def update_global(gstats, event, cfg=DEFAULT_CONFIG):
    for feat in cfg["features"]:
        d = gstats["counts"].setdefault(feat, {})
        d[event[feat]] = d.get(event[feat], 0) + 1
    gstats["total"] += 1
