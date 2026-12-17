# Risk-Adaptive Authentication for Zero-Trust Cloud Access (CS489 Phase 2)

Every login gets a risk score from its **time, device, network and the user's past behaviour**. Extra
verification (MFA) is asked **only when the risk is high**, and clear takeovers are blocked. The system runs on
**AWS, Region eu-north-1 (Stockholm)**, and one CloudFormation template creates it.

![architecture](docs/architecture.png)

| Part | AWS service | What it does |
|---|---|---|
| Network | **VPC** | 2 public and 2 private subnets in 2 Availability Zones, internet gateway, NAT gateway, endpoints for S3 and DynamoDB |
| Batch | **EC2** `m7i-flex.large` | prepares the data, trains, tests; terminates itself after the job |
| Live service | **EC2** `t3.micro` + **Application Load Balancer** + **Auto Scaling** | demo page and `POST /login-risk`; 2 to 4 servers |
| Storage | **S3** | raw and processed data, results, model, code |
| State | **DynamoDB** | user profiles, IP activity, decisions |
| Model publishing | **Lambda** | copies new profiles from S3 into DynamoDB |
| Monitoring | **CloudWatch**, **SNS**, **Budgets** | dashboard, logs, 3 alarms, cost alert |
| Access | **IAM** | one least-privilege role per part, one read-only user per member, no keys in the code |

## Results

| Data | Method | Takeovers caught | False challenges | F1 |
|---|---|---|---|---|
| Public RBA dataset (sample) | baseline rules | 48 of 55 (87.3%) | 40.48% | 0.002 |
| | proposed model | 49 of 55 (89.1%) | 42.53% | 0.002 |
| Generated data | baseline rules | 235 of 256 (91.8%) | 0.41% | 0.578 |
| | proposed model | 239 of 256 (93.4%) | 0.49% | 0.544 |

On the public data the methods are tied (McNemar p = 1.0). On the generated data the model is better over five
seeds (`results/significance.json`), but not significantly in the single main run. Details and limits are in the report.

## Data

* **Public:** Wiefling et al., *Login Data Set for Risk-Based Authentication*, [doi:10.5281/zenodo.6782156](https://doi.org/10.5281/zenodo.6782156), CC BY 4.0.
  Its authors synthesized it from real logins. The job downloads it, checks the MD5 sum, and keeps all 138 users with a
  takeover plus 100,000 random users (seed 42). The split is by date: Feb-May, Jun-Jul, Aug-Nov 2020.
* **Generated:** `rba/generate_data.py`, 3,000 users, 120 days, three attack types (seed 42). The live demo uses this data.

## Setup (one time)

You need Python 3.9 or newer and AWS CLI 2.32 or newer (for `aws login`).
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
Sign in with temporary credentials. No access key is created or stored in the project.
```bash
aws login --profile rba --region eu-north-1
```
The scripts use the profile `rba`. An AWS project on the Free plan allows only its own Region; use `--region` for another one.

Test without AWS:
```bash
.venv/bin/python tests/test_web_server.py
```

## Run everything on AWS

1. Create the network, storage, roles, users and alarms (no servers yet). Confirm the e-mail that AWS sends.
```bash
.venv/bin/python infra/stack.py up --email you@example.com
```
2. Generated data: run the experiments on EC2 (about 6 minutes), download the results, publish the model.
```bash
.venv/bin/python infra/stack.py train
```
3. Public data: download it to S3 and cut the sample (about 7 minutes).
```bash
.venv/bin/python deploy/launch_ec2_job.py --fetch-real --wait
```
4. Public data: run the experiments on EC2.
```bash
.venv/bin/python deploy/launch_ec2_job.py --real --wait
```
5. Start the two web servers. The command prints the demo address.
```bash
.venv/bin/python infra/stack.py live
```

## Which command makes which result

| Report | Command | File |
|---|---|---|
| Tables I, III, IV and Figs. 2, 4, 5 (generated) | step 2 | `results/metrics.json`, `results/seed_summary.json` |
| Tables I, III, IV and Figs. 2, 3 (public) | steps 3 and 4 | `results/real_data/` |
| Test over five seeds | `.venv/bin/python -m rba.significance` | `results/significance.json` |
| Fig. 6, response time | `.venv/bin/python -m deploy.load_test --requests 300 --levels 1 5 10 20` | `results/lambda_latency.json` (old file name; it measures the EC2 service) |
| Fig. 7, scaling | `.venv/bin/python infra/scale_test.py` | `results/autoscaling.json` |
| Fig. 1 | `.venv/bin/python docs/make_architecture.py` | `docs/architecture.png` |
| All charts | `.venv/bin/python -m rba.plots` | `results/figures/` |
| The report | `.venv/bin/python report/build_report.py` | `report/CS489_Phase2_Report.docx` |

The seed is 42 everywhere and library versions are pinned in `requirements-job.txt`. Every `metrics.json` records the
EC2 instance, Region, AMI and library versions of its run. Times change a little between runs; detection results do not.

## Cost and clean-up

With two web servers the system costs about $0.11 per hour, mostly for the load balancer and the NAT gateway.
See what is running, or stop only the web servers:
```bash
.venv/bin/python infra/stack.py status
```
```bash
.venv/bin/python infra/stack.py pause
```
Delete everything after grading, including the data in S3:
```bash
.venv/bin/python infra/stack.py down
```

## Folders

```
infra/      template.yaml (CloudFormation), stack.py (create, run, delete), scale_test.py
rba/        fetch_real, generate_data, preprocess, scoring, engine, experiments, significance, plots, pipeline
webapp/     server.py, the live service on the web servers
lambda_fn/  handler.py, the decision logic used by the web servers
deploy/     launch_ec2_job.py (EC2 jobs), load_test.py; the other files belong to an earlier version
demo/       the demo page
results/    results of the AWS runs
docs/       architecture picture, console screenshots, demo script
report/     build_report.py and the report
tests/      tests that need no AWS
```
