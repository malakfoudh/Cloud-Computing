"""Offline test of webapp/server.py: real HTTP on this computer, in-memory fakes for AWS.

Run: python tests/test_web_server.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "webapp")]

import test_lambda_local as fakes  # noqa: E402


def test_server():
    h, _, profiles = fakes.load_handler("dynamodb")
    import server
    server.INFO.update(served_by="i-test", zone="test-a")
    server.HERE = tempfile.mkdtemp()
    for f in ("index.html", "scenarios.js"):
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
    httpd.shutdown()


if __name__ == "__main__":
    test_server()
    print("OK")
