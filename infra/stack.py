"""Build, start, pause and delete the whole AWS system (infra/template.yaml).

  python infra/stack.py up --email you@example.com   network, storage, roles, users, alarms (no servers yet)
  python infra/stack.py train                        run the experiments on EC2, download the results
  python infra/stack.py live                         start 2 web servers behind the load balancer
  python infra/stack.py status                       what is running now, and the demo address
  python infra/stack.py ses-verify ADDRESS...        ask SES to verify sender / recipient e-mail addresses
  python infra/stack.py ses-status                   SES identities, verification status, sandbox or not
  python infra/stack.py reset-demo                   put the demo users' profiles back to the trained ones
  python infra/stack.py pause                        stop the web servers (network still costs a little)
  python infra/stack.py down                         delete everything, so nothing costs money
"""
import argparse
import io
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
import zipfile

import boto3
from botocore.exceptions import ClientError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STACK = "rba"
OUT = os.path.join(ROOT, "deploy", "outputs.json")
MODEL_FILES = ("config.json", "global_stats.json", "profiles.json")  # profiles last: it triggers the Lambda
sys.path.insert(0, os.path.join(ROOT, "deploy"))


def web_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for src, name in (("webapp/server.py", "server.py"), ("lambda_fn/handler.py", "handler.py"),
                          ("rba/scoring.py", "scoring.py"), ("demo/index.html", "index.html"),
                          ("demo/scenarios.js", "scenarios.js"), ("demo/site.html", "site.html"),
                          ("demo/site.js", "site.js"), ("webapp/accounts.py", "accounts.py")):
            z.write(os.path.join(ROOT, src), name)
    return buf.getvalue()


def describe(cfn):
    try:
        return cfn.describe_stacks(StackName=STACK)["Stacks"][0]
    except ClientError as e:
        if "does not exist" in str(e):
            return None
        raise


def deploy(sess, **changes):
    """Create the stack, or update it keeping every parameter that is not changed."""
    cfn = sess.client("cloudformation")
    stack = describe(cfn)
    if stack and stack["StackStatus"] == "ROLLBACK_COMPLETE":  # a failed first try must be removed
        cfn.delete_stack(StackName=STACK)
        cfn.get_waiter("stack_delete_complete").wait(StackName=STACK)
        stack = None
    params = [{"ParameterKey": k, "ParameterValue": str(v)} for k, v in changes.items()]
    if stack:
        params += [{"ParameterKey": p["ParameterKey"], "UsePreviousValue": True}
                   for p in stack["Parameters"] if p["ParameterKey"] not in changes]
    if "OriginSecret" not in {p["ParameterKey"] for p in params}:  # first deploy with it: make one, never print it
        params.append({"ParameterKey": "OriginSecret", "ParameterValue": secrets.token_urlsafe(32)})
    with open(os.path.join(ROOT, "infra", "template.yaml")) as f:
        args = dict(StackName=STACK, TemplateBody=f.read(), Parameters=params,
                    Capabilities=["CAPABILITY_NAMED_IAM"])
    try:
        (cfn.update_stack if stack else cfn.create_stack)(**args)
    except ClientError as e:
        if "No updates are to be performed" not in str(e):
            raise
        print("nothing to change")
    else:
        print("AWS is working on it (a few minutes)...", flush=True)
        try:
            cfn.get_waiter("stack_update_complete" if stack else "stack_create_complete").wait(
                StackName=STACK, WaiterConfig={"Delay": 10, "MaxAttempts": 180})
        except Exception:
            for ev in cfn.describe_stack_events(StackName=STACK)["StackEvents"]:
                if ev["ResourceStatus"].endswith("FAILED"):
                    print("  FAILED", ev["LogicalResourceId"], "-", ev.get("ResourceStatusReason", ""))
            raise
    return save_outputs(sess)


def save_outputs(sess):
    stack = describe(sess.client("cloudformation"))
    if not stack:
        sys.exit("Nothing is set up yet. Run: python infra/stack.py up")
    o = {x["OutputKey"]: x["OutputValue"] for x in stack["Outputs"]}
    out = {"region": sess.region_name, "account": sess.client("sts").get_caller_identity()["Account"],
           "account_type": "vpc", "backend": "dynamodb", "bucket": o["BucketName"], "api_url": o["Url"],
           "instance_profile": o["BatchInstanceProfile"], "subnet": o["BatchSubnet"],
           "security_group": o["BatchSecurityGroup"], "key_name": o["KeyName"], "log_group": o["BatchLogGroup"],
           "web_group": o["WebGroupName"], "target_group": o["TargetGroupArn"], "dashboard": o["DashboardUrl"]}
    if "SiteUrl" in o:
        out["site_url"] = o["SiteUrl"]
    if "UserPoolId" in o:
        out["user_pool_id"], out["user_pool_client_id"] = o["UserPoolId"], o.get("UserPoolClientId")
    with open(OUT, "w") as f:
        json.dump(out, f, indent=2)
    return out


