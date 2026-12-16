# Live demo script (about 8 min) – CS489 Phase 2

Every team member presents one part and must be able to explain it (see Table V of the report).

## Before the session (about 30 min earlier)
1. AWS Academy Sandbox: **Start Lab**, then copy fresh credentials into `~/.aws/credentials`.
2. `python deploy/prepare_demo.py` (rebuilds everything the demo needs; wait for **DEMO IS READY**).
3. Open browser tabs for: S3 bucket, EC2 instances, Lambda `rba-risk-engine`, the S3 `state/` folder (or DynamoDB tables and API Gateway `rba-risk-api` outside the Sandbox), CloudWatch log group `/aws/lambda/rba-risk-engine`.
4. `open demo/index.html` (the API address is already filled in). Click **Habitual login** once to warm Lambda.

## Flow
| # | Who | Show | Say |
|---|---|---|---|
| 1 | Malak | S3: `raw/`, `processed/`, `results/<run-id>/` | Data generated and preprocessed **on EC2**, stored in S3 (Table I). |
| 2 | Mohamed | Architecture slide, then IAM role and encryption settings | Batch path vs. real-time path; lab-provided roles; no keys in code. |
| 3 | Mohamed | `python deploy/launch_ec2_job.py --wait` (start it at the beginning; takes about 5 min), then the EC2 console showing `rba-experiment-runner` running | Same code, executed on the cloud; the instance terminates itself. |
| 4 | Malak | Demo page: **Habitual login**, then ALLOW | Signals are negative (habitual), so risk is low and there is no MFA prompt. |
| 4 | Malak | **Travelling user**, then STEP_UP; click **User passed MFA** | Known device, new country: verify, don't block. Profile learns after MFA. |
| 4 | Malak | **Account takeover**, then BLOCK | Datacenter IP, new country, headless browser, 3 failed passwords. |
| 2 | Mohamed | Audit records in S3 `state/events/` (or DynamoDB `rba-auth-events`), CloudWatch log lines `{"type": "decision"...}` | Audit trail of every decision; old data expires automatically. |
| 3 | Mohamed | `python deploy/load_test.py --requests 100 --levels 1 10` | Live latency and throughput; Lambda scales out automatically. |
| 5 | Omar | Results slides: Table III, Fig. 3 (ROC), Fig. 4, seeds | Baseline vs. proposed; honest trade-offs and limitations. |

## If something fails
* `ExpiredToken`: credentials expired, so paste new ones from the Sandbox.
* API returns 500: check the CloudWatch logs (usually `model/config.json` is missing; run `deploy/prepare_demo.py`).
* No internet: show the `results/` files and `tests/test_lambda_local.py` (the same handler runs offline).
