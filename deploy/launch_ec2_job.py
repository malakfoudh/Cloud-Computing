"""Run the experiment pipeline on an EC2 worker and fetch the results.

The instance boots Amazon Linux 2023, pulls the code bundle from S3, runs
`python -m rba.pipeline` (generate -> preprocess -> experiments -> figures),
uploads results + its own log to s3://BUCKET/results/RUN_ID/ and terminates
itself (InstanceInitiatedShutdownBehavior=terminate), so no idle cost remains.

Usage:
    python deploy/launch_ec2_job.py --wait
    python deploy/launch_ec2_job.py --instance-type t3.xlarge --wait
"""
import argparse
import io
import json
import os
import time
import zipfile

import boto3
from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 2 vCPU, 8 GiB, allowed on AWS Free plan accounts
FREE_PLAN_TYPE = "m7i-flex.large"

USER_DATA = """#!/bin/bash
LOG=/var/log/rba-job.log
exec > >(tee -a $LOG) 2>&1
finish() {{ aws s3 cp $LOG s3://{bucket}/results/{run_id}/ec2_job.log; shutdown -h now; }}
trap finish EXIT
set -euxo pipefail
echo "job {run_id} start $(date -u)"
dnf install -y python3.11 python3.11-pip unzip
{logs}mkdir -p /opt/rba && cd /opt/rba
aws s3 cp s3://{bucket}/code/rba_code.zip . && unzip -o rba_code.zip
python3.11 -m venv venv
venv/bin/pip install --quiet -r requirements-job.txt
venv/bin/python -u -m {module} --bucket {bucket} --run-id {run_id} {extra}
echo "job {run_id} done $(date -u)"
"""


# streams the job log to CloudWatch Logs while it runs (only with infra/template.yaml)
CLOUDWATCH_LOGS = """dnf install -y amazon-cloudwatch-agent
cat > /root/cwagent.json <<'CW'
{{"logs": {{"logs_collected": {{"files": {{"collect_list": [
  {{"file_path": "/var/log/rba-job.log", "log_group_name": "{group}", "log_stream_name": "{run_id}"}}]}}}}}}}}
CW
/opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -s -c file:/root/cwagent.json
"""


