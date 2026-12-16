"""Dry test of the IAM / EC2 / teardown logic: real boto3 parameter validation, no network, no AWS account.

Usage: python tests/test_deploy_fake.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "deploy"))
import boto3  # noqa: E402
import botocore.client  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

import aws_setup  # noqa: E402
import check_access  # noqa: E402
import launch_ec2_job  # noqa: E402
import teardown  # noqa: E402

for mod in (aws_setup, launch_ec2_job):
    mod.time.sleep = lambda s: None
S = {}


def reset(lab, denied=False):
    S.update(roles={"LabRole": {}} if lab else {}, profiles={}, calls=[], runs=0, denied=denied)


def err(code, op, msg="x"):
    raise ClientError({"Error": {"Code": code, "Message": msg}}, op)


def fake(self, op, kw):
    shape = self.meta.service_model.operation_model(op).input_shape
    if shape:
        report = botocore.validate.ParamValidator().validate(kw, shape)
        assert not report.has_errors(), (op, report.generate_report())
    S["calls"].append(op)
    role = lambda n: {"Role": {"Arn": f"arn:aws:iam::1:role/{n}"}}  # noqa: E731
    if op == "GetRole":
        if S["denied"]:
            err("AccessDenied", op)
        return role(kw["RoleName"]) if kw["RoleName"] in S["roles"] else err("NoSuchEntity", op)
    if op == "CreateRole":
        S["roles"][kw["RoleName"]] = {}
        return role(kw["RoleName"])
    if op == "PutRolePolicy":
        S["roles"][kw["RoleName"]]["inline"] = json.loads(kw["PolicyDocument"])
    if op == "AttachRolePolicy":
        S["roles"][kw["RoleName"]]["managed"] = kw["PolicyArn"]
    if op == "DeleteRolePolicy":
        S["roles"][kw["RoleName"]].pop("inline")
    if op == "DetachRolePolicy":
        S["roles"][kw["RoleName"]].pop("managed")
    if op == "DeleteRole":
        assert not S["roles"][kw["RoleName"]], "role still has policies"
        assert kw["RoleName"] not in sum(S["profiles"].values(), []), "role still in a profile"
        del S["roles"][kw["RoleName"]]
    n = kw.get("InstanceProfileName")
    if op in ("GetInstanceProfile", "CreateInstanceProfile"):
        if op[0] == "C":
            S["profiles"][n] = []
        elif n not in S["profiles"]:
            err("NoSuchEntity", op)
        return {"InstanceProfile": {"Roles": list(S["profiles"][n])}}
    if op == "AddRoleToInstanceProfile":
        S["profiles"][n].append(kw["RoleName"])
    if op == "RemoveRoleFromInstanceProfile":
        S["profiles"][n].remove(kw["RoleName"])
    if op == "DeleteInstanceProfile":
        assert not S["profiles"].pop(n)
    if op == "GetParameter":
        return {"Parameter": {"Value": "ami-123"}}
    if op in ("ListTables", "GetApis") and S["denied"]:
        err("AccessDeniedException", op)
    if op == "RunInstances" and kw.get("DryRun"):
        err("DryRunOperation", op)
    if op == "RunInstances":
        S["runs"] += 1
        if S["runs"] == 1:
            err("InvalidParameterValue", op, "Invalid IAM Instance Profile name")
        if kw["InstanceType"] == "t3.large":
            err("InvalidParameterCombination", op, "The specified instance type is not eligible for Free Tier.")
        S["run"] = kw
        return {"Instances": [{"InstanceId": "i-1"}]}
    return {}


def main():
    botocore.client.BaseClient._make_api_call = fake
    os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_EC2_METADATA_DISABLED="true")
    iam = boto3.client("iam", region_name="us-east-1")

    reset(lab=True)
    assert aws_setup.ensure_roles(iam, None, "b", "1", "us-east-1")[1:] == ("LabInstanceProfile", "academy")
    assert S["calls"] == ["GetRole"]  # nothing is created in Learner Lab

    reset(lab=False, denied=True)
    try:
        aws_setup.ensure_roles(iam, None, "b", "1", "us-east-1")
        raise AssertionError("AccessDenied must not be treated as 'role missing'")
    except ClientError:
        assert S["calls"] == ["GetRole"]

    reset(lab=False)
    for _ in range(2):  # second run must be idempotent
        arn, prof, kind = aws_setup.ensure_roles(iam, None, "b", "1", "us-east-1")
    assert (prof, kind) == ("rba-ec2-role", "personal") and arn.endswith("/rba-lambda-role")
    assert set(S["roles"]) == {"rba-lambda-role", "rba-ec2-role"}
    assert S["profiles"] == {"rba-ec2-role": ["rba-ec2-role"]}

    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "deploy"))
        with open(os.path.join(d, "deploy", "outputs.json"), "w") as f:
            json.dump({"region": "us-east-1", "bucket": "b", "role_arn": arn, "instance_profile": prof,
                       "account_type": kind, "api_id": "a", "lambda": "l", "tables": ["ttt"]}, f)
        launch_ec2_job.ROOT = teardown.ROOT = d
        sys.argv = ["launch"]
        launch_ec2_job.main()
        assert S["run"]["InstanceType"] == "m7i-flex.large"
        assert S["run"]["IamInstanceProfile"] == {"Name": "rba-ec2-role"}
        sys.argv = ["teardown", "--yes", "--keep-bucket"]
        teardown.main()
    assert not S["roles"] and not S["profiles"]

    reset(lab=True)
    with tempfile.TemporaryDirectory() as d:  # Academy limits: t3.medium and gp2
        os.makedirs(os.path.join(d, "deploy"))
        with open(os.path.join(d, "deploy", "outputs.json"), "w") as f:
            json.dump({"region": "us-east-1", "bucket": "b", "account_type": "academy",
                       "instance_profile": "LabInstanceProfile"}, f)
        launch_ec2_job.ROOT = d
        sys.argv = ["launch"]
        launch_ec2_job.main()
    assert S["run"]["InstanceType"] == "t3.medium"
    assert S["run"]["BlockDeviceMappings"][0]["Ebs"]["VolumeType"] == "gp2"

    reset(lab=True, denied=True)
    check_access.main()
    assert not [c for c in S["calls"] if c.startswith(("Create", "Put", "Delete", "Update"))]
    assert S["runs"] == 0  # only the dry run
    print("OK")


if __name__ == "__main__":
    main()
