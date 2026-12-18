"""Offline test of the Lambda handler with in-memory fakes for S3 and DynamoDB.

The handler uses server time only, so tests drive a fake clock (patched `time` in the handler).

Run: python -m pytest -q tests   (or: python tests/test_lambda_local.py)
"""
import json
import os
import sys
import types

from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "lambda_fn"), os.path.join(ROOT, "rba"), ROOT]


class FakeTable:
    def __init__(self):
        self.items = {}

    def _k(self, key):
        return tuple(sorted(key.items()))

    def get_item(self, Key):
        it = self.items.get(self._k(Key))
        return {"Item": it} if it else {}

    def put_item(self, Item):
        k = "event_id" if "event_id" in Item else "user_id"  # partition key
        key = {k: Item[k]}
        self.items[self._k(key)] = dict(Item)

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues, ReturnValues=None):
        it = self.items.setdefault(self._k(Key), dict(Key))
        if "ADD accounts" in UpdateExpression:
            it.setdefault("accounts", set()).update(ExpressionAttributeValues[":u"])
            return {"Attributes": {"accounts": it["accounts"]}}
        it["decision"] = ExpressionAttributeValues[":d"]
        return {}


def load_handler(backend="dynamodb"):
    model_dir = os.path.join(ROOT, "results", "model")
    blobs = {k: open(os.path.join(model_dir, k.split("/")[1]), "rb").read()
             for k in ("model/config.json", "model/global_stats.json")}
    tables = {}

    class S3:
        def get_object(self, Bucket, Key):
            import io
            if Key not in blobs:
                raise ClientError({"Error": {"Code": "NoSuchKey", "Message": Key}}, "GetObject")
            return {"Body": io.BytesIO(blobs[Key])}

        def put_object(self, Bucket, Key, Body, ContentType=None):
            blobs[Key] = Body

        def list_objects_v2(self, Bucket, Prefix):
            return {"KeyCount": sum(k.startswith(Prefix) for k in blobs)}

    class DDB:
        def Table(self, name):
            return tables.setdefault(name, FakeTable())

    fake = types.SimpleNamespace(client=lambda *_a, **_k: S3(), resource=lambda *_a, **_k: DDB())
    sys.modules["boto3"] = fake
    os.environ["MODEL_BUCKET"] = "test"
    os.environ["STATE_BACKEND"] = backend
    import importlib
    import handler
    importlib.reload(handler)
    profiles = json.load(open(os.path.join(model_dir, "profiles.json")))
    return handler, tables, profiles


def call(h, route, body):
    method, path = route.split()
    if os.environ["STATE_BACKEND"] == "s3":  # event as sent by a Lambda Function URL
        ev = {"routeKey": "$default", "rawPath": path, "requestContext": {"http": {"method": method}}}
    else:
        ev = {"routeKey": route}
    r = h.lambda_handler(dict(ev, body=json.dumps(body)), None)
    return r["statusCode"], json.loads(r["body"])


class Clock:
    """Fake server clock installed as handler.time."""

    def __init__(self, h, t=1_700_000_000):
        self.t = t
        h.time = types.SimpleNamespace(time=lambda: self.t)


def habitual(prof, uid):
    """A login that looks like the user's usual one (most frequent value of every feature)."""
    top = {f: max(v, key=v.get) for f, v in prof["counts"].items()}
    last = prof["last"]
    return {"user_id": uid, "ip": top["ip"], "asn": top["asn"], "country": top["country"],
            "device_type": top["device_type"], "os": top["os"], "browser": top["browser"],
            "lat": last["lat"], "lon": last["lon"]}, int(top["hour_bin"])


def next_habitual_ts(prof, hour_bin):
    """A time one day after the last login, inside the user's habitual 4-hour bin."""
    day = prof["last"]["ts"] + 86400
    return day - day % 86400 + 3600 * 4 * hour_bin + 1800


def setup_user(backend="dynamodb"):
    h, tables, profiles = load_handler(backend)
    uid, prof = max(profiles.items(), key=lambda kv: kv[1]["n"])
    h._put_profile(uid, prof)
    normal, hb = habitual(prof, uid)
    clock = Clock(h, next_habitual_ts(prof, hb))
    return h, clock, uid, prof, normal


