"""Real-time risk-adaptive authentication decision service.

Routes (called by webapp/server.py on the web servers):
  POST /login-risk   body = login context after a correct password
                     -> {"decision": ALLOW|STEP_UP|BLOCK, "risk": 0-100, ...}
  POST /login-failed body = {"user_id", "ip"}  (records a failed password attempt)
  POST /mfa-verified body = {"event_id"}        (user passed step-up MFA -> learn)
  GET  /health

State (STATE_BACKEND = "dynamodb" or "s3"):
  per-user behaviour profiles, per-IP windows of accounts, audit log of every decision
  S3        model/config.json, model/global_stats.json (loaded at cold start)
"""
import json
import os
import time
import uuid
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError

import scoring

BUCKET = os.environ["MODEL_BUCKET"]

_s3 = boto3.client("s3")
_model = {}


def _load_model():
    if not _model:
        t = time.time()
        _model["cfg"] = json.loads(_s3.get_object(Bucket=BUCKET, Key="model/config.json")["Body"].read())
        _model["g"] = json.loads(_s3.get_object(Bucket=BUCKET, Key="model/global_stats.json")["Body"].read())
        _model["load_ms"] = round(1000 * (time.time() - t), 1)
    return _model["cfg"], _model["g"]


def _resp(code, body):
    return {"statusCode": code, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body)}


class DynamoState:
    """Profiles, IP windows and audit events in three DynamoDB tables."""

    def __init__(self):
        ddb = boto3.resource("dynamodb")
        self.profiles = ddb.Table("rba-user-profiles")
        self.ips = ddb.Table("rba-ip-activity")
        self.events = ddb.Table("rba-auth-events")

    def get_profile(self, user_id):
        item = self.profiles.get_item(Key={"user_id": user_id}).get("Item")
        return json.loads(item["profile"]) if item else None

    def put_profile(self, user_id, profile):
        self.profiles.put_item(Item={"user_id": user_id, "profile": json.dumps(profile),
                                     "updated": int(time.time())})

    def ip_accounts(self, ip, window_no, user_id, expires):
        r = self.ips.update_item(
            Key={"ip": ip, "window": window_no},
            UpdateExpression="ADD accounts :u SET expires = :e",
            ExpressionAttributeValues={":u": {user_id}, ":e": expires}, ReturnValues="UPDATED_NEW")
        return len(r["Attributes"]["accounts"])

    def put_event(self, event_id, rec, expires):
        self.events.put_item(Item=dict(rec, event_id=event_id, expires=expires))

    def get_event(self, event_id):
        return self.events.get_item(Key={"event_id": event_id}).get("Item")


class S3State:
    """The same state as small JSON objects in S3 (for accounts without DynamoDB).

    state/profiles/<user>.json, state/events/<event>.json and one empty marker object
    state/ip/<ip>/<window>/<user> per account seen on an IP, so concurrent requests never
    overwrite each other. A bucket lifecycle rule deletes old markers and events.
    """

    def _get(self, key):
        try:
            return json.loads(_s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
        except ClientError as e:
            if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return None
            raise

    def _put(self, key, obj):
        _s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj).encode(),
                       ContentType="application/json")

    def get_profile(self, user_id):
        return self._get(f"state/profiles/{quote(user_id, safe='')}.json")

    def put_profile(self, user_id, profile):
        self._put(f"state/profiles/{quote(user_id, safe='')}.json", profile)

    def ip_accounts(self, ip, window_no, user_id, expires):
        prefix = f"state/ip/{quote(ip, safe='')}/{window_no}/"
        _s3.put_object(Bucket=BUCKET, Key=prefix + quote(user_id, safe=""), Body=b"")
        return _s3.list_objects_v2(Bucket=BUCKET, Prefix=prefix)["KeyCount"]

    def put_event(self, event_id, rec, expires):
        self._put(f"state/events/{quote(event_id, safe='')}.json", dict(rec, event_id=event_id))

    def get_event(self, event_id):
        return self._get(f"state/events/{quote(event_id, safe='')}.json")


