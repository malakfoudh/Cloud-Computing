"""Show Auto Scaling under load: send logins for some minutes and record the number of servers.

Usage: python infra/scale_test.py --minutes 8 --clients 10
Writes results/autoscaling.json (requests, errors and servers for every 15 seconds).
"""
import argparse
import http.client
import json
import os
import sys
import threading
import time
from urllib.parse import urlparse

import boto3
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def logins(bucket, n=2000):
    """Logins of many users from the test split, without the users of the demo page."""
    from rba import io_utils
    text = open(os.path.join(ROOT, "demo", "scenarios.js")).read()
    demo = {s["body"]["user_id"] for s in json.loads(text.split("=", 1)[1].strip().rstrip(";"))}
    df = io_utils.read_csv(f"s3://{bucket}/processed/events.csv.gz",
                           dtype={"asn": str, "hour_bin": str, "user_id": str})
    df = df[(df.split == "test") & (df.success == 1) & ~df.user_id.isin(demo)].sample(n=n, random_state=11)
    cols = ["user_id", "ip", "asn", "country", "city", "lat", "lon", "device_type", "os", "browser"]
    return [json.dumps({k: (None if pd.isna(v) else v) for k, v in r.items()}) for r in df[cols].to_dict("records")]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=8)
    ap.add_argument("--clients", type=int, default=10)
    a = ap.parse_args()
    os.environ.setdefault("AWS_PROFILE", "rba")  # created by: aws login --profile rba
    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    os.environ.setdefault("AWS_DEFAULT_REGION", out["region"])
    bodies = logins(out["bucket"])
    host = urlparse(out["api_url"]).netloc
    asg = boto3.Session(region_name=out["region"]).client("autoscaling")
    lock, count = threading.Lock(), {"ok": 0, "errors": 0, "by_server": {}}
    end = time.time() + 60 * a.minutes

    def client(n):
        conn = http.client.HTTPConnection(host, timeout=15)
        while time.time() < end:
            body = bodies[n % len(bodies)]
            n += a.clients
            try:
                conn.request("POST", "/login-risk", body, {"Content-Type": "application/json"})
                r = conn.getresponse()
                data = json.loads(r.read())
                ok, server = r.status == 200, data.get("served_by", "?")
            except (OSError, ValueError, http.client.HTTPException):
                conn.close()
                ok, server = False, None
            with lock:
                count["ok" if ok else "errors"] += 1
                if ok:
                    count["by_server"][server] = count["by_server"].get(server, 0) + 1

    threads = [threading.Thread(target=client, args=(n,), daemon=True) for n in range(a.clients)]
    for t in threads:
        t.start()
    rows, t0 = [], time.time()
    while True:
        g = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[out["web_group"]])["AutoScalingGroups"][0]
        rows.append({"second": round(time.time() - t0), "requests": count["ok"], "errors": count["errors"],
                     "desired": g["DesiredCapacity"],
                     "in_service": sum(i["LifecycleState"] == "InService" for i in g["Instances"])})
        print(json.dumps(rows[-1]), flush=True)
        if time.time() >= end:
            break
        time.sleep(min(15, max(0.1, end - time.time())))
    for t in threads:
        t.join(20)
    acts = asg.describe_scaling_activities(AutoScalingGroupName=out["web_group"], MaxRecords=10)["Activities"]
    result = {"clients": a.clients, "minutes": a.minutes, "timeline": rows, "total": count,
              "activities": [{"time": x["StartTime"].isoformat(), "what": x["Description"], "status": x["StatusCode"]}
                             for x in acts]}
    with open(os.path.join(ROOT, "results", "autoscaling.json"), "w") as f:
        json.dump(result, f, indent=2)
    print("saved -> results/autoscaling.json")


if __name__ == "__main__":
    main()
