"""Provision the AWS resources of the prototype (idempotent, boto3 only).

Creates:
  S3 bucket              rba-zt-<account>-<region>  (encrypted, private)
  DynamoDB tables        rba-user-profiles, rba-ip-activity, rba-auth-events
  Lambda function        rba-risk-engine (python3.12)
  API Gateway HTTP API   rba-risk-api  (routes -> Lambda)
                         (AWS Academy Sandbox, where DynamoDB tables cannot be created:
                         state is kept in S3 and the Lambda gets a Function URL)
  IAM roles              rba-lambda-role, rba-ec2-role (personal accounts only;
                         in AWS Academy the provided LabRole is used)
and uploads the code bundle used by the EC2 experiment job.

Credentials come from the standard AWS chain (env vars or ~/.aws/credentials,
e.g. the AWS Academy Learner Lab "AWS Details" block). Never commit them.

Usage:
    python deploy/aws_setup.py --region us-east-1
"""
import argparse
import io
import json
import os
import sys
import time
import zipfile

import boto3
from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FN = "rba-risk-engine"
API = "rba-risk-api"
LAMBDA_ROLE = "rba-lambda-role"
EC2_ROLE = "rba-ec2-role"  # also the instance profile name
POLICY = "rba-least-privilege"
LOGS_POLICY = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
TABLES = {
    "rba-user-profiles": ([("user_id", "S", "HASH")], None),
    "rba-ip-activity": ([("ip", "S", "HASH"), ("window", "N", "RANGE")], "expires"),
    "rba-auth-events": ([("event_id", "S", "HASH")], "expires"),
}
ROUTES = ["POST /login-risk", "POST /login-failed", "POST /mfa-verified", "GET /health"]
OUT = os.path.join(ROOT, "deploy", "outputs.json")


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


def lambda_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(ROOT, "lambda_fn", "handler.py"), "handler.py")
        z.write(os.path.join(ROOT, "rba", "scoring.py"), "scoring.py")  # same scorer as offline
    return buf.getvalue()


def ensure_bucket(s3, bucket, region):
    try:
        s3.head_bucket(Bucket=bucket)
        print(f"bucket exists: {bucket}")
    except ClientError:
        kw = {} if region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": region}}
        s3.create_bucket(Bucket=bucket, **kw)
        print(f"created bucket: {bucket}")
    s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True,
        "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})


def ensure_tables(ddb):
    for name, (keys, ttl) in TABLES.items():
        try:
            ddb.describe_table(TableName=name)
            print(f"table exists: {name}")
        except ddb.exceptions.ResourceNotFoundException:
            ddb.create_table(
                TableName=name, BillingMode="PAY_PER_REQUEST",
                AttributeDefinitions=[{"AttributeName": k, "AttributeType": t} for k, t, _ in keys],
                KeySchema=[{"AttributeName": k, "KeyType": kt} for k, _, kt in keys],
                SSESpecification={"Enabled": True})
            ddb.get_waiter("table_exists").wait(TableName=name)
            print(f"created table: {name}")
        if ttl:
            try:
                ddb.update_time_to_live(TableName=name, TimeToLiveSpecification={
                    "Enabled": True, "AttributeName": ttl})
            except ClientError as e:
                if "already enabled" not in str(e):
                    raise


def choose_backend(ddb):
    """DynamoDB if the account may create tables, else S3 (AWS Academy Sandbox)."""
    try:
        ensure_tables(ddb)
        return "dynamodb"
    except ClientError as e:
        if e.response["Error"]["Code"] != "AccessDeniedException":
            raise
    print("this account cannot create DynamoDB tables: keeping live state in S3 instead")
    return "s3"


def ensure_lifecycle(s3, bucket):
    """S3 counterpart of DynamoDB TTL: expire IP markers after 1 day and audit events after 30."""
    try:
        s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": [
            {"ID": "expire-ip-windows", "Status": "Enabled", "Filter": {"Prefix": "state/ip/"},
             "Expiration": {"Days": 1}},
            {"ID": "expire-audit-events", "Status": "Enabled", "Filter": {"Prefix": "state/events/"},
             "Expiration": {"Days": 30}}]})
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] != "AccessDenied":
            raise
        print("note: lifecycle rules are not allowed here, so old state is not deleted automatically")
        return False


