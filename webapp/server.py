"""Web server of the risk engine, run on every EC2 instance behind the load balancer.

Serves the demo page and the decision API (same code as lambda_fn/handler.py and rba/scoring.py).
  GET /            demo page            GET /health         load balancer health check
  POST /login-risk, /login-failed, /mfa-verified           see handler.py
Each answer carries served_by / zone, so load balancing is visible in the demo.
"""
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import handler

HERE = os.path.dirname(os.path.abspath(__file__))
PAGES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/scenarios.js": ("scenarios.js", "text/javascript; charset=utf-8")}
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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 75  # longer than the load balancer's 60 s idle timeout

    def _send(self, code, data, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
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

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in PAGES:
            name, ctype = PAGES[path]
            with open(os.path.join(HERE, name), "rb") as f:
                self._send(200, f.read(), ctype)
        elif path == "/config.js":  # the page calls the same address it was loaded from
            self._send(200, b"window.RBA_API = window.location.origin;\n", "text/javascript")
        else:
            self._api("GET", None)

    def do_POST(self):
        n = self.headers.get("Content-Length", "0")
        if not n.isdigit() or int(n) > MAX_BODY:
            self.close_connection = True
            return self._send(413, b'{"error": "request too large"}')
        self._api("POST", self.rfile.read(int(n)).decode("utf-8", "replace"))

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
