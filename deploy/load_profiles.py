"""Load the behaviour profiles learned by the batch job into the live state store.

Reads s3://BUCKET/model/profiles.json (written by the EC2 pipeline) and
writes one item per user into DynamoDB (or S3, see aws_setup.py), which the
Lambda risk engine reads on every login.

Usage:
    python deploy/load_profiles.py
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import boto3
from botocore.config import Config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    sess = boto3.Session(region_name=out["region"])
    body = sess.client("s3").get_object(Bucket=out["bucket"], Key="model/profiles.json")["Body"].read()
    profiles = json.loads(body)
    t = time.time()
    now = int(time.time())
    for prof in profiles.values():
        prof["fails"] = []
    if out.get("backend") == "s3":
        where = f"s3://{out['bucket']}/state/profiles/"
        s3 = sess.client("s3", config=Config(max_pool_connections=32))

        def put(item):
            s3.put_object(Bucket=out["bucket"], Key=f"state/profiles/{quote(item[0], safe='')}.json",
                          Body=json.dumps(item[1]).encode(), ContentType="application/json")

        with ThreadPoolExecutor(32) as ex:
            list(ex.map(put, profiles.items()))
    else:
        where = "rba-user-profiles"
        with sess.resource("dynamodb").Table(where).batch_writer(overwrite_by_pkeys=["user_id"]) as bw:
            for uid, prof in profiles.items():
                bw.put_item(Item={"user_id": uid, "profile": json.dumps(prof), "updated": now})
    print(f"loaded {len(profiles):,} user profiles into {where} in {time.time() - t:.1f}s")


if __name__ == "__main__":
    main()
