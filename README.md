# Risk-Adaptive Authentication for Zero-Trust Cloud Access (CS489 Phase 2)

Every login is scored for risk from **time, device, network/location and the
user's past behaviour**. Stronger verification (MFA) is required **only when
risk is high**, and clear takeovers are blocked. The system runs on **AWS**:

| Layer | AWS service | What it does |
|---|---|---|
| Storage | **S3** | raw and processed datasets, results, model artefacts, code bundle |
| Batch compute | **EC2** (t3.medium on AWS Academy, t3.large elsewhere; Amazon Linux 2023) | preprocessing, streaming evaluation, model training, experiments |
| Real-time API | **API Gateway (HTTP API)** to **Lambda** | `POST /login-risk` returns ALLOW / STEP_UP / BLOCK |
| State | **DynamoDB** | per-user behaviour profiles, per-IP sliding windows, audit log |
| Ops / security | **CloudWatch Logs**, **IAM** | decision logs and metrics; LabRole or a least-privilege role |

![architecture](docs/architecture.png)

## Methods

* **Baseline (static rules):** challenge if the country or the device (browser family + OS) was never seen for the account.
* **Proposed (learned risk model):**
  1. **UBA terms** (in the style of Freeman et al., NDSS'16): for each feature (IP, ASN, country, browser, OS, device type, hour of day), `log p(value) / p(value | user)` with Bayesian smoothing.
  2. **Zero-trust context:** impossible travel (km/h since the last verified login), IP fan-out (accounts per IP per hour), recent failed passwords, account dormancy.
  3. A **monotone logistic regression** (all weights ≥ 0) combines them into one risk score. It is trained on the warm-up period only.
  4. **Three decision tiers:** ALLOW, then STEP_UP (MFA), then BLOCK. Thresholds are chosen on the validation split only.

The scoring code (`rba/scoring.py`) is pure Python and **is the same file** used
by the EC2 experiments and the Lambda function.

## Repository layout

```
rba/              core package
  generate_data.py  synthetic login telemetry (Wiefling-style schema, 3 attack types)
  preprocess.py     cleaning, dedup, feature derivation, temporal split (also maps the Kaggle RBA dataset)
  scoring.py        UBA + context + learned model + decision tiers (shared with Lambda)
  engine.py         chronological stream replay (score first, learn after verification)
  experiments.py    baseline vs proposed, ablation, per-attack, scaling
  plots.py          report figures
  pipeline.py       end-to-end job (runs on EC2)
lambda_fn/handler.py  real-time risk API
deploy/           aws_setup.py · launch_ec2_job.py · load_profiles.py · load_test.py · teardown.py
demo/             index.html (live demo page) · make_scenarios.py
docs/             architecture diagram, demo script
report/           build_report.py -> CS489_Phase2_Report.docx (fills the course template)
tests/            offline test of the Lambda handler
```

## Run it

### 0. Local setup (one time)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

### 1. Local dry run (no AWS, about 30 s)
```bash
.venv/bin/python -m rba.pipeline --local --scaling
```
```bash
.venv/bin/python tests/test_lambda_local.py
```

### 2. AWS credentials
In the AWS Academy Learner Lab, click **Start Lab**, then **AWS Details**, then **Show** for the AWS CLI credentials. Paste them into `~/.aws/credentials` (as `[default]`). They expire every few hours, so refresh them when calls fail with `ExpiredToken`. **Never commit them.**

On a personal AWS account, create an IAM user with an access key and store it in the same file. `aws_setup.py` detects the account type: it uses `LabRole` in Learner Lab and creates two least-privilege roles elsewhere. Delete the access key after grading.

To see which services the account allows (read-only, creates nothing):
```bash
.venv/bin/python deploy/check_access.py
```

### 3. Provision AWS resources (S3, Lambda, and DynamoDB + API Gateway where allowed)
The AWS Academy Cloud Foundations **Sandbox** does not allow creating DynamoDB tables. There the script keeps the live state in S3 (`state/`) and gives the Lambda its own HTTPS Function URL; the decision logic is identical.
```bash
.venv/bin/python deploy/aws_setup.py --region us-east-1
```

### 4. Run the experiments on EC2 (about 5 min incl. boot; the instance terminates itself)
```bash
.venv/bin/python deploy/launch_ec2_job.py --wait
```
Results land in `s3://<bucket>/results/<run-id>/` and are downloaded to `results/`.

### 5. Load the learned profiles, then measure the live API
```bash
.venv/bin/python deploy/load_profiles.py
```
```bash
.venv/bin/python -m deploy.load_test --requests 300 --levels 1 5 10 20
```

### 6. Figures and report (fills the course template with the cloud results)
```bash
.venv/bin/python -m rba.plots && .venv/bin/python report/build_report.py
```

### 7. Live demo
```bash
.venv/bin/python demo/make_scenarios.py && open demo/index.html
```
Paste `api_url` from `deploy/outputs.json` and pick a scenario. See `docs/demo_script.md`.

### 8. Clean up after grading
```bash
.venv/bin/python deploy/teardown.py
```

## Using the real RBA dataset (optional)
The public login dataset of Wiefling et al. (Kaggle "rba-dataset", 33M logins) uses the same schema. Download it to S3, then run:
```bash
python -m rba.preprocess --source kaggle-rba --raw s3://<bucket>/raw/rba-dataset.csv --out s3://<bucket>/processed-kaggle/
```
It has no coordinates, so impossible travel is disabled. It contains very few takeover labels, so sample users before running the experiments.

## Reproducibility
The seed is 42 for data, model and sampling. Library versions are pinned in `requirements-job.txt`. Every run writes `environment` (EC2 instance type, region, instance id, library versions) into `results/metrics.json`, so reported numbers state where they were produced.
