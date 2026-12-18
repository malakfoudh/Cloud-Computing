"""Web server of the risk engine, run on every EC2 instance behind the load balancer.

Serves the demo page and the decision API (same code as lambda_fn/handler.py and rba/scoring.py).
  GET /            demo page            GET /health         load balancer health check
  POST /login-risk, /login-failed, /mfa-verified           see handler.py
  GET /site        sign-up and login demo site (HTTPS through CloudFront, so the browser may share its location)
  POST /site/signup, /site/login, /site/mfa                accounts in Cognito, step-up code by SES, see accounts.py
Each answer carries served_by / zone, so load balancing is visible in the demo.
"""
import datetime
import hmac
import ipaddress
import json
import math
import os
import re
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import accounts
import handler

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/scenarios.js": ("scenarios.js", "text/javascript; charset=utf-8"),
         "/site": ("site.html", "text/html; charset=utf-8"),
         "/site.html": ("site.html", "text/html; charset=utf-8"),
         "/site.js": ("site.js", "text/javascript; charset=utf-8")}
SITE_PAGE_HEADERS = {  # the site page asks for the location, so it gets the strictest browser settings
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(self)",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}
MAX_BODY = 16384


def instance_info():
    """Instance id and zone from the EC2 metadata service (IMDSv2)."""
    base = "http://169.254.169.254/latest/"
    try:
        req = urllib.request.Request(base + "api/token", method="PUT",
                                     headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        token = urllib.request.urlopen(req, timeout=2).read().decode()

        def get(path):
            r = urllib.request.Request(base + "meta-data/" + path, headers={"X-aws-ec2-metadata-token": token})
            return urllib.request.urlopen(r, timeout=2).read().decode()
        return {"served_by": get("instance-id"), "zone": get("placement/availability-zone")}
    except OSError:
        return {"served_by": "local", "zone": "local"}


INFO = {}

# ------------------------------------------------------------------ login demo site (/site)
UNKNOWN = "unknown"
DEVICE_TYPES = ("desktop", "mobile", "tablet")
BAD_LOGIN = "wrong username or password"


def clean(value, limit=64):
    """Text of at most `limit` printable characters without markup characters; "unknown" when empty."""
    if not isinstance(value, str):
        return UNKNOWN
    value = "".join(c for c in value if c.isprintable() and c not in "<>\"'`&").strip()[:limit]
    return value or UNKNOWN


def parse_ip(value):
    """IP address from '1.2.3.4', '1.2.3.4:5678', '2001:db8::1' or '[2001:db8::1]:5678'; None if invalid."""
    v = (value or "").strip()
    if v.startswith("["):
        host = v[1:v.find("]")] if "]" in v else ""
    elif v.count(":") == 1:
        host = v.rsplit(":", 1)[0]
    else:
        host = v
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def coordinate(value, limit):
    """float within +-limit, else None. Booleans, NaN and infinity are rejected."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) and abs(value) <= limit else None


def login_context(headers, peer, client):
    """What the risk engine is told about this login.

    From the server: ip, asn, country, city (CloudFront viewer headers) and the time (the decision service
    reads its own clock; nothing about time is taken from the request).
    From the browser: lat/lon (browser geolocation), browser, os, device type.
    """
    ip = (parse_ip(headers.get("CloudFront-Viewer-Address"))
          or parse_ip((headers.get("X-Forwarded-For") or "").split(",")[0])
          or parse_ip(peer) or UNKNOWN)
    client = client if isinstance(client, dict) else {}
    lat, lon = coordinate(client.get("lat"), 90), coordinate(client.get("lon"), 180)
    source = "browser"
    if lat is None or lon is None:
        lat, lon = coordinate(headers.get("CloudFront-Viewer-Latitude"), 90), \
            coordinate(headers.get("CloudFront-Viewer-Longitude"), 180)
        source = "network"
    if lat is None or lon is None:
        lat = lon = None
        source = "none"
    device = clean(client.get("device_type"), 16).lower()
    return {"ip": ip, "asn": clean(headers.get("CloudFront-Viewer-ASN")),
            "country": clean(headers.get("CloudFront-Viewer-Country"), 8),
            "city": clean(unquote(headers.get("CloudFront-Viewer-City") or "")),
            "lat": lat, "lon": lon, "geo_source": source,
            "browser": clean(client.get("browser")), "os": clean(client.get("os")),
            "device_type": device if device in DEVICE_TYPES else UNKNOWN}


def _log(**kw):
    print(json.dumps(dict(kw, type="site")))


def site_signup(body, headers, peer):
    username = accounts.normalize_username(body.get("username"))
    if not username:
        return 400, {"error": "username must have 3-32 characters: a-z, 0-9, _ . -"}
    email = accounts.normalize_email(body.get("email"))
    if not email:
        return 400, {"error": "enter a valid e-mail address: the step-up code is sent there"}
    problem = accounts.password_problem(body.get("password"))
    if problem:
        return 400, {"error": problem}
    try:
        accounts.signup(username, email, body["password"])
    except accounts.AccountError as e:
        return e.status, {"error": str(e)}
    _log(event="signup", user=username)
    return 201, {"ok": True, "username": username}


def site_login(body, headers, peer):
    username = accounts.normalize_username(body.get("username"))
    password = body.get("password")
    ctx = login_context(headers, peer, body.get("client"))
    uid = accounts.user_id(username) if username else None
    if uid:
        lock = handler.lock_status(uid)
        if lock.get("locked"):  # our lock is checked before Cognito, so the password is not even tried
            _log(event="login", user=username, result="locked")
            return 423, {"decision": "BLOCK", "reasons": ["account_locked"], "locked": True,
                         "retry_after_s": lock.get("retry_after_s", 0),
                         "error": "too many wrong passwords, try again later"}
    check = accounts.check_password(username, password)  # Cognito
    if check != "ok":
        failed = handler.login_failed({"user_id": uid, "ip": ctx["ip"]}) if check != "unknown" else {}
        _log(event="login", user=username, result="wrong_password" if check != "cognito_locked" else "cognito_locked")
        out = {"error": BAD_LOGIN, "locked": bool(failed.get("locked")),
               "retry_after_s": failed.get("retry_after_s", 0)}
        if check == "cognito_locked":  # Cognito's own temporary lockout: same page behaviour as ours
            out.update(error="too many wrong passwords, try again later", locked=True, cognito_locked=True,
                       retry_after_s=failed.get("retry_after_s") or 60)
        return 401, out
    r = handler.login_risk({"user_id": uid, **{k: ctx[k] for k in (
        "ip", "asn", "country", "city", "lat", "lon", "device_type", "os", "browser")}})
    out = {k: r.get(k) for k in ("decision", "event_id", "risk", "score", "thresholds", "history_logins",
                                 "signals", "server_ms")}
    out.update(username=username, reasons=r.get("reasons", []),
               context=dict(ctx, server_time=datetime.datetime.now(datetime.timezone.utc)
                            .isoformat(timespec="seconds")))
    code = 200
    if r.get("retry_after_s"):  # the account got locked between the check and the decision
        code, out["locked"], out["retry_after_s"] = 423, True, r["retry_after_s"]
    elif r["decision"] == "STEP_UP":
        try:  # the code goes to the user's e-mail (SES) and is never part of any response
            out["email_hint"] = accounts.start_mfa(username, r["event_id"], accounts.get_email(username) or "")
            out["mfa_expires_s"] = accounts.MFA_TTL_S
        except accounts.EmailNotConfigured as e:
            _log(event="login", user=username, result="email_not_sent:" + e.reason)
            out.pop("event_id", None)
            out["error"] = EMAIL_ERRORS.get(e.reason, EMAIL_ERRORS["send_failed"])
            out["email_problem"] = e.reason
            return 503, out
    _log(event="login", user=username, result=r["decision"], reasons=out["reasons"])
    return code, out


EMAIL_ERRORS = {
    "not_configured": "email sending is not set up",
    "recipient_not_verified": "we could not e-mail the code: this demo can only send to addresses verified in "
                              "Amazon SES (sandbox). Sign up with a verified address or ask the team to verify yours.",
    "send_failed": "we could not send the e-mail code, try again"}
MFA_ERRORS = {"bad_code": (401, "wrong code"), "expired": (410, "the code has expired, sign in again"),
              "too_many_attempts": (429, "too many wrong codes, sign in again"),
              "no_pending": (409, "no step-up is waiting for this sign-in")}


def site_mfa(body, headers, peer):
    username = accounts.normalize_username(body.get("username"))
    event_id, code = body.get("event_id"), body.get("code")
    if not username or not isinstance(event_id, str) or not isinstance(code, str):
        return 400, {"error": "invalid request"}
    result = accounts.check_mfa(username, event_id, code)
    if result != "ok":
        status, msg = MFA_ERRORS[result]
        _log(event="mfa", user=username, result=result)
        return status, {"error": msg, "reason": result}
    m = handler.mfa_verified({"event_id": event_id})
    _log(event="mfa", user=username, result="ok")
    return 200, {"ok": True, "decision": "ALLOW", "learned": bool(m.get("updated")),
                 "history_logins": m.get("history_logins")}


SITE_ROUTES = {"/site/signup": site_signup, "/site/login": site_login, "/site/mfa": site_mfa}



class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 75  # longer than the load balancer's 60 s idle timeout

    def _send(self, code, data, ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _api(self, method, body):
        path = self.path.split("?")[0]
        try:
            r = handler.lambda_handler({"routeKey": f"{method} {path}", "body": body}, None)
            code, out = r["statusCode"], json.loads(r["body"])
        except (ValueError, TypeError, AttributeError):
            code, out = 400, {"error": "invalid request"}
        except Exception as e:  # noqa: BLE001 - keep the server alive, details only in the log
            print(json.dumps({"type": "error", "path": path, "error": repr(e)}))
            code, out = 500, {"error": "internal error"}
        self._send(code, json.dumps(dict(out, **INFO)).encode())

    def _site_api(self, path, body):
        """POST /site/signup | /site/login | /site/mfa. Answers are never cached."""
        secret = os.environ.get("ORIGIN_SECRET", "")
        try:
            if not secret:
                code, out = 503, {"error": "site disabled: no origin secret configured"}
            elif not hmac.compare_digest(self.headers.get("X-Origin-Verify", "").encode(), secret.encode()):
                code, out = 403, {"error": "use the HTTPS site address"}  # not sent by CloudFront: headers may be forged
            else:
                code, out = self._site_call(path, body)
        except (ValueError, TypeError, AttributeError):
            code, out = 400, {"error": "invalid request"}
        except Exception as e:  # noqa: BLE001 - keep the server alive, details only in the log
            print(json.dumps({"type": "error", "path": path, "error": repr(e)}))
            code, out = 500, {"error": "internal error"}
        self._send(code, json.dumps(dict(out, **INFO)).encode(), headers={"Cache-Control": "no-store"})

    def _site_call(self, path, body):
        data = json.loads(body)
        if path not in SITE_ROUTES:
            return 404, {"error": "not found"}
        if not isinstance(data, dict):
            return 400, {"error": "invalid request"}
        return SITE_ROUTES[path](data, self.headers, self.client_address[0])

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in PAGES:
            name, ctype = PAGES[path]
            with open(os.path.join(HERE, name), "rb") as f:
                self._send(200, f.read(), ctype, SITE_PAGE_HEADERS if name.startswith("site.") else None)
        elif path.startswith("/site/"):
            self._send(404, b'{"error": "not found"}', headers={"Cache-Control": "no-store"})
        elif path == "/config.js":  # the page calls the same address it was loaded from
            self._send(200, b"window.RBA_API = window.location.origin;\n", "text/javascript")
        else:
            self._api("GET", None)

    def do_POST(self):
        n = self.headers.get("Content-Length", "0")
        if not n.isdigit() or int(n) > MAX_BODY:
            self.close_connection = True
            return self._send(413, b'{"error": "request too large"}', headers={"Cache-Control": "no-store"})
        body = self.rfile.read(int(n)).decode("utf-8", "replace")
        path = self.path.split("?")[0]
        if path.startswith("/site/"):
            self._site_api(path, body)
        else:
            self._api("POST", body)

    def log_message(self, *args):  # decisions are logged by handler.py; skip one line per request
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128


def main():
    INFO.update(instance_info())
    print(json.dumps(dict(INFO, type="server_started")))
    Server(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()


if __name__ == "__main__":
    main()
