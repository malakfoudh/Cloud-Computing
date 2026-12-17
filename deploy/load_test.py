"""Measure the live risk API (load balancer -> EC2 web servers -> DynamoDB) under load.

Replays real login contexts from the test split against POST /login-risk at
increasing concurrency and records end-to-end latency percentiles, the
compute time reported by the web server, throughput and errors.

Usage:
    python deploy/load_test.py --requests 300 --levels 1 5 10 20
Writes results/api_latency.json (picked up by rba.plots and the report).
"""
import argparse
import json
import os
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        return 1000 * (time.perf_counter() - t), data, None
    except Exception as e:  # noqa: BLE001 - count every failure
        return 1000 * (time.perf_counter() - t), None, str(e)


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p / 100 * len(xs)))]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--requests", type=int, default=300, help="requests per concurrency level")
    ap.add_argument("--levels", type=int, nargs="+", default=[1, 5, 10, 20])
    ap.add_argument("--processed", default=None, help="events.csv.gz (default: s3 processed)")
    ap.add_argument("--url", default=None, help="base address to test (default: api_url, the load balancer); "
                    "e.g. the CloudFront https address, the path real users take")
    a = ap.parse_args()
    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    if out.get("account_type") == "vpc":  # built by infra/stack.py
        os.environ.setdefault("AWS_PROFILE", "rba")
        os.environ.setdefault("AWS_DEFAULT_REGION", out["region"])
    base = (a.url or out["api_url"]).rstrip("/")
    url = base + "/login-risk"
    src = a.processed or f"s3://{out['bucket']}/processed/events.csv.gz"
    from rba import io_utils
    df = io_utils.read_csv(src, dtype={"asn": str, "hour_bin": str, "user_id": str})
    df = df[(df.split == "test") & (df.success == 1)].sample(
        n=a.requests * len(a.levels), random_state=7)
    cols = ["user_id", "ip", "asn", "country", "city", "lat", "lon", "device_type", "os", "browser"]
    bodies = [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in df[cols].to_dict("records")]
    for b in bodies:
        b["user_id"] = str(b["user_id"])

    post(url, bodies[0])  # warm-up (cold start excluded from the measurement)
    levels, i = [], 0
    for c in a.levels:
        batch = bodies[i:i + a.requests]
        i += a.requests
        t = time.perf_counter()
        with ThreadPoolExecutor(max_workers=c) as ex:
            res = []
            for r in ex.map(lambda b: post(url, b), batch):
                res.append(r)
                if len(res) % 50 == 0:
                    print(f"  {c} client(s): {len(res)}/{len(batch)} logins", flush=True)
        wall = time.perf_counter() - t
        ok = [r for r in res if r[2] is None]
        lat = [r[0] for r in ok]
        srv = [r[1]["server_ms"] for r in ok]
        dec = {}
        for r in ok:
            dec[r[1]["decision"]] = dec.get(r[1]["decision"], 0) + 1
        row = {"concurrency": c, "requests": len(batch), "errors": len(batch) - len(ok),
               "p50_ms": round(pct(lat, 50), 1), "p95_ms": round(pct(lat, 95), 1),
               "p99_ms": round(pct(lat, 99), 1), "mean_ms": round(statistics.mean(lat), 1),
               "server_p50_ms": round(pct(srv, 50), 1),
               "throughput_rps": round(len(ok) / wall, 1), "decisions": dec}
        levels.append(row)
        print(json.dumps(row), flush=True)
    result = {"api_url": base, "region": out["region"],
              "measured": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "levels": levels}
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "api_latency.json"), "w") as f:
        json.dump(result, f, indent=2)
    print("saved -> results/api_latency.json")


if __name__ == "__main__":
    main()
