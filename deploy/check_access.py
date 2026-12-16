"""Check which AWS services this account can use, before deploying anything.

Read-only: it only lists or describes things, and the EC2 test is a DryRun
(AWS checks the permission but launches nothing). Nothing is created or changed.

Usage: python deploy/check_access.py
"""
import boto3
from botocore.exceptions import BotoCoreError, ClientError

from launch_ec2_job import latest_al2023

REGION = "us-east-1"


def main():
    s = boto3.Session(region_name=REGION)
    try:
        s.client("sts").get_caller_identity()
    except (BotoCoreError, ClientError) as e:
        print(f"Credentials do not work: {e}\nPaste fresh ones into ~/.aws/credentials and try again.")
        return
    print("Credentials OK\n")

    def ec2_dry_run():
        try:
            s.client("ec2").run_instances(
                DryRun=True, ImageId=latest_al2023(s.client("ssm")), InstanceType="t3.medium",
                MinCount=1, MaxCount=1, IamInstanceProfile={"Name": "LabInstanceProfile"},
                MetadataOptions={"HttpTokens": "required"},
                BlockDeviceMappings=[{"DeviceName": "/dev/xvda", "Ebs": {
                    "VolumeSize": 16, "VolumeType": "gp2", "Encrypted": True}}])
        except ClientError as e:
            if e.response["Error"]["Code"] != "DryRunOperation":  # this code means "allowed"
                raise

    checks = [
        ("IAM LabRole", lambda: s.client("iam").get_role(RoleName="LabRole")),
        ("S3", lambda: s.client("s3").list_buckets()),
        ("EC2 t3.medium (dry run)", ec2_dry_run),
        ("Lambda", lambda: s.client("lambda").list_functions()),
        ("CloudWatch Logs", lambda: s.client("logs").describe_log_groups(limit=1)),
        ("DynamoDB", lambda: s.client("dynamodb").list_tables()),
        ("API Gateway", lambda: s.client("apigatewayv2").get_apis()),
    ]
    blocked = []
    for name, fn in checks:
        try:
            fn()
            print(f"  OK       {name}")
        except (BotoCoreError, ClientError) as e:
            code = e.response["Error"]["Code"] if isinstance(e, ClientError) else type(e).__name__
            print(f"  BLOCKED  {name}  ({code})")
            blocked.append(name)
    print("\nNote: OK means the service answers; creating things in it may still be refused.")
    print("Blocked: " + ", ".join(blocked) if blocked else "Every service answered.")


if __name__ == "__main__":
    main()
