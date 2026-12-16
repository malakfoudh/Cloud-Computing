"""Delete every resource created by aws_setup.py (run after grading/demo).

Usage:
    python deploy/teardown.py            # asks for confirmation
    python deploy/teardown.py --yes
"""
import argparse
import json
import os

import boto3
from botocore.exceptions import ClientError

from aws_setup import EC2_ROLE, LAMBDA_ROLE, LOGS_POLICY, POLICY

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--keep-bucket", action="store_true")
    a = ap.parse_args()
    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    what = f"API {out['api_id']}, Lambda {out['lambda']}, tables {out['tables']}"
    if not a.keep_bucket:
        what += f", bucket {out['bucket']} and ALL its objects"
    if out.get("account_type") == "personal":
        what += f", IAM roles {LAMBDA_ROLE} and {EC2_ROLE}"
    if not a.yes and input(f"Delete {what}? type 'delete': ") != "delete":
        return
    s = boto3.Session(region_name=out["region"])
    for name, fn in ([("api", lambda: s.client("apigatewayv2").delete_api(ApiId=out["api_id"]))]
                     if out["api_id"] else []) + [
        ("lambda", lambda: s.client("lambda").delete_function(FunctionName=out["lambda"])),
    ] + [(t, (lambda t=t: s.client("dynamodb").delete_table(TableName=t))) for t in out["tables"]]:
        try:
            fn()
            print("deleted", name)
        except ClientError as e:
            print("skip", name, e.response["Error"]["Code"])
    if not a.keep_bucket:
        b = s.resource("s3").Bucket(out["bucket"])
        b.objects.all().delete()
        b.delete()
        print("deleted bucket", out["bucket"])
    if out.get("account_type") == "personal":  # never touch AWS Academy's LabRole
        iam = s.client("iam")
        for label, fn in [
            ("profile role", lambda: iam.remove_role_from_instance_profile(
                InstanceProfileName=EC2_ROLE, RoleName=EC2_ROLE)),
            ("instance profile", lambda: iam.delete_instance_profile(InstanceProfileName=EC2_ROLE)),
            ("ec2 role policy", lambda: iam.delete_role_policy(RoleName=EC2_ROLE, PolicyName=POLICY)),
            ("ec2 role", lambda: iam.delete_role(RoleName=EC2_ROLE)),
            ("lambda role policy", lambda: iam.delete_role_policy(RoleName=LAMBDA_ROLE, PolicyName=POLICY)),
            ("lambda logs policy", lambda: iam.detach_role_policy(RoleName=LAMBDA_ROLE, PolicyArn=LOGS_POLICY)),
            ("lambda role", lambda: iam.delete_role(RoleName=LAMBDA_ROLE)),
        ]:
            try:
                fn()
                print("deleted", label)
            except ClientError as e:
                print("skip", label, e.response["Error"]["Code"])


if __name__ == "__main__":
    main()