def is_missing(e):
    return e.response["Error"]["Code"] == "NoSuchEntity"


def create_role(iam, name, service, policy):
    """Create the role if needed; always (re)write its inline least-privilege policy."""
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sts:AssumeRole",
             "Principal": {"Service": service}}]}
    try:
        arn = iam.get_role(RoleName=name)["Role"]["Arn"]
        print(f"role exists: {name}")
    except ClientError as e:
        if not is_missing(e):
            raise
        arn = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
        print(f"created role: {name}")
    iam.put_role_policy(RoleName=name, PolicyName=POLICY, PolicyDocument=json.dumps(
        {"Version": "2012-10-17", "Statement": policy}))
    return arn


def ensure_roles(iam, role_name, bucket, account, region):
    """Return (lambda role arn, EC2 instance profile name, account type).

    AWS Academy Learner Lab: reuse LabRole / LabInstanceProfile (roles cannot be created there).
    Any other account: create one least-privilege role for Lambda and one for EC2.
    """
    if role_name:
        return iam.get_role(RoleName=role_name)["Role"]["Arn"], "LabInstanceProfile", "custom"
    try:
        arn = iam.get_role(RoleName="LabRole")["Role"]["Arn"]
        print("AWS Academy Learner Lab detected: using LabRole and LabInstanceProfile")
        return arn, "LabInstanceProfile", "academy"
    except ClientError as e:
        if not is_missing(e):
            raise
    print("personal AWS account detected: creating least-privilege roles")
    tables = [f"arn:aws:dynamodb:{region}:{account}:table/{t}" for t in TABLES]
    arn = create_role(iam, LAMBDA_ROLE, "lambda.amazonaws.com", [
        {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{bucket}/model/*"},
        {"Effect": "Allow", "Action": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"],
         "Resource": tables}])
    iam.attach_role_policy(RoleName=LAMBDA_ROLE, PolicyArn=LOGS_POLICY)
    create_role(iam, EC2_ROLE, "ec2.amazonaws.com", [
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": f"arn:aws:s3:::{bucket}/*"},
        {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": f"arn:aws:s3:::{bucket}"}])
    try:
        prof = iam.get_instance_profile(InstanceProfileName=EC2_ROLE)["InstanceProfile"]
    except ClientError as e:
        if not is_missing(e):
            raise
        prof = iam.create_instance_profile(InstanceProfileName=EC2_ROLE)["InstanceProfile"]
        print(f"created instance profile: {EC2_ROLE}")
    if not prof["Roles"]:
        iam.add_role_to_instance_profile(InstanceProfileName=EC2_ROLE, RoleName=EC2_ROLE)
    time.sleep(10)  # IAM propagation
    return arn, EC2_ROLE, "personal"


def ensure_lambda(lam, role_arn, bucket, backend):
    env = {"Variables": {"MODEL_BUCKET": bucket, "STATE_BACKEND": backend}}
    code = lambda_zip()
    try:
        lam.get_function(FunctionName=FN)
        lam.update_function_code(FunctionName=FN, ZipFile=code)
        lam.get_waiter("function_updated_v2").wait(FunctionName=FN)
        lam.update_function_configuration(FunctionName=FN, Environment=env, MemorySize=512, Timeout=10)
        print(f"updated lambda: {FN}")
    except lam.exceptions.ResourceNotFoundException:
        for attempt in range(6):
            try:
                lam.create_function(FunctionName=FN, Runtime="python3.12", Role=role_arn,
                                    Handler="handler.lambda_handler", Code={"ZipFile": code},
                                    MemorySize=512, Timeout=10, Environment=env,
                                    Description="Risk-adaptive authentication decision engine")
                break
            except ClientError as e:
                if "role" in str(e).lower() and attempt < 5:
                    time.sleep(5)
                    continue
                raise
        print(f"created lambda: {FN}")
    lam.get_waiter("function_active_v2").wait(FunctionName=FN)
    return lam.get_function(FunctionName=FN)["Configuration"]["FunctionArn"]


def ensure_function_url(lam):
    """Public HTTPS address of the Lambda itself (used when API Gateway is not available)."""
    cors = {"AllowOrigins": ["*"], "AllowMethods": ["GET", "POST"], "AllowHeaders": ["content-type"]}
    try:
        url = lam.create_function_url_config(FunctionName=FN, AuthType="NONE", Cors=cors)["FunctionUrl"]
        print(f"created function url: {url}")
    except lam.exceptions.ResourceConflictException:
        url = lam.get_function_url_config(FunctionName=FN)["FunctionUrl"]
        print(f"function url exists: {url}")
    for sid, kw in [
        ("public-url", {"Action": "lambda:InvokeFunctionUrl", "FunctionUrlAuthType": "NONE"}),
        ("public-url-invoke", {"Action": "lambda:InvokeFunction", "InvokedViaFunctionUrl": True}),
    ]:
        try:
            lam.add_permission(FunctionName=FN, StatementId=sid, Principal="*", **kw)
        except lam.exceptions.ResourceConflictException:
            pass  # already granted
    return url.rstrip("/")


def ensure_api(apigw, lam, fn_arn, region, account):
    apis = [a for a in apigw.get_apis()["Items"] if a["Name"] == API]
    if apis:
        api = apis[0]
        print(f"api exists: {api['ApiEndpoint']}")
        return api["ApiEndpoint"], api["ApiId"]
    api = apigw.create_api(Name=API, ProtocolType="HTTP", CorsConfiguration={
        "AllowOrigins": ["*"], "AllowMethods": ["GET", "POST", "OPTIONS"], "AllowHeaders": ["content-type"]})
    integ = apigw.create_integration(ApiId=api["ApiId"], IntegrationType="AWS_PROXY",
                                     IntegrationUri=fn_arn, PayloadFormatVersion="2.0")
    for r in ROUTES:
        apigw.create_route(ApiId=api["ApiId"], RouteKey=r, Target=f"integrations/{integ['IntegrationId']}")
    apigw.create_stage(ApiId=api["ApiId"], StageName="$default", AutoDeploy=True)
    lam.add_permission(FunctionName=FN, StatementId=f"apigw-{api['ApiId']}", Action="lambda:InvokeFunction",
                       Principal="apigateway.amazonaws.com",
                       SourceArn=f"arn:aws:execute-api:{region}:{account}:{api['ApiId']}/*/*")
    print(f"created api: {api['ApiEndpoint']}")
    return api["ApiEndpoint"], api["ApiId"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--bucket", help="default: rba-zt-<account>-<region>")
    ap.add_argument("--role", help="existing Lambda role name (default: LabRole if present, else a new role)")
    a = ap.parse_args()

    sess = boto3.Session(region_name=a.region)
    account = sess.client("sts").get_caller_identity()["Account"]
    bucket = a.bucket or f"rba-zt-{account}-{a.region}"
    s3 = sess.client("s3")

    ensure_bucket(s3, bucket, a.region)
    s3.put_object(Bucket=bucket, Key="code/rba_code.zip", Body=code_bundle())
    print(f"uploaded code bundle -> s3://{bucket}/code/rba_code.zip")
    backend = choose_backend(sess.client("dynamodb"))
    lifecycle = ensure_lifecycle(s3, bucket) if backend == "s3" else False
    role_arn, profile, acct_type = ensure_roles(sess.client("iam"), a.role, bucket, account, a.region)
    fn_arn = ensure_lambda(sess.client("lambda"), role_arn, bucket, backend)
    if backend == "s3":
        url, api_id = ensure_function_url(sess.client("lambda")), None
    else:
        url, api_id = ensure_api(sess.client("apigatewayv2"), sess.client("lambda"), fn_arn, a.region, account)

    out = {"region": a.region, "account": account, "bucket": bucket, "lambda": FN,
           "lambda_arn": fn_arn, "role_arn": role_arn, "instance_profile": profile, "account_type": acct_type,
           "api_id": api_id, "api_url": url,
           "backend": backend, "lifecycle": lifecycle,
           "tables": list(TABLES) if backend == "dynamodb" else []}
    with open(OUT, "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))
    print(f"\nsaved -> {OUT}\nNext: python deploy/launch_ec2_job.py --wait")


if __name__ == "__main__":
    sys.exit(main())