def code_bundle():
    """Zip of the rba package + job requirements, for the EC2 worker."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d, _, files in os.walk(os.path.join(ROOT, "rba")):
            for f in files:
                if f.endswith(".py"):
                    p = os.path.join(d, f)
                    z.write(p, os.path.relpath(p, ROOT))
        z.write(os.path.join(ROOT, "requirements-job.txt"), "requirements-job.txt")
    return buf.getvalue()


def latest_al2023(ssm):
    return ssm.get_parameter(
        Name="/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64")["Parameter"]["Value"]


def download_prefix(s3, bucket, prefix, dest):
    n = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            rel = o["Key"][len(prefix):].lstrip("/")
            path = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            s3.download_file(bucket, o["Key"], path)
            n += 1
    return n


def launch(ec2, instance_type, **kw):
    """run_instances, tolerating IAM propagation delay and Free-plan instance limits."""
    for attempt in range(8):
        try:
            return ec2.run_instances(InstanceType=instance_type, **kw), instance_type
        except ClientError as e:
            msg = str(e).lower()
            if "instance profile" in msg and attempt < 7:
                print("  waiting for the IAM instance profile to become available...")
                time.sleep(8)
            elif "free tier" in msg and instance_type != FREE_PLAN_TYPE:
                print(f"  {instance_type} is not allowed on the AWS Free plan; using {FREE_PLAN_TYPE}")
                instance_type = FREE_PLAN_TYPE
            else:
                raise


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--instance-type", default=FREE_PLAN_TYPE)
    ap.add_argument("--instance-profile",
                    help="IAM instance profile with S3 access (default: the one of the CloudFormation stack)")
    ap.add_argument("--run-id", default=time.strftime("run-%Y%m%d-%H%M%S"))
    ap.add_argument("--users", type=int, default=3000)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-scaling", action="store_true")
    ap.add_argument("--ami", help="AMI id (default: latest Amazon Linux 2023 via SSM)")
    ap.add_argument("--wait", action="store_true", help="wait and download results to results/")
    ap.add_argument("--fetch-real", action="store_true",
                    help="download the public RBA dataset into S3 and cut a sample (rba.fetch_real)")
    ap.add_argument("--real", action="store_true", help="run the experiments on the public RBA dataset")
    a = ap.parse_args()

    out = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    sess = boto3.Session(region_name=out["region"])
    ec2, s3 = sess.client("ec2"), sess.client("s3")
    extra = (f"--users {a.users} --days {a.days} --seed {a.seed} --extra-seeds 1 2 3 4"
             + ("" if a.no_scaling else " --scaling"))
    logs = CLOUDWATCH_LOGS.format(group=out["log_group"], run_id=a.run_id) if out.get("log_group") else ""
    module, done_file, dest = "rba.pipeline", "pipeline_log.json", os.path.join(ROOT, "results")
    if a.real:
        extra, dest = "--real --scaling", os.path.join(dest, "real_data")
    if a.fetch_real:
        module, extra, done_file, dest = "rba.fetch_real", "", "real_data_summary.json", os.path.join(dest, "real_data")
    ud = USER_DATA.format(bucket=out["bucket"], run_id=a.run_id, extra=extra, logs=logs, module=module)
    network = {}
    if out.get("subnet"):  # own VPC: private subnet, no incoming connections
        network = {"SubnetId": out["subnet"], "SecurityGroupIds": [out["security_group"]], "KeyName": out["key_name"]}

    r, a.instance_type = launch(
        ec2, a.instance_type, ImageId=a.ami or latest_al2023(sess.client("ssm")),
        MinCount=1, MaxCount=1, UserData=ud, **network,
        IamInstanceProfile={"Name": a.instance_profile or out["instance_profile"]},
        InstanceInitiatedShutdownBehavior="terminate",
        MetadataOptions={"HttpTokens": "required", "HttpEndpoint": "enabled"},  # IMDSv2 only
        BlockDeviceMappings=[{"DeviceName": "/dev/xvda", "Ebs": {"VolumeSize": 16, "VolumeType": "gp3", "Encrypted": True}}],
        TagSpecifications=[{"ResourceType": "instance", "Tags": [
            {"Key": "Name", "Value": "rba-experiment-runner"}, {"Key": "run-id", "Value": a.run_id}]}])
    iid = r["Instances"][0]["InstanceId"]
    print(f"launched {iid} ({a.instance_type}) run-id={a.run_id}")
    print(f"results will appear in s3://{out['bucket']}/results/{a.run_id}/")
    with open(os.path.join(ROOT, "deploy", "last_run.json"), "w") as f:
        json.dump({"instance_id": iid, "run_id": a.run_id, "instance_type": a.instance_type,
                   "launched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f, indent=2)
    if not a.wait:
        return

    key = f"results/{a.run_id}/{done_file}"
    t0 = time.time()
    while True:
        time.sleep(20)
        state = ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]["State"]["Name"]
        try:
            s3.head_object(Bucket=out["bucket"], Key=key)
            done = True
        except ClientError:
            done = False
        print(f"  {int(time.time() - t0):4d}s  instance={state}  results={'ready' if done else 'pending'}")
        if done:
            break
        if state in ("shutting-down", "terminated"):
            print("instance stopped before results were written - see ec2_job.log in S3")
            download_prefix(s3, out["bucket"], f"results/{a.run_id}", os.path.join(ROOT, "results_cloud_failed"))
            return
    time.sleep(10)  # let the last uploads (log) land
    n = download_prefix(s3, out["bucket"], f"results/{a.run_id}", dest)
    print(f"downloaded {n} files -> {dest}")


if __name__ == "__main__":
    main()