def upload_code(sess, out):
    from launch_ec2_job import code_bundle
    s3 = sess.client("s3")
    s3.put_object(Bucket=out["bucket"], Key="code/rba_code.zip", Body=code_bundle())
    s3.put_object(Bucket=out["bucket"], Key="code/web.zip", Body=web_zip())
    print("code uploaded to S3")


def healthy(sess, out):
    r = sess.client("elbv2").describe_target_health(TargetGroupArn=out["target_group"])
    return [t["Target"]["Id"] for t in r["TargetHealthDescriptions"] if t["TargetHealth"]["State"] == "healthy"]


def cost_alert(sess, account, email, usd=5):
    """E-mail at 50 % and 100 % of a small monthly budget, counted before free credit is subtracted."""
    to = [{"SubscriptionType": "EMAIL", "Address": email}]
    budgets = sess.client("budgets", region_name="us-east-1")  # a global service
    try:
        budgets.create_budget(
            AccountId=account,
            Budget={"BudgetName": "rba-monthly-cost", "BudgetType": "COST", "TimeUnit": "MONTHLY",
                    "BudgetLimit": {"Amount": str(usd), "Unit": "USD"}, "CostTypes": {"IncludeCredit": False}},
            NotificationsWithSubscribers=[
                {"Notification": {"NotificationType": "ACTUAL", "ComparisonOperator": "GREATER_THAN",
                                  "Threshold": t}, "Subscribers": to} for t in (50, 100)])
        print(f"cost alert created: e-mail at ${usd / 2:.2f} and ${usd}")
    except budgets.exceptions.DuplicateRecordException:
        print("cost alert exists")


def up(sess, a):
    if a.email:
        cost_alert(sess, sess.client("sts").get_caller_identity()["Account"], a.email)
    changes = {"AlertEmail": a.email} if a.email else {}
    if a.ses_from is not None:
        changes["SesFromAddress"] = a.ses_from
    out = deploy(sess, **changes)
    upload_code(sess, out)
    print("\nREADY. Next: python infra/stack.py train")


def train(sess, a):
    upload_code(sess, save_outputs(sess))
    subprocess.run([sys.executable, "-W", "ignore", os.path.join(ROOT, "deploy", "launch_ec2_job.py"), "--wait"],
                   check=True)


def live(sess, a):
    out = save_outputs(sess)
    s3 = sess.client("s3")
    if "Contents" not in s3.list_objects_v2(Bucket=out["bucket"], Prefix="model/config.json"):
        print("no model in S3 yet: uploading the one from the last EC2 run (results/model/)")
        for name in MODEL_FILES:
            s3.upload_file(os.path.join(ROOT, "results", "model", name), out["bucket"], f"model/{name}")
    subprocess.run([sys.executable, os.path.join(ROOT, "demo", "make_scenarios.py")], check=True)
    upload_code(sess, out)
    asg = sess.client("autoscaling")
    old = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[out["web_group"]])["AutoScalingGroups"][0]["Instances"]
    out = deploy(sess, WebMin=2)
    if old:  # running servers loaded the previous code and model: replace them one by one
        asg.start_instance_refresh(AutoScalingGroupName=out["web_group"],
                                   Preferences={"MinHealthyPercentage": 50, "InstanceWarmup": 60})
        print("replacing the running servers with the new version")
        while asg.describe_instance_refreshes(AutoScalingGroupName=out["web_group"], MaxRecords=1)[
                "InstanceRefreshes"][0]["Status"] in ("Pending", "InProgress"):
            time.sleep(15)
    print("waiting for 2 healthy web servers...", flush=True)
    for _ in range(60):
        if len(healthy(sess, out)) >= 2:
            break
        time.sleep(10)
    else:
        sys.exit("The servers are not healthy yet. Look at CloudWatch Logs, group /rba/web.")
    with urllib.request.urlopen(out["api_url"] + "/health", timeout=20) as r:
        json.loads(r.read())
    print(f"\nDEMO IS READY: {out['api_url']}\nDashboard: {out['dashboard']}")
    if out.get("site_url"):
        print(f"Login demo site (HTTPS): {out['site_url']}")


def reset_demo(sess, a):
    """Approving MFA teaches a profile (e.g. u02485 learns country AE, so the travelling user stops stepping up).
    Uploading profiles.json again triggers the Lambda rba-profile-loader, which overwrites those profiles."""
    out = save_outputs(sess)
    path = os.path.join(ROOT, "results", "model", "profiles.json")
    with open(path) as f:
        users = len(json.load(f))
    sess.client("s3").upload_file(path, out["bucket"], "model/profiles.json")
    print(f"uploaded results/model/profiles.json ({users} users) to s3://{out['bucket']}/model/profiles.json\n"
          "The Lambda rba-profile-loader now rewrites these profiles in DynamoDB (takes a few seconds).\n"
          "Accounts made on the login site (site:<name>) and the thresholds are not changed.")


def pause(sess, a):
    deploy(sess, WebMin=0)
    out = save_outputs(sess)
    sess.client("autoscaling").set_desired_capacity(AutoScalingGroupName=out["web_group"], DesiredCapacity=0)
    print("Web servers stopped. The NAT gateway and load balancer still cost money; use 'down' to stop all costs.")