_state = S3State() if os.environ.get("STATE_BACKEND") == "s3" else DynamoState()


def _get_profile(user_id):
    return _state.get_profile(user_id) or scoring.new_profile()


def _put_profile(user_id, profile):
    _state.put_profile(user_id, profile)


def _ip_fanout(ip, user_id, now, window):
    """Distinct accounts seen from this IP in the current window."""
    return _state.ip_accounts(ip, int(now // window), user_id, int(now + 2 * window))


def _event_from_body(b, now):
    ts = int(now)  # server time only: a client-supplied "ts" is ignored
    return {
        "user_id": str(b["user_id"]), "ts": ts, "ip": str(b["ip"]),
        "asn": str(b.get("asn", "unknown")), "country": str(b.get("country", "unknown")),
        "city": str(b.get("city", "unknown")),
        "lat": float(b["lat"]) if b.get("lat") is not None else None,
        "lon": float(b["lon"]) if b.get("lon") is not None else None,
        "device_type": str(b.get("device_type", "unknown")), "os": str(b.get("os", "unknown")),
        "browser": str(b.get("browser", "unknown")),
        "hour_bin": str((ts % 86400) // 14400),
    }


def _lockout_cfg(cfg):
    c = cfg["context"]
    return int(c.get("lockout_failures", 5)), int(c.get("lockout_s", 300))


def _retry_after(prof, now):
    return max(0, int(prof.get("locked_until", 0) - now))


def lock_status(user_id):
    """{"locked": bool, "retry_after_s": int} for an account, using server time."""
    retry = _retry_after(_get_profile(str(user_id)), time.time())
    return {"locked": retry > 0, "retry_after_s": retry}


def login_risk(b):
    t0 = time.time()
    cfg, g = _load_model()
    now = time.time()
    ev = _event_from_body(b, now)
    prof = _get_profile(ev["user_id"])
    event_id = str(uuid.uuid4())

    retry = _retry_after(prof, now)
    if retry > 0:  # locked after too many failed passwords: no scoring, no learning
        _state.put_event(event_id, {
            "user_id": ev["user_id"], "ts": ev["ts"], "decision": "BLOCK", "score": "0",
            "reasons": json.dumps(["account_locked"]), "event": json.dumps(ev)}, int(now + 30 * 86400))
        print(json.dumps({"type": "decision", "user_id": ev["user_id"], "decision": "BLOCK",
                          "reasons": ["account_locked"]}))
        return {
            "event_id": event_id, "decision": "BLOCK", "risk": 100.0, "score": None,
            "thresholds": cfg["thresholds"], "history_logins": prof["n"],
            "reasons": ["account_locked"], "retry_after_s": retry,
            "signals": {"features": {}, "context": {}},
            "server_ms": round(1000 * (time.time() - t0), 1),
            "cold_start_model_load_ms": _model.get("load_ms"),
        }

    window = cfg["context"]["ip_fanout_window_s"]
    fanout = _ip_fanout(ev["ip"], ev["user_id"], ev["ts"], window)
    fails = [t for t in prof.get("fails", []) if t >= ev["ts"] - cfg["context"]["failed_window_s"]]
    score, detail = scoring.risk_score(ev, prof, g, fanout, len(fails), cfg)
    decision = scoring.decide(score, cfg["thresholds"])
    decision, reasons = scoring.apply_rules(decision, ev, prof, detail["context"])

    if decision == "ALLOW":
        prof["fails"] = []
        prof.pop("locked_until", None)
        scoring.update_profile(prof, ev, cfg)
        _put_profile(ev["user_id"], prof)
    _state.put_event(event_id, {
        "user_id": ev["user_id"], "ts": ev["ts"], "decision": decision,
        "score": str(round(score, 4)), "reasons": json.dumps(reasons),
        "event": json.dumps(ev)}, int(now + 30 * 86400))
    out = {
        "event_id": event_id, "decision": decision,
        "risk": scoring.risk_percent(score, cfg["thresholds"]),
        "score": round(score, 3), "thresholds": cfg["thresholds"],
        "history_logins": prof["n"], "reasons": reasons,
        "signals": {"features": detail["features"], "context": detail["context"]},
        "server_ms": round(1000 * (time.time() - t0), 1),
        "cold_start_model_load_ms": _model.get("load_ms"),
    }
    print(json.dumps({"type": "decision", "user_id": ev["user_id"], "decision": decision,
                      "reasons": reasons, "score": out["score"],
                      "server_ms": out["server_ms"]}))  # -> CloudWatch
    return out


def login_failed(b):
    cfg, _ = _load_model()
    user_id = str(b["user_id"])
    prof = _get_profile(user_id)
    now = int(time.time())  # server time only
    retry = _retry_after(prof, now)
    if retry > 0:
        return {"recorded": False, "locked": True, "retry_after_s": retry}
    max_fails, lock_s = _lockout_cfg(cfg)
    keep = now - cfg["context"]["failed_window_s"]
    prof["fails"] = [t for t in prof.get("fails", []) if t >= keep] + [now]
    recent = len(prof["fails"])
    locked = recent >= max_fails
    if locked:
        prof["locked_until"] = now + lock_s
        prof["fails"] = []
    else:
        prof.pop("locked_until", None)
    _put_profile(user_id, prof)
    if b.get("ip"):
        _ip_fanout(str(b["ip"]), user_id, now, cfg["context"]["ip_fanout_window_s"])
    return {"recorded": True, "recent_failures": recent, "locked": locked,
            "retry_after_s": lock_s if locked else 0}


def mfa_verified(b):
    cfg, _ = _load_model()
    item = _state.get_event(str(b["event_id"]))
    if not item or item["decision"] != "STEP_UP":
        return {"updated": False, "reason": "no pending step-up for this event"}
    ev = json.loads(item["event"])
    prof = _get_profile(ev["user_id"])
    prof["fails"] = []
    scoring.update_profile(prof, ev, cfg)
    _put_profile(ev["user_id"], prof)
    item.pop("event_id")
    _state.put_event(str(b["event_id"]), dict(item, decision="STEP_UP_PASSED"),
                     int(time.time() + 30 * 86400))
    return {"updated": True, "history_logins": prof["n"]}


def lambda_handler(event, context):
    route = event.get("routeKey", "")
    if route in ("", "$default") and "rawPath" in event:  # Lambda Function URL
        route = f"{event['requestContext']['http']['method']} {event['rawPath']}"
    try:
        if route.startswith("GET /health"):
            _load_model()
            return _resp(200, {"ok": True, "model_load_ms": _model.get("load_ms")})
        body = json.loads(event.get("body") or "{}")
        # Accounts of the login site ("site:...") are only reachable through /site (password + e-mailed code):
        # the public API must not lock them, add events for them or mark their step-up as passed.
        if route in ("POST /login-risk", "POST /login-failed") and str(body.get("user_id", "")).startswith("site:"):
            return _resp(403, {"error": "site accounts are handled by /site"})
        if route == "POST /mfa-verified":
            item = _state.get_event(str(body["event_id"]))
            if item and str(json.loads(item.get("event") or "{}").get("user_id", "")).startswith("site:"):
                return _resp(403, {"error": "site accounts are handled by /site"})
        if route == "POST /login-risk":
            return _resp(200, login_risk(body))
        if route == "POST /login-failed":
            return _resp(200, login_failed(body))
        if route == "POST /mfa-verified":
            return _resp(200, mfa_verified(body))
        return _resp(404, {"error": f"unknown route {route}"})
    except KeyError as e:
        return _resp(400, {"error": f"missing field {e}"})
