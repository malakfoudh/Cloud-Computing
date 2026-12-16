"""Rebuild the live demo in a fresh AWS Sandbox session with one command.

Creates the AWS resources, uploads the model that the EC2 run trained (kept in results/model/),
loads the user profiles, refreshes the demo page and tests one login. No experiment is re-run.

Usage: python deploy/prepare_demo.py
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

import boto3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def step(text, *cmd):
    print(f"\n=== {text} ===", flush=True)
    subprocess.run([sys.executable, "-W", "ignore", *cmd], cwd=ROOT, check=True)


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def main():
    step("1/4 Creating the AWS resources", "deploy/aws_setup.py")
    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    print("\n=== 2/4 Uploading the trained model ===", flush=True)
    s3 = boto3.Session(region_name=out["region"]).client("s3")
    for name in ("config.json", "global_stats.json", "profiles.json"):
        s3.upload_file(os.path.join(ROOT, "results", "model", name), out["bucket"], f"model/{name}")
    step("3/4 Loading the user profiles", "deploy/load_profiles.py")
    step("4/4 Refreshing the demo page", "demo/make_scenarios.py")

    text = open(os.path.join(ROOT, "demo", "scenarios.js")).read()
    first = json.loads(text.split("=", 1)[1].strip().rstrip(";"))[0]["body"]
    for attempt in range(6):  # a new address can need a few seconds
        try:
            decision = post(out["api_url"] + "/login-risk", first)["decision"]
            break
        except OSError as e:
            if attempt == 5:
                sys.exit(f"\nThe guard does not answer yet: {e}")
            time.sleep(5)
    print(f"\nTest login: {decision}")
    print("DEMO IS READY. Open demo/index.html" if decision == "ALLOW" else "Unexpected answer: expected ALLOW")


if __name__ == "__main__":
    main()