def check_flow(backend):
    h, clock, uid, prof, normal = setup_user(backend)
    code, r = call(h, "POST /login-risk", normal)
    assert code == 200, r
    print("habitual login ->", r["decision"], r["risk"], r["score"], r["reasons"])
    assert r["decision"] == "ALLOW" and r["reasons"] == []

    # takeover attempt: new country, IP, ASN, headless browser, 1 hour later
    attack = dict(normal, ip="203.0.113.9", asn="64999", country="BR", browser="Headless Chrome 131",
                  os="Linux", device_type="desktop", lat=-23.55, lon=-46.63)
    clock.t += 3600 - 60
    for _ in range(3):
        code, f = call(h, "POST /login-failed", {"user_id": uid, "ip": attack["ip"]})
        assert f["recorded"] and not f["locked"] and f["retry_after_s"] == 0, f
    clock.t += 60
    code, r = call(h, "POST /login-risk", attack)
    print("attack login   ->", r["decision"], r["risk"], r["score"], r["reasons"], r["signals"]["context"])
    assert r["decision"] in ("STEP_UP", "BLOCK")
    assert "new_country" in r["reasons"]

    code, r2 = call(h, "POST /mfa-verified", {"event_id": r["event_id"]})
    print("mfa-verified   ->", r2)
    assert h._ip_fanout("198.51.100.7", "a", 1000, 3600) == 1
    assert h._ip_fanout("198.51.100.7", "b", 1000, 3600) == 2
    assert h._ip_fanout("198.51.100.7", "b", 1000, 3600) == 2
    ev = h._event_from_body(dict(normal, user_id="new-user"), 0)  # a pending step-up is learned once
    h._state.put_event("e1", {"user_id": "new-user", "ts": ev["ts"], "decision": "STEP_UP",
                              "score": "1", "event": json.dumps(ev)}, 0)
    assert call(h, "POST /mfa-verified", {"event_id": "e1"})[1] == {"updated": True, "history_logins": 1}
    assert h._get_profile("new-user")["n"] == 1
    assert not call(h, "POST /mfa-verified", {"event_id": "e1"})[1]["updated"]  # no replay
    assert not call(h, "POST /mfa-verified", {"event_id": "missing"})[1]["updated"]
    code, r3 = call(h, "GET /health", {})
    assert code == 200
    code, r4 = call(h, "POST /login-risk", {"ip": "1.2.3.4"})
    assert code == 400


def test_dynamodb():
    check_flow("dynamodb")


def test_s3():
    check_flow("s3")


def test_new_user_step_up():
    h, clock, uid, prof, normal = setup_user()
    code, r = call(h, "POST /login-risk", dict(normal, user_id="brand-new-user"))
    assert code == 200 and r["decision"] in ("STEP_UP", "BLOCK"), r
    assert "new_user" in r["reasons"]
    assert h._get_profile("brand-new-user")["n"] == 0  # nothing learned before MFA
    if r["decision"] == "STEP_UP":
        assert call(h, "POST /mfa-verified", {"event_id": r["event_id"]})[1]["updated"]
        code, r = call(h, "POST /login-risk", dict(normal, user_id="brand-new-user"))
        assert "new_user" not in r["reasons"]


def test_impossible_travel():
    h, clock, uid, prof, normal = setup_user()
    code, r = call(h, "POST /login-risk", normal)
    assert r["decision"] == "ALLOW", r
    clock.t += 300  # five minutes later, on the other side of the planet, otherwise habitual
    far = dict(normal, lat=-normal["lat"], lon=((normal["lon"] + 180 + 180) % 360) - 180)
    code, r = call(h, "POST /login-risk", far)
    assert r["decision"] in ("STEP_UP", "BLOCK"), r
    assert "impossible_travel" in r["reasons"], r["reasons"]
    assert r["signals"]["context"]["speed_kmh"] > 900


def test_new_country_with_history():
    h, clock, uid, prof, normal = setup_user()
    assert h._get_profile(uid)["n"] > 0
    code, r = call(h, "POST /login-risk", dict(normal, country="ZZ"))
    assert r["decision"] in ("STEP_UP", "BLOCK"), r
    assert "new_country" in r["reasons"] and "new_user" not in r["reasons"]


def test_body_ts_is_ignored():
    h, clock, uid, prof, normal = setup_user()
    code, r = call(h, "POST /login-risk", dict(normal, ts=5))
    assert code == 200
    assert int(h._state.get_event(r["event_id"])["ts"]) == clock.t
    assert h._event_from_body(dict(normal, ts=5), 1234)["ts"] == 1234
    call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9", "ts": 5})
    assert h._get_profile(uid)["fails"] == [clock.t]


