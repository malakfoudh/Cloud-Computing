"""Offline test of webapp/server.py: real HTTP on this computer, in-memory fakes for AWS.

Run: python tests/test_web_server.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from email.message import Message

from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "webapp")]

import test_lambda_local as fakes  # noqa: E402


SECRET = "test-origin-secret-0123456789abcdef"


class FakeAccountsTable:
    """In-memory rba-accounts: only the few DynamoDB expressions that webapp/accounts.py uses."""

    def __init__(self):
        self.items = {}

    @staticmethod
    def _fail():
        return ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "UpdateItem")

    def get_item(self, Key):
        it = self.items.get(Key["username"])
        return {"Item": json.loads(json.dumps(it))} if it else {}

    def put_item(self, Item, ConditionExpression=None):
        if ConditionExpression == "attribute_not_exists(username)" and Item["username"] in self.items:
            raise self._fail()
        self.items[Item["username"]] = json.loads(json.dumps(Item))

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues, ConditionExpression=None):
        it, v = self.items[Key["username"]], ExpressionAttributeValues
        pend = it.get("pending_mfa")
        if UpdateExpression == "SET pending_mfa = :p":
            it["pending_mfa"] = json.loads(json.dumps(v[":p"]))
        elif UpdateExpression.startswith("SET pending_mfa.attempts"):
            if not pend or pend["event_id"] != v[":e"] or pend["attempts"] >= v[":max"]:
                raise self._fail()
            pend["attempts"] += v[":one"]
        elif UpdateExpression == "REMOVE pending_mfa":
            if not pend or pend["event_id"] != v[":e"]:
                raise self._fail()
            del it["pending_mfa"]
        else:
            raise AssertionError(UpdateExpression)


def headers_of(**kw):
    m = Message()
    for k, v in kw.items():
        m[k.replace("_", "-")] = v
    return m


def test_login_context(server):
    ctx = server.login_context
    cf = headers_of(CloudFront_Viewer_Address="203.0.113.7:5555", CloudFront_Viewer_ASN="3269",
                    CloudFront_Viewer_Country="IT", CloudFront_Viewer_City="Rome%20%28Lazio%29",
                    CloudFront_Viewer_Latitude="41.9", CloudFront_Viewer_Longitude="12.5",
                    X_Forwarded_For="198.51.100.1")
    c = ctx(cf, "10.0.0.5", {"lat": 45.0, "lon": 9.0, "browser": "Chrome 131", "os": "macOS", "device_type": "Desktop"})
    assert (c["ip"], c["asn"], c["country"], c["city"]) == ("203.0.113.7", "3269", "IT", "Rome (Lazio)")
    assert (c["lat"], c["lon"], c["geo_source"], c["device_type"]) == (45.0, 9.0, "browser", "desktop")
    # bad browser coordinates -> the network position from CloudFront; none at all -> None
    for bad in ({"lat": 91, "lon": 0}, {"lat": "x", "lon": 1}, {"lat": float("nan"), "lon": 1}, {"lat": True, "lon": 1}, {}):
        c = ctx(cf, "10.0.0.5", bad)
        assert (c["lat"], c["lon"], c["geo_source"]) == (41.9, 12.5, "network"), bad
    c = ctx(headers_of(), "10.0.0.5", {"lat": None, "lon": None})
    assert (c["lat"], c["lon"], c["geo_source"], c["country"], c["asn"], c["city"]) == (None, None, "none", "unknown", "unknown", "unknown")
    # ip sources: CloudFront IPv6 with port, then first X-Forwarded-For, then the socket
    assert ctx(headers_of(CloudFront_Viewer_Address="[2001:db8::1]:443"), "10.0.0.5", {})["ip"] == "2001:db8::1"
    assert ctx(headers_of(CloudFront_Viewer_Address="2001:db8::2"), "10.0.0.5", {})["ip"] == "2001:db8::2"
    assert ctx(headers_of(X_Forwarded_For="198.51.100.1, 10.1.1.1"), "10.0.0.5", {})["ip"] == "198.51.100.1"
    assert ctx(headers_of(X_Forwarded_For="not-an-ip"), "10.0.0.5", {})["ip"] == "10.0.0.5"
    # client text is limited and cleaned
    c = ctx(headers_of(), "10.0.0.5", {"browser": "<b>" + "x" * 200, "os": 5, "device_type": "toaster"})
    assert len(c["browser"]) <= 64 and "<" not in c["browser"] and c["os"] == "unknown" and c["device_type"] == "unknown"


def test_site(base, tables, acc, server):
    def req(path, body=None, headers=None, raw=None, secret=SECRET):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = dict(headers or {})
        if secret:  # what CloudFront adds to every request it forwards
            headers["X-Origin-Verify"] = secret
        r = urllib.request.Request(base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                code, text, hdr = resp.status, resp.read().decode(), resp.headers
        except urllib.error.HTTPError as e:
            code, text, hdr = e.code, e.read().decode(), e.headers
        try:
            return code, json.loads(text), hdr
        except ValueError:
            return code, text, hdr

    # pages and headers
    for path in ("/site", "/site.html"):
        code, text, hdr = req(path)
        assert code == 200 and "Sign up" in text and "text/html" in hdr["Content-Type"]
        assert hdr["Referrer-Policy"] == "no-referrer" and hdr["Permissions-Policy"] == "geolocation=(self)"
        assert hdr["X-Content-Type-Options"] == "nosniff"
    assert req("/site.js")[0] == 200
    assert req("/")[2].get("Referrer-Policy") is None  # the old page is unchanged

    # only CloudFront knows the origin secret: a direct call to the load balancer cannot forge the location headers
    signup = {"username": "mallory", "password": "mallory pass"}
    assert req("/site/signup", signup, secret=None)[0:2] == (403, {"error": "use the HTTPS site address", **server.INFO})
    assert req("/site/signup", signup, secret="x" * 32)[0] == 403
    assert req("/site/login", {"username": "alice", "password": "x"}, secret="")[0] == 403
    assert req("/site/mfa", {}, secret="é" * 32)[0] == 403  # not ASCII: still a clean 403
    os.environ["ORIGIN_SECRET"] = ""
    code, out, _ = req("/site/signup", signup)
    assert code == 503 and out["error"] == "site disabled: no origin secret configured"
    del os.environ["ORIGIN_SECRET"]
    assert req("/site/signup", signup)[0] == 503
    os.environ["ORIGIN_SECRET"] = SECRET
    assert req("/site")[0] == 200  # the page itself is not protected

    # sign-up
    code, out, hdr = req("/site/signup", {"username": "Alice", "password": "correct horse"})
    assert code == 201 and out["username"] == "alice" and hdr["Cache-Control"] == "no-store", out
    pw = acc.items["alice"]["pw"]
    assert pw.startswith("scrypt$16384$8$1$") and "correct horse" not in pw
    assert req("/site/signup", {"username": "alice", "password": "another pass"})[0] == 409
    assert req("/site/signup", {"username": "ALICE", "password": "another pass"})[0] == 409
    assert req("/site/signup", {"username": "ab", "password": "long enough"})[0] == 400
    assert req("/site/signup", {"username": "bad name!", "password": "long enough"})[0] == 400
    assert req("/site/signup", {"username": "carol", "password": "short"})[0] == 400
    assert req("/site/signup", raw=b"[]")[0] == 400 and req("/site/signup", raw=b"nope")[0] == 400
    assert req("/site/signup", raw=b"x" * 20000)[0] == 413
    assert req("/site/signup", {"username": "alice"})[0] == 400

    # wrong password / unknown user look the same
    code, wrong, hdr = req("/site/login", {"username": "alice", "password": "nope nope nope"})
    code2, unknown, _ = req("/site/login", {"username": "nobody", "password": "nope nope nope"})
    assert code == code2 == 401 and wrong["error"] == unknown["error"] and hdr["Cache-Control"] == "no-store"
    assert wrong["locked"] is False and not wrong.get("decision")
    assert "site:nobody" not in {k[0][1] for k in tables["rba-user-profiles"].items}  # no junk profile

    # a brand-new account: STEP_UP with a code; server data comes from CloudFront, not from the client
    cf = {"CloudFront-Viewer-Address": "203.0.113.7:5555", "CloudFront-Viewer-ASN": "3269",
          "CloudFront-Viewer-Country": "IT", "CloudFront-Viewer-City": "Rome%20%28Lazio%29",
          "CloudFront-Viewer-Latitude": "41.9", "CloudFront-Viewer-Longitude": "12.5"}
    login = {"username": "alice", "password": "correct horse",
             "ts": 1, "ip": "6.6.6.6", "country": "KP", "asn": "1", "time": "2001-01-01T00:00:00Z",
             "client": {"lat": 41.89, "lon": 12.49, "geo_source": "browser", "browser": "Chrome 131", "os": "macOS",
                        "device_type": "desktop", "ts": 1, "ip": "6.6.6.6", "country": "KP"}}
    t0 = int(time.time())
    code, r, hdr = req("/site/login", login, cf)
    assert code == 200 and r["decision"] == "STEP_UP" and hdr["Cache-Control"] == "no-store", r
    assert re.fullmatch(r"\d{6}", r["demo_code"]) and "new_user" in r["reasons"]
    c = r["context"]
    assert (c["ip"], c["asn"], c["country"], c["city"]) == ("203.0.113.7", "3269", "IT", "Rome (Lazio)"), c
    assert (c["lat"], c["lon"], c["browser"], c["os"], c["device_type"]) == (41.89, 12.49, "Chrome 131", "macOS", "desktop")
    assert t0 - 1 <= time.mktime(time.strptime(c["server_time"], "%Y-%m-%dT%H:%M:%S+00:00")) - time.timezone <= time.time() + 2
    ev = json.loads(next(v["event"] for v in tables["rba-auth-events"].items.values() if v["user_id"] == "site:alice"))
    assert ev["ip"] == "203.0.113.7" and ev["country"] == "IT" and ev["asn"] == "3269" and ev["ts"] >= t0, ev
    assert "demo_code" in r and acc.items["alice"]["pending_mfa"]["code_hash"] != r["demo_code"]

    # step-up: wrong code, wrong event, right code, no replay
    good = r["demo_code"]
    bad = f"{(int(good) + 1) % 10**6:06d}"
    assert req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": bad})[0] == 401
    assert req("/site/mfa", {"username": "alice", "event_id": "other", "code": good})[0] == 409
    code, m, hdr = req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": good})
    assert code == 200 and m["ok"] and m["learned"] and hdr["Cache-Control"] == "no-store", m
    assert "pending_mfa" not in acc.items["alice"]
    assert req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": good})[0] == 409
    assert req("/site/mfa", {"username": "alice"})[0] == 400

    # after the step-up the same sign-in is habitual: ALLOW, no code
    code, again, _ = req("/site/login", login, cf)
    assert code == 200 and again["decision"] == "ALLOW" and "demo_code" not in again, again

    # MFA: 5 tries at most, even if the 6th is right; a code expires after 5 minutes
    req("/site/signup", {"username": "dave", "password": "daves password"})
    dave = dict(login, username="dave", password="daves password")
    code, r2, _ = req("/site/login", dave, cf)
    assert code == 200 and r2["decision"] == "STEP_UP" and r2.get("demo_code"), r2
    wrong = f"{(int(r2['demo_code']) + 1) % 10**6:06d}"
    for _ in range(5):
        assert req("/site/mfa", {"username": "dave", "event_id": r2["event_id"], "code": wrong})[0] == 401
    assert req("/site/mfa", {"username": "dave", "event_id": r2["event_id"], "code": r2["demo_code"]})[0] == 429
    code, r3, _ = req("/site/login", dave, cf)  # a new sign-in opens a new step-up
    assert code == 200 and r3["decision"] == "STEP_UP" and r3["event_id"] != r2["event_id"]
    acc.items["dave"]["pending_mfa"]["expires"] = int(time.time()) - 1
    assert req("/site/mfa", {"username": "dave", "event_id": r3["event_id"], "code": r3["demo_code"]})[0] == 410

    # 5 wrong passwords in a row lock the account for 5 minutes; the password is then not even checked
    req("/site/signup", {"username": "bob", "password": "bobs password"})
    for i in range(5):
        code, f, _ = req("/site/login", {"username": "bob", "password": "wrong password"}, cf)
        assert code == 401 and f["locked"] == (i == 4), (i, f)
    assert 0 < f["retry_after_s"] <= 300
    code, lk, hdr = req("/site/login", {"username": "bob", "password": "bobs password", "client": {}}, cf)
    assert code == 423 and lk["decision"] == "BLOCK" and lk["reasons"] == ["account_locked"], lk
    assert 0 < lk["retry_after_s"] <= 300 and hdr["Cache-Control"] == "no-store"
    assert req("/site/login", {"username": "alice", "password": "correct horse", "client": {}}, cf)[0] == 200  # others are fine
    assert req("/site/nothing", {})[0] == 404 and req("/site/login")[0] == 404  # GET is not an API call


def test_server():
    os.environ["ORIGIN_SECRET"] = SECRET
    h, tables, profiles = fakes.load_handler("dynamodb")
    import accounts
    acc = accounts._table = FakeAccountsTable()
    import server
    server.INFO.update(served_by="i-test", zone="test-a")
    server.HERE = tempfile.mkdtemp()
    for f in ("index.html", "scenarios.js", "site.html", "site.js"):
        shutil.copy(os.path.join(ROOT, "demo", f), server.HERE)
    httpd = server.Server(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"

    def call(path, data=None):
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    assert call("/")[0] == 200 and "window.location.origin" in call("/config.js")[1]
    code, body = call("/health")
    assert code == 200 and json.loads(body)["served_by"] == "i-test"
    scenarios = json.loads(call("/scenarios.js")[1].split("=", 1)[1].strip().rstrip(";"))
    for s in scenarios:
        h._put_profile(s["body"]["user_id"], profiles[s["body"]["user_id"]])
    got = []
    for s in scenarios:
        code, body = call("/login-risk", json.dumps(s["body"]).encode())
        assert code == 200, body
        got.append(json.loads(body)["decision"])
    print(got)
    assert got == ["ALLOW", "STEP_UP", "STEP_UP", "BLOCK"]
    assert call("/login-risk", b"not json")[0] == 400
    assert call("/login-risk", b"[]")[0] == 400
    assert call("/login-risk", b"{}")[0] == 400
    assert call("/login-risk", b"x" * 20000)[0] == 413
    assert call("/../handler.py")[0] == 404
    test_login_context(server)
    test_site(base, tables, acc, server)
    httpd.shutdown()


if __name__ == "__main__":
    test_server()
    print("OK")
