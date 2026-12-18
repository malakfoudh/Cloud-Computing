"""Offline test of webapp/server.py: real HTTP on this computer, in-memory fakes for AWS (DynamoDB, Cognito, SES).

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
        v = ExpressionAttributeValues
        if UpdateExpression == "SET pending_mfa = :p":
            self.items.setdefault(Key["username"], {"username": Key["username"]})
        elif Key["username"] not in self.items:
            raise self._fail()
        it = self.items[Key["username"]]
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


def aws_error(code, message, op):
    return ClientError({"Error": {"Code": code, "Message": message}}, op)


class FakeCognito:
    """The few cognito-idp calls of webapp/accounts.py. Like the real pool: min 8 characters, locks after
    `lock_after` wrong passwords in a row, and hides unknown users behind NotAuthorizedException."""

    def __init__(self, lock_after=99):
        self.users, self.calls, self.lock_after = {}, [], lock_after
        self.fail_with = None  # an error code every admin_initiate_auth raises (throttling, lockout, ...)

    def sign_up(self, ClientId, Username, Password, UserAttributes):
        self.calls.append(("sign_up", Username))
        assert ClientId == "client-id"
        if Username in self.users:
            raise aws_error("UsernameExistsException", "User already exists", "SignUp")
        if len(Password) < 8 or Password == "weakweak":
            raise aws_error("InvalidPasswordException", "Password did not conform with policy: too weak", "SignUp")
        self.users[Username] = {"password": Password, "confirmed": False, "wrong": 0,
                                "attrs": {a["Name"]: a["Value"] for a in UserAttributes}}

    def admin_confirm_sign_up(self, UserPoolId, Username):
        self.calls.append(("admin_confirm_sign_up", Username))
        self.users[Username]["confirmed"] = True

    def admin_initiate_auth(self, UserPoolId, ClientId, AuthFlow, AuthParameters):
        self.calls.append(("admin_initiate_auth", AuthParameters["USERNAME"]))
        assert AuthFlow == "ADMIN_USER_PASSWORD_AUTH" and UserPoolId == "pool-id" and ClientId == "client-id"
        if self.fail_with:
            raise aws_error(self.fail_with, "injected", "AdminInitiateAuth")
        u = self.users.get(AuthParameters["USERNAME"])
        if u is None:
            raise aws_error("NotAuthorizedException", "Incorrect username or password.", "AdminInitiateAuth")
        if u["wrong"] >= self.lock_after:
            raise aws_error("NotAuthorizedException", "Password attempts exceeded", "AdminInitiateAuth")
        if u["password"] != AuthParameters["PASSWORD"]:
            u["wrong"] += 1
            raise aws_error("NotAuthorizedException", "Incorrect username or password.", "AdminInitiateAuth")
        u["wrong"] = 0
        return {"AuthenticationResult": {"AccessToken": "tokens-are-dropped"}}

    def admin_get_user(self, UserPoolId, Username):
        u = self.users.get(Username)
        if u is None:
            raise aws_error("UserNotFoundException", "User does not exist.", "AdminGetUser")
        return {"Username": Username, "UserAttributes": [{"Name": k, "Value": v} for k, v in u["attrs"].items()]}


class FakeSes:
    def __init__(self):
        self.sent, self.fail, self.unverified = [], False, set()  # unverified: recipients the SES sandbox refuses

    def send_email(self, **kw):
        if self.fail:
            raise aws_error("Throttling", "Maximum sending rate exceeded.", "SendEmail")
        bad = [a for a in kw["Destination"]["ToAddresses"] if a in self.unverified]
        if bad:
            raise aws_error("MessageRejected", "Email address is not verified. The following identities failed "
                            "the check in region EU-NORTH-1: " + ", ".join(bad), "SendEmail")
        self.sent.append(kw)

    def last_code(self):
        return re.search(r"\b(\d{6})\b", self.sent[-1]["Content"]["Simple"]["Body"]["Text"]["Data"]).group(1)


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


def test_site(base, tables, acc, server, cog, mail):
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
    signup = {"username": "mallory", "email": "mallory@example.com", "password": "mallory pass"}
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

    def no_code_in(text, code):
        assert code not in text and "demo_code" not in text and "code_hash" not in text, text

    # sign-up: Cognito keeps the account and the password, our table only the second-factor state
    code, out, hdr = req("/site/signup", {"username": "Alice", "email": "omar@gmail.com", "password": "correct horse"})
    assert code == 201 and out["username"] == "alice" and hdr["Cache-Control"] == "no-store", out
    assert cog.users["alice"]["confirmed"] and cog.users["alice"]["attrs"] == {"email": "omar@gmail.com"}
    assert "alice" not in acc.items and "pw" not in json.dumps(acc.items)  # no password hash of ours
    assert req("/site/signup", {"username": "alice", "email": "x@example.com", "password": "another pass"})[0] == 409
    assert req("/site/signup", {"username": "ALICE", "email": "x@example.com", "password": "another pass"})[0] == 409
    code, weak, _ = req("/site/signup", {"username": "eve", "email": "eve@example.com", "password": "weakweak"})
    assert code == 400 and "too weak" in weak["error"] and "eve" not in cog.users  # Cognito's own message
    assert req("/site/signup", {"username": "ab", "email": "a@example.com", "password": "long enough"})[0] == 400
    assert req("/site/signup", {"username": "bad name!", "email": "a@example.com", "password": "long enough"})[0] == 400
    assert req("/site/signup", {"username": "carol", "email": "carol@example.com", "password": "short"})[0] == 400
    assert req("/site/signup", {"username": "carol", "password": "long enough"})[0] == 400  # no e-mail
    assert req("/site/signup", {"username": "carol", "email": "not-an-email", "password": "long enough"})[0] == 400
    assert req("/site/signup", raw=b"[]")[0] == 400 and req("/site/signup", raw=b"nope")[0] == 400
    assert req("/site/signup", raw=b"x" * 20000)[0] == 413
    assert req("/site/signup", {"username": "alice"})[0] == 400
    assert "carol" not in cog.users

    # wrong password / unknown user look the same
    code, wrong, hdr = req("/site/login", {"username": "alice", "password": "nope nope nope"})
    code2, unknown, _ = req("/site/login", {"username": "nobody", "password": "nope nope nope"})
    assert code == code2 == 401 and wrong["error"] == unknown["error"] and hdr["Cache-Control"] == "no-store"
    assert wrong["locked"] is False and not wrong.get("decision")
    assert "site:nobody" not in {k[0][1] for k in tables["rba-user-profiles"].items}  # no junk profile
    assert ("admin_initiate_auth", "alice") in cog.calls  # the password is checked by Cognito

    # a brand-new account: STEP_UP; server data comes from CloudFront, not from the client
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
    assert "new_user" in r["reasons"] and r["email_hint"] == "o***@gmail.com" and r["mfa_expires_s"] == 300
    assert "omar@gmail.com" not in json.dumps(r)  # only the masked address leaves the server
    c = r["context"]
    assert (c["ip"], c["asn"], c["country"], c["city"]) == ("203.0.113.7", "3269", "IT", "Rome (Lazio)"), c
    assert (c["lat"], c["lon"], c["browser"], c["os"], c["device_type"]) == (41.89, 12.49, "Chrome 131", "macOS", "desktop")
    assert t0 - 1 <= time.mktime(time.strptime(c["server_time"], "%Y-%m-%dT%H:%M:%S+00:00")) - time.timezone <= time.time() + 2
    ev = json.loads(next(v["event"] for v in tables["rba-auth-events"].items.values() if v["user_id"] == "site:alice"))
    assert ev["ip"] == "203.0.113.7" and ev["country"] == "IT" and ev["asn"] == "3269" and ev["ts"] >= t0, ev
    # exactly one e-mail, to the account's address, from the configured sender; the code is only in the e-mail
    assert len(mail.sent) == 1, mail.sent
    m = mail.sent[0]
    assert m["Destination"] == {"ToAddresses": ["omar@gmail.com"]} and m["FromEmailAddress"] == "sender@example.com"
    assert m["Content"]["Simple"]["Subject"]["Data"] == "Your sign-in code"
    assert "expires in 5 minutes" in m["Content"]["Simple"]["Body"]["Text"]["Data"]
    good = mail.last_code()
    assert re.fullmatch(r"\d{6}", good)
    no_code_in(json.dumps(r), good)
    assert acc.items["alice"]["pending_mfa"]["code_hash"] != good

    # step-up: wrong code, wrong event, right code, no replay
    bad = f"{(int(good) + 1) % 10**6:06d}"
    assert req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": bad})[0] == 401
    assert req("/site/mfa", {"username": "alice", "event_id": "other", "code": good})[0] == 409
    code, m, hdr = req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": good})
    assert code == 200 and m["ok"] and m["learned"] and hdr["Cache-Control"] == "no-store", m
    no_code_in(json.dumps(m), good)
    assert "pending_mfa" not in acc.items["alice"]
    assert req("/site/mfa", {"username": "alice", "event_id": r["event_id"], "code": good})[0] == 409
    assert req("/site/mfa", {"username": "alice"})[0] == 400

    # after the step-up the same sign-in is habitual: ALLOW, no e-mail
    code, again, _ = req("/site/login", login, cf)
    assert code == 200 and again["decision"] == "ALLOW" and "email_hint" not in again, again
    assert len(mail.sent) == 1

    # MFA: 5 tries at most, even if the 6th is right; a code expires after 5 minutes
    req("/site/signup", {"username": "dave", "email": "dave@example.org", "password": "daves password"})
    dave = dict(login, username="dave", password="daves password")
    code, r2, _ = req("/site/login", dave, cf)
    assert code == 200 and r2["decision"] == "STEP_UP" and r2["email_hint"] == "d***@example.org", r2
    assert len(mail.sent) == 2 and mail.sent[1]["Destination"] == {"ToAddresses": ["dave@example.org"]}
    code2 = mail.last_code()
    wrong = f"{(int(code2) + 1) % 10**6:06d}"
    for _ in range(5):
        assert req("/site/mfa", {"username": "dave", "event_id": r2["event_id"], "code": wrong})[0] == 401
    assert req("/site/mfa", {"username": "dave", "event_id": r2["event_id"], "code": code2})[0] == 429
    code, r3, _ = req("/site/login", dave, cf)  # a new sign-in opens a new step-up and a new e-mail
    assert code == 200 and r3["decision"] == "STEP_UP" and r3["event_id"] != r2["event_id"] and len(mail.sent) == 3
    acc.items["dave"]["pending_mfa"]["expires"] = int(time.time()) - 1
    assert req("/site/mfa", {"username": "dave", "event_id": r3["event_id"], "code": mail.last_code()})[0] == 410

    # no SES sender configured, or SES refuses: 503, nothing leaks, no step-up stays open
    n = len(mail.sent)
    os.environ["SES_FROM"] = ""
    code, r4, _ = req("/site/login", dave, cf)
    assert code == 503 and r4["error"] == "email sending is not set up" and "event_id" not in r4, r4
    assert len(mail.sent) == n and acc.items["dave"]["pending_mfa"]["event_id"] == r3["event_id"]  # no new step-up
    os.environ["SES_FROM"] = "sender@example.com"
    assert r4["email_problem"] == "not_configured"
    # SES sandbox refuses the recipient: its own message, no code and no full address in the answer
    mail.unverified = {"dave@example.org"}
    code, r5, _ = req("/site/login", dave, cf)
    assert code == 503 and r5["email_problem"] == "recipient_not_verified" and "event_id" not in r5, r5
    assert "sandbox" in r5["error"] and "verified" in r5["error"] and "not set up" not in r5["error"], r5
    wire = json.dumps(r5)
    assert "dave@example.org" not in wire and "failed the check" not in wire and not re.search(r"\b\d{6}\b", wire), r5
    assert "pending_mfa" not in acc.items["dave"]  # the step-up opened for the failed e-mail was closed again
    assert len(mail.sent) == n
    mail.unverified = set()
    # any other SES failure: a retry message
    mail.fail = True
    code, r6, _ = req("/site/login", dave, cf)
    assert code == 503 and r6["email_problem"] == "send_failed" and "try again" in r6["error"], r6
    assert "event_id" not in r6 and "pending_mfa" not in acc.items["dave"]
    mail.fail = False
    assert req("/site/login", dave, cf)[0] == 200 and len(mail.sent) == n + 1

    # 5 wrong passwords in a row lock the account for 5 minutes; Cognito is then not even asked
    req("/site/signup", {"username": "bob", "email": "bob@example.com", "password": "bobs password"})
    for i in range(5):
        code, f, _ = req("/site/login", {"username": "bob", "password": "wrong password"}, cf)
        assert code == 401 and f["locked"] == (i == 4), (i, f)
    assert 0 < f["retry_after_s"] <= 300
    asked = len(cog.calls)
    code, lk, hdr = req("/site/login", {"username": "bob", "password": "bobs password", "client": {}}, cf)
    assert code == 423 and lk["decision"] == "BLOCK" and lk["reasons"] == ["account_locked"], lk
    assert 0 < lk["retry_after_s"] <= 300 and hdr["Cache-Control"] == "no-store"
    assert len(cog.calls) == asked  # our lock comes first
    assert req("/site/login", {"username": "alice", "password": "correct horse", "client": {}}, cf)[0] == 200  # others are fine

    # Cognito's own lockout counts as a failed password and is reported as a lock
    req("/site/signup", {"username": "erin", "email": "erin@example.com", "password": "erins password"})
    cog.users["erin"]["wrong"] = cog.lock_after = 1
    code, cl, _ = req("/site/login", {"username": "erin", "password": "erins password"}, cf)
    assert code == 401 and cl["locked"] is True and cl["cognito_locked"] is True and cl["retry_after_s"] > 0, cl
    cog.lock_after = 99
    test_check_password(acc, cog)
    test_empty_password_unknown_user(req, cf, tables, cog)
    assert req("/site/nothing", {})[0] == 404 and req("/site/login")[0] == 404  # GET is not an API call


def test_check_password(acc, cog):
    import accounts
    cog.users["frank"] = {"password": "franks password", "confirmed": True, "wrong": 0,
                          "attrs": {"email": "frank@example.com"}}
    n = len(cog.calls)
    # an empty (or non-string) password never reaches Cognito: unknown user -> "unknown", real user -> "wrong"
    for pw in ("", None, 5):
        assert accounts.check_password("nobody-here", pw) == "unknown", pw
        assert accounts.check_password("frank", pw) == "wrong", pw
    assert accounts.check_password("", "x") == "unknown"
    assert not [c for c in cog.calls[n:] if c[0] == "admin_initiate_auth"], cog.calls[n:]
    assert cog.users["frank"]["wrong"] == 0
    assert accounts.check_password("frank", "franks password") == "ok"
    assert accounts.check_password("frank", "not it") == "wrong"
    assert accounts.check_password("nobody-here", "not it") == "unknown"
    cog.users["frank"]["wrong"] = 0

    # Cognito's own lockout is a lock; API throttling is not a wrong password and is not hidden
    cog.fail_with = "TooManyFailedAttemptsException"
    assert accounts.check_password("frank", "franks password") == "cognito_locked"
    cog.fail_with = "TooManyRequestsException"
    try:
        accounts.check_password("frank", "franks password")
    except ClientError as e:
        assert e.response["Error"]["Code"] == "TooManyRequestsException"
    else:
        raise AssertionError("TooManyRequestsException must be re-raised, not turned into an answer")
    cog.fail_with = None


def test_empty_password_unknown_user(req, cf, tables, cog):
    """An empty password for an account that does not exist: 401, never locked, no risk-engine record."""
    for _ in range(7):  # more than the 5 failures that lock a real account
        code, r, _h = req("/site/login", {"username": "ghost", "password": ""}, cf)
        assert code == 401 and r["locked"] is False and not r.get("cognito_locked") and not r.get("decision"), r
        assert "retry_after_s" not in r or r["retry_after_s"] == 0, r
    assert not [k for k in tables["rba-user-profiles"].items if "site:ghost" in str(k)]
    assert not [v for v in tables["rba-auth-events"].items.values() if v["user_id"] == "site:ghost"]
    assert "ghost" not in cog.users
    assert ("admin_initiate_auth", "ghost") not in cog.calls  # not even sent to Cognito


def test_server():
    os.environ.update(ORIGIN_SECRET=SECRET, USER_POOL_ID="pool-id", USER_POOL_CLIENT_ID="client-id",
                      SES_FROM="sender@example.com")
    h, tables, profiles = fakes.load_handler("dynamodb")
    import accounts
    acc = accounts._table = FakeAccountsTable()
    cog = accounts._cognito = FakeCognito()
    mail = accounts._ses = FakeSes()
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
    test_site(base, tables, acc, server, cog, mail)
    httpd.shutdown()


if __name__ == "__main__":
    test_server()
    print("OK")
