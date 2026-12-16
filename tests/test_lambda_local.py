"""Offline test of the Lambda handler with in-memory fakes for S3 and DynamoDB.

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


def check_flow(backend):
    h, tables, profiles = load_handler(backend)
    uid, prof = max(profiles.items(), key=lambda kv: kv[1]["n"])
    h._put_profile(uid, prof)
    # a habitual login: most frequent value of every feature + last location
    top = {f: max(v, key=v.get) for f, v in prof["counts"].items()}
    last = prof["last"]
    normal = {"user_id": uid, "ip": top["ip"], "asn": top["asn"], "country": top["country"],
              "device_type": top["device_type"], "os": top["os"], "browser": top["browser"],
              "lat": last["lat"], "lon": last["lon"], "ts": last["ts"] + 86400 + 3600 * int(top["hour_bin"]) * 4 - (last["ts"] + 86400) % 86400}
    code, r = call(h, "POST /login-risk", normal)
    assert code == 200, r
    print("habitual login ->", r["decision"], r["risk"], r["score"])
    assert r["decision"] == "ALLOW"

    # takeover attempt: new country, IP, ASN, headless browser, 1 hour later
    attack = dict(normal, ip="203.0.113.9", asn="64999", country="BR", browser="Headless Chrome 131",
                  os="Linux", device_type="desktop", lat=-23.55, lon=-46.63, ts=normal["ts"] + 3600)
    for _ in range(3):
        call(h, "POST /login-failed", {"user_id": uid, "ip": attack["ip"], "ts": attack["ts"] - 60})
    code, r = call(h, "POST /login-risk", attack)
    print("attack login   ->", r["decision"], r["risk"], r["score"], r["signals"]["context"])
    assert r["decision"] in ("STEP_UP", "BLOCK")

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


if __name__ == "__main__":
    test_dynamodb()
    test_s3()
    print("OK")