def status(sess, a):
    out = save_outputs(sess)
    g = sess.client("autoscaling").describe_auto_scaling_groups(
        AutoScalingGroupNames=[out["web_group"]])["AutoScalingGroups"][0]
    print(f"web servers: {len(g['Instances'])} running, {len(healthy(sess, out))} healthy "
          f"(min {g['MinSize']}, max {g['MaxSize']})")
    for i in g["Instances"]:
        print("  ", i["InstanceId"], i["AvailabilityZone"], i["LifecycleState"])
    print("demo:     ", out["api_url"], "\ndashboard:", out["dashboard"])
    if out.get("site_url"):
        print("site:     ", out["site_url"])
    if out.get("user_pool_id"):
        print("user pool:", out["user_pool_id"], "(Cognito, accounts of the login site)")


def ses_verify(sess, a):
    """SES sends a verification link to each address; the owner must click it."""
    if not a.addresses:
        sys.exit("Give at least one address: python infra/stack.py ses-verify you@example.com")
    ses = sess.client("sesv2")
    for address in a.addresses:
        try:
            ses.create_email_identity(EmailIdentity=address)
            print(f"{address}: check inbox and click the link")
        except ClientError as e:
            if e.response["Error"]["Code"] == "AlreadyExistsException":
                print(f"{address}: already known to SES (see: python infra/stack.py ses-status)")
            else:
                raise
    print("In the SES sandbox the sender AND every recipient must be verified.")


def ses_status(sess, a):
    ses = sess.client("sesv2")
    acct = ses.get_account()
    print("SES account:", "production access" if acct.get("ProductionAccessEnabled") else
          "SANDBOX (only verified addresses can receive mail, 200 messages a day)")
    items = ses.list_email_identities(PageSize=100).get("EmailIdentities", [])
    for i in items:
        print(f"  {i['IdentityName']:40} {i.get('VerificationStatus', '?'):10} {i['IdentityType']}")
    if not items:
        print("  no identities yet: python infra/stack.py ses-verify ADDRESS")
    stack = describe(sess.client("cloudformation"))
    if stack:
        current = {p["ParameterKey"]: p.get("ParameterValue", "") for p in stack["Parameters"]}.get("SesFromAddress", "")
        print("sender used by the web servers (SesFromAddress):", current or "(not set: python infra/stack.py up --ses-from ADDRESS)")


def down(sess, a):
    cfn = sess.client("cloudformation")
    if not describe(cfn):
        print("Nothing is running. No cost.")
        return
    out = save_outputs(sess)
    if not a.yes and input(f"Delete everything in AWS, including bucket {out['bucket']}? Type yes: ") != "yes":
        sys.exit("cancelled")
    runs = sess.client("ec2").describe_instances(Filters=[
        {"Name": "tag:Name", "Values": ["rba-experiment-runner"]},
        {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]}])["Reservations"]
    ids = [i["InstanceId"] for r in runs for i in r["Instances"]]
    if ids:  # started outside the stack, and it would block deleting the network
        sess.client("ec2").terminate_instances(InstanceIds=ids)
        sess.client("ec2").get_waiter("instance_terminated").wait(InstanceIds=ids)
    iam = sess.resource("iam")
    for name in ("rba-malak", "rba-mohamed", "rba-omar"):  # console passwords and MFA block deleting a user
        user = iam.User(name)
        try:
            for mfa in user.mfa_devices.all():
                mfa.disassociate()
            for key in user.access_keys.all():
                key.delete()
            user.LoginProfile().delete()
        except iam.meta.client.exceptions.NoSuchEntityException:
            pass  # no password was set
    sess.resource("s3").Bucket(out["bucket"]).object_versions.delete()
    cfn.delete_stack(StackName=STACK)
    print("deleting (a few minutes)...", flush=True)
    cfn.get_waiter("stack_delete_complete").wait(StackName=STACK, WaiterConfig={"Delay": 15, "MaxAttempts": 120})
    print("Everything is deleted. Nothing costs money now.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["up", "train", "live", "status", "reset-demo", "pause", "down",
                                             "ses-verify", "ses-status"])
    ap.add_argument("addresses", nargs="*", help="ses-verify: e-mail addresses to verify")
    ap.add_argument("--email", help="address for alarms and the cost alert")
    ap.add_argument("--ses-from", dest="ses_from", default=None,
                    help="up: verified SES sender of the step-up code e-mails (kept from the last deploy if omitted)")
    ap.add_argument("--region", default="eu-north-1", help="AWS projects on the Free plan allow only their own region")
    ap.add_argument("--yes", action="store_true", help="down: do not ask")
    a = ap.parse_args()
    os.environ.setdefault("AWS_PROFILE", "rba")  # created by: aws login --profile rba
    sess = boto3.Session(region_name=a.region)
    globals()[a.command.replace("-", "_")](sess, a)


if __name__ == "__main__":
    main()