def test_lockout_after_five_failures():
    h, clock, uid, prof, normal = setup_user()
    n0 = prof["n"]
    assert h.lock_status(uid) == {"locked": False, "retry_after_s": 0}
    for i in range(4):
        _, f = call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
        assert f == {"recorded": True, "recent_failures": i + 1, "locked": False, "retry_after_s": 0}, f
        clock.t += 10
    _, f = call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
    assert f == {"recorded": True, "recent_failures": 5, "locked": True, "retry_after_s": 300}, f
    assert h.lock_status(uid) == {"locked": True, "retry_after_s": 300}

    clock.t += 100
    _, r = call(h, "POST /login-risk", normal)  # even the habitual login is blocked while locked
    assert r["decision"] == "BLOCK" and r["reasons"] == ["account_locked"], r
    assert r["retry_after_s"] == 200
    assert h._get_profile(uid)["n"] == n0  # no learning while locked
    assert h._state.get_event(r["event_id"])["decision"] == "BLOCK"  # but audited
    _, f = call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
    assert f == {"recorded": False, "locked": True, "retry_after_s": 200}, f

    clock.t += 201  # 301 s after the lock started
    assert h.lock_status(uid) == {"locked": False, "retry_after_s": 0}
    assert h._get_profile(uid)["fails"] == []
    _, r = call(h, "POST /login-risk", normal)
    assert r["decision"] == "ALLOW" and r["reasons"] == [], r
    assert "retry_after_s" not in r


def test_failures_outside_the_window_do_not_lock():
    h, clock, uid, prof, normal = setup_user()
    for _ in range(4):
        call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
    clock.t += 3601
    _, f = call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
    assert f["recent_failures"] == 1 and not f["locked"], f


def test_rules_only_raise():
    sys.path.insert(0, os.path.join(ROOT, "rba"))
    import scoring
    dev = {"browser": "Chrome 127", "os": "Windows"}
    ev = dict(dev, country="ZZ")
    new = scoring.new_profile()
    old = {"n": 3, "counts": {"country": {"EG": 3}, "browser": {"Chrome 127": 3}, "os": {"Windows": 3}},
           "last": None, "fails": []}
    ok = {"impossible_travel": 0.0}
    eg = dict(dev, country="EG")
    assert scoring.apply_rules("BLOCK", ev, new, ok) == ("BLOCK", ["new_user"])
    assert scoring.apply_rules("BLOCK", ev, old, {"impossible_travel": 4.0}) == \
        ("BLOCK", ["impossible_travel", "new_country"])
    assert scoring.apply_rules("ALLOW", ev, old, ok) == ("STEP_UP", ["new_country"])
    assert scoring.apply_rules("ALLOW", eg, old, {"impossible_travel": 4.0}) == \
        ("STEP_UP", ["impossible_travel"])
    assert scoring.apply_rules("ALLOW", eg, old, ok) == ("ALLOW", [])
    assert scoring.apply_rules("STEP_UP", eg, old, ok) == ("STEP_UP", [])
    # new device: browser family or OS never seen; a new version of a known family is not new
    assert scoring.apply_rules("ALLOW", dict(eg, browser="Chrome 131"), old, ok) == ("ALLOW", [])
    assert scoring.apply_rules("ALLOW", dict(eg, browser="Firefox 120"), old, ok) == ("STEP_UP", ["new_device"])
    assert scoring.apply_rules("ALLOW", dict(eg, os="Linux"), old, ok) == ("STEP_UP", ["new_device"])
    assert scoring.apply_rules("BLOCK", dict(ev, browser="Firefox 120"), old, {"impossible_travel": 4.0}) == \
        ("BLOCK", ["impossible_travel", "new_country", "new_device"])
    assert scoring.apply_rules("ALLOW", dict(eg, browser="Firefox 120"), new, ok) == ("STEP_UP", ["new_user"])
    ev2 = dict(eg, browser="Firefox 120")
    assert scoring.baseline_rule(ev2, old) and scoring.is_new_device(ev2, old)


def test_new_device_with_history():
    """Known country and place, but a browser family or OS never used on the account."""
    h, clock, uid, prof, normal = setup_user()
    import scoring
    pr = h._get_profile(uid)
    fams, oses = {scoring.browser_family(b) for b in pr["counts"]["browser"]}, set(pr["counts"]["os"])
    code, r = call(h, "POST /login-risk", normal)
    assert r["decision"] == "ALLOW" and "new_device" not in r["reasons"], r

    unseen_browser = next(b for b in ("Opera 100", "Vivaldi 6", "Brave 1", "Konqueror 5") if b not in fams)
    clock.t += 60
    code, r = call(h, "POST /login-risk", dict(normal, browser=unseen_browser))
    assert r["decision"] in ("STEP_UP", "BLOCK") and "new_device" in r["reasons"], r
    assert "new_country" not in r["reasons"] and "new_user" not in r["reasons"], r

    unseen_os = next(o for o in ("Solaris", "Haiku", "Plan9") if o not in oses)
    clock.t += 60
    code, r = call(h, "POST /login-risk", dict(normal, os=unseen_os))
    assert r["decision"] in ("STEP_UP", "BLOCK") and "new_device" in r["reasons"], r


def test_new_browser_version_is_not_a_new_device():
    h, clock, uid, prof, normal = setup_user()
    import scoring
    fam = scoring.browser_family(normal["browser"])
    assert normal["browser"] != fam, normal["browser"]  # dataset browsers carry a version
    profile = h._get_profile(uid)
    newer = fam + " " + str(max(int(b.rsplit(" ", 1)[1]) for b in profile["counts"]["browser"]
                                if scoring.browser_family(b) == fam) + 4)
    assert newer not in profile["counts"]["browser"]
    code, r = call(h, "POST /login-risk", dict(normal, browser=newer))
    assert "new_device" not in r["reasons"], r
    assert scoring.apply_rules("ALLOW", dict(normal, browser=newer), profile, {"impossible_travel": 0.0}) == ("ALLOW", [])


def test_site_accounts_are_not_reachable_through_the_public_api():
    """'site:...' accounts belong to /site: the public routes answer 403 and change nothing for them."""
    for backend in ("dynamodb", "s3"):
        h, clock, uid, prof, normal = setup_user(backend)
        site = dict(normal, user_id="site:alice")
        code, r = call(h, "POST /login-risk", site)
        assert code == 403 and "error" in r, (backend, code, r)
        code, r = call(h, "POST /login-failed", {"user_id": "site:alice", "ip": "9.9.9.9"})
        assert code == 403 and "error" in r, (backend, code, r)
        assert h._get_profile("site:alice")["fails"] == [] and h._get_profile("site:alice")["n"] == 0

        # /mfa-verified: the event belongs to a site account -> 403, the step-up stays pending, nothing learned
        ev = h._event_from_body(site, clock.t)
        h._state.put_event("site-e1", {"user_id": "site:alice", "ts": ev["ts"], "decision": "STEP_UP",
                                       "score": "1", "event": json.dumps(ev)}, 0)
        code, r = call(h, "POST /mfa-verified", {"event_id": "site-e1"})
        assert code == 403 and "error" in r, (backend, code, r)
        assert h._state.get_event("site-e1")["decision"] == "STEP_UP"
        assert h._get_profile("site:alice")["n"] == 0

        # a normal user on the same routes is unaffected
        code, r = call(h, "POST /login-risk", normal)
        assert code == 200 and r["decision"] == "ALLOW", (backend, code, r)
        code, r = call(h, "POST /login-failed", {"user_id": uid, "ip": "9.9.9.9"})
        assert code == 200 and r["recorded"] is True, (backend, code, r)
        nev = h._event_from_body(dict(normal, user_id="u02485"), clock.t)
        h._state.put_event("normal-e1", {"user_id": "u02485", "ts": nev["ts"], "decision": "STEP_UP",
                                         "score": "1", "event": json.dumps(nev)}, 0)
        code, r = call(h, "POST /mfa-verified", {"event_id": "normal-e1"})
        assert code == 200 and r == {"updated": True, "history_logins": 1}, (backend, code, r)
        assert h._get_profile("u02485")["n"] == 1
        assert h._state.get_event("normal-e1")["decision"] == "STEP_UP_PASSED"


if __name__ == "__main__":
    test_dynamodb()
    test_s3()
    test_new_user_step_up()
    test_impossible_travel()
    test_new_country_with_history()
    test_new_device_with_history()
    test_new_browser_version_is_not_a_new_device()
    test_body_ts_is_ignored()
    test_lockout_after_five_failures()
    test_failures_outside_the_window_do_not_lock()
    test_rules_only_raise()
    test_site_accounts_are_not_reachable_through_the_public_api()
    print("OK")
