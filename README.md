# Risk-Adaptive Authentication for Zero-Trust Cloud Access (CS489 Phase 2)

Every login gets a risk score from its **time, device, network and the user's past behaviour**. A learned model
(logistic regression) scores it, and four hard rules sit on top and can only raise the answer: **new user**,
**new country**, **new device** and **impossible travel** (over 900 km/h) ask for MFA. Five wrong passwords in an
hour lock the account for five minutes. MFA is asked **only when the risk is high**, and clear takeovers are
blocked. Every answer lists its reasons, and the time always comes from the server clock. The system runs on
**AWS, Region eu-north-1 (Stockholm)**, and one CloudFormation template creates it.

![architecture](docs/architecture.png)

| Part | AWS service | What it does |
|---|---|---|
| Network | **VPC** | 2 public and 2 private subnets in 2 Availability Zones, internet gateway, NAT gateway, endpoints for S3 and DynamoDB |
| Batch | **EC2** `m7i-flex.large` | prepares the data, trains, tests; terminates itself after the job |
| Live service | **EC2** `t3.micro` + **Application Load Balancer** + **Auto Scaling** | demo page, `POST /login-risk` and the login site; 2 to 4 servers |
| HTTPS | **CloudFront** | HTTPS for `/site` (browsers share their location only on HTTPS); adds the visitor's country, city and network, and a secret header `X-Origin-Verify` |
| Storage | **S3** | raw and processed data, results, model, code |
| State | **DynamoDB** | user profiles, IP activity, decisions, pending step-up codes of the login site (`rba-accounts`, hashed) |
| Accounts | **Cognito** | user pool `rba-users`: accounts and passwords of the login site (at least 8 characters); only the web servers call it |
| Step-up e-mail | **SES** | e-mails the 6-digit step-up code (sandbox: verified addresses only) |
| Model publishing | **Lambda** | copies new profiles from S3 into DynamoDB |
| Monitoring | **CloudWatch**, **SNS**, **Budgets** | dashboard, logs, 3 alarms, cost alert |
| Access | **IAM** | one least-privilege role per part, one read-only user per member, no keys in the code |

### Diagrams (draw.io)

Editable sources are in [`docs/diagrams/`](docs/diagrams/): open a `.drawio` file in VS Code with the *Draw.io Integration* extension (or at [app.diagrams.net](https://app.diagrams.net)). After editing, export the page as PNG next to it.

**Cloud architecture** ([`architecture.drawio`](docs/diagrams/architecture.drawio)): every AWS service with its place in the VPC, subnets and Availability Zones. Red numbers 1–9 are the real-time login path, blue letters A–D the offline training path.

![architecture (draw.io)](docs/diagrams/architecture.png)

**Data flow of one login, from the browser to the decision** ([`login_scoring_dfd.drawio`](docs/diagrams/login_scoring_dfd.drawio), report Fig. 2): Gane–Sarson notation. Numbered boxes are the steps (with the AWS service that runs each one in italics), D1–D7 the data stores (DynamoDB tables, Cognito, S3 model, CloudWatch Logs), and every arrow is labelled with the data it carries.

![login data flow](docs/diagrams/login_scoring_dfd.png)

The same file has a second page with the level-0 context diagram:

![login context diagram](docs/diagrams/login_scoring_context.png)

## Results

Four policies are compared on the test split of each dataset: the baseline rules, the model alone, the hard rules
alone, and the deployed policy **model + rules**. The model's step-up threshold is set on the validation split so
that it challenges about as many real logins as the baseline; the block threshold is set so that no real
validation login is blocked.

Generated data (256 takeovers and 78,116 legitimate logins in the test split):

| Method | Takeovers caught | False challenges | F1 |
|---|---|---|---|
| Baseline rules | 235 of 256 (91.8%) | 0.41% | 0.578 |
| Model only | 239 of 256 (93.4%) | 0.49% | 0.544 |
| Rules only | 237 of 256 (92.6%) | 0.95% | 0.384 |
| **Model + rules (deployed)** | 248 of 256 (96.9%) | 1.21% | 0.342 |

Public RBA dataset sample (55 takeovers and 119,325 legitimate logins in the test split):

| Method | Takeovers caught | False challenges | F1 |
|---|---|---|---|
| Baseline rules | 48 of 55 (87.3%) | 40.48% | 0.002 |
| Model only | 49 of 55 (89.1%) | 42.53% | 0.002 |
| Rules only | 48 of 55 (87.3%) | 40.48% | 0.002 |
| **Model + rules (deployed)** | 49 of 55 (89.1%) | 53.22% | 0.002 |

Each row is `main[<policy>]` in `results/metrics.json` (`TP`, `detection_rate`, `false_challenge_rate`, `f1`; 256 is
`test_counts.ato`). The policies are `"Baseline (static rules)"`, `"Proposed model only (no rules)"`, `"Rules only"` and
`"Proposed (model + rules)"`. Print the same table for both datasets from the JSON files, so it is always current:
```bash
.venv/bin/python - <<'EOF'
import json
KEYS = ["Baseline (static rules)", "Proposed model only (no rules)", "Rules only", "Proposed (model + rules)"]
for name, path in (("Generated data", "results/metrics.json"), ("Public RBA dataset (sample)", "results/real_data/metrics.json")):
    m = json.load(open(path)); n = m["test_counts"]["ato"]
    print(f"\n{name}")
    for k in KEYS:
        r = m["main"][k]
        print(f"  {k:32s} {r['TP']:4d} of {n} ({100 * r['detection_rate']:.1f}%)  "
              f"false challenges {100 * r['false_challenge_rate']:.2f}%  F1 {r['f1']:.3f}")
EOF
```

How to read it:
* Model + rules catch the most takeovers, and ask real users for MFA noticeably more often than the baseline
  (compare `false_challenge_rate` of the two rows). The gain is tested with an exact McNemar test on the same takeovers:
  `results/significance.json`, `all_seeds` pools five seeds, and `results/metrics.json`, `uncertainty.mcnemar_exact_p`
  is the single main run.
* What each rule alone flags (takeovers / legitimate logins) is in `rule_stats` of `metrics.json`. New country is
  efficient, impossible travel is expensive, and new device mostly helps against targeted attackers that copy the
  victim's country. On the generated data new user and lockout never fire (no takeover is a first login, nobody types five
  wrong passwords); on the public data they fire mostly on legitimate logins (new user: 23,617 first logins,
  lockout: 21 logins). `tests/` and the live demo show what they are for.
* On the public data there are only 55 takeovers in the test split, so read those differences with care; `results/real_data/metrics.json`
  has the same keys. Details and limits are in the report.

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
5. Set up the e-mail for the login site's step-up codes (Amazon SES, see "Login demo site" below), then start the two
   web servers. The command prints both addresses: the demo page (`http://...`, scenarios) and the login
   site (`https://.../site`, through CloudFront).
```bash
.venv/bin/python infra/stack.py ses-verify sender@example.com you@example.com   # click the link in each inbox
.venv/bin/python infra/stack.py up --ses-from sender@example.com
```
```bash
.venv/bin/python infra/stack.py live
```
6. Before every demo, put the demo users' profiles back to the trained ones. Approving MFA teaches a profile (the
   "Travelling user" learns its new country and no longer steps up). The command uploads `results/model/profiles.json`
   to S3 again, which starts the Lambda that writes the profiles into DynamoDB. Accounts made on the login site are not touched.
```bash
.venv/bin/python infra/stack.py reset-demo
```

## Which command makes which result

| Report | Command | File |
|---|---|---|
| Tables I, III, IV and Figs. 3, 5, 6 (generated) | step 2 | `results/metrics.json`, `results/seed_summary.json` |
| Tables I, III, IV and Figs. 3, 4 (public) | steps 3 and 4 | `results/real_data/` |
| Test over five seeds (model + rules against baseline) | `.venv/bin/python -m rba.significance` | `results/significance.json` |
| Rule costs and benefits | step 2 (and 4 for public data) | `rules_ablation`, `rule_stats`, `lockout` in `metrics.json` |
| Demo users back to trained state | `.venv/bin/python infra/stack.py reset-demo` | `s3://<bucket>/model/profiles.json` |
| Fig. 7, response time (through CloudFront, the path users take) | `.venv/bin/python -m deploy.load_test --requests 300 --levels 1 5 10 20 --url https://<cloudfront-domain>` | `results/api_latency.json` |
| Why new device and not new IP or ASN (design check) | `.venv/bin/python -m rba.rule_candidates --processed s3://<bucket>/processed/events.csv.gz` | `results/rule_candidates.json` |
| Fig. 8, scaling | `.venv/bin/python infra/scale_test.py` | `results/autoscaling.json` |
| Fig. 1 | `.venv/bin/python docs/make_architecture.py` | `docs/architecture.png` |
| Fig. 2, login data flow | edit in draw.io (VS Code extension), export PNG | `docs/diagrams/login_scoring_dfd.drawio`, `.png` |
| All charts | `.venv/bin/python -m rba.plots` | `results/figures/` |
| The report | `.venv/bin/python report/build_report.py` | `report/CS489_Phase2_Report.docx` |

The seed is 42 everywhere and library versions are pinned in `requirements-job.txt`. Every `metrics.json` records the
EC2 instance, Region, AMI and library versions of its run. Times change a little between runs; detection results do not.

## Login demo site

A sign-up and login page to try the system with a real account. The address is the line `site:` printed by
`.venv/bin/python infra/stack.py status` (and at the end of `live`); it ends in `/site` and uses HTTPS through a
CloudFront distribution in front of the load balancer, because browsers share their location only on HTTPS.
The site works only through that CloudFront address: the web servers reject `/site/*` calls that lack the secret
`X-Origin-Verify` header, which only CloudFront adds, so nobody can forge the location headers by calling the load balancer directly.

| Captured | Where | How |
|---|---|---|
| Latitude, longitude | your device | browser location permission; if you refuse, the approximate position of your network from CloudFront |
| Browser, system, device type | your device | `navigator.userAgentData`, or the user-agent text |
| Time | server | the decision service reads its own clock; a time sent by the page is ignored |
| IP address, network (ASN), country, city | server | `CloudFront-Viewer-*` headers; never taken from the page |

- Accounts and passwords are in an **Amazon Cognito** user pool (`rba-users`, output `UserPoolId`). Only our web servers talk to
  Cognito (`AdminInitiateAuth`, password check only; the tokens are discarded): the browser never does. Cognito's own MFA
  and threat protection are off, because our risk engine decides ALLOW / STEP_UP / BLOCK for every login. The risk engine
  sees the account as `site:<username>`. The DynamoDB table `rba-accounts` keeps only the second-factor state.
- Sign-up asks for username, **e-mail** and password. We confirm the account ourselves, so Cognito sends no confirmation e-mail.
- A new account always gets a second-factor check on its first login. Impossible travel, a new country and a new device
  (a browser family or system never used on the account; another version of the same browser does not count) also trigger it.
  The page lists the reasons.
- The second factor is a 6-digit code that the server generates and **e-mails with Amazon SES** (subject "Your sign-in code";
  valid 5 minutes, 5 tries, single use, stored only as a hash). The page says "We emailed a 6-digit code to o***@gmail.com";
  the code is never shown on the page or returned in any response. If `SesFromAddress` is empty or SES refuses to send,
  the site answers 503 "email sending is not set up". If the recipient is not verified in the SES sandbox, it answers 503
  "we could not e-mail the code: this demo can only send to addresses verified in Amazon SES (sandbox)"; any other SES failure gives
  "we could not send the e-mail code, try again". Fix: sign up with a verified address, or verify it with `ses-verify`.
- Passwords need at least 8 characters, of any kind (Cognito password policy, checked again by the server).
- The public decision API (`/login-risk`, `/login-failed`, `/mfa-verified`) refuses accounts of the login site (`site:...`, HTTP 403),
  so the e-mailed code cannot be bypassed.
- 5 wrong passwords within an hour lock the account for 5 minutes; the password is not even checked while it is locked
  (our lock is checked before Cognito; Cognito's own temporary lockout also counts as a failed password).
- **SES sandbox:** a new SES account can send only to verified addresses. Verify the sender and every address a tester signs
  up with: `.venv/bin/python infra/stack.py ses-verify ADDRESS...` (SES e-mails a link, click it), check with
  `.venv/bin/python infra/stack.py ses-status` (also shows whether the account is in the sandbox), and deploy the sender with
  `.venv/bin/python infra/stack.py up --ses-from sender@example.com` (kept on later deploys). The SES identity is not
  created by CloudFormation. The web role may send only from that address (`ses:FromAddress`).
- To try it: sign up (with an e-mail address verified in SES), log in (STEP_UP: new user), enter the code from the e-mail, log in again (ALLOW), then log in from another browser
  (new device) or fake a far-away position in the browser developer tools, Sensors (impossible travel).
  Do not use a real password: it is a demo.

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
rba/        fetch_real, generate_data, preprocess, scoring, engine, experiments, significance, plots, pipeline, rule_candidates
webapp/     server.py (live service), accounts.py (login demo site: Cognito accounts, step-up code by SES)
lambda_fn/  handler.py, the decision logic used by the web servers
deploy/     launch_ec2_job.py (EC2 jobs), load_test.py (response time)
demo/       the demo page, and the sign-up and login site (site.html, site.js)
results/    results of the AWS runs
docs/       architecture picture, console screenshots (docs/evidence, incl. cognito.png, ses.png), demo script
docs/diagrams/  editable draw.io diagrams (architecture, login-to-decision DFD) with PNG exports
report/     build_report.py and the report
tests/      tests that need no AWS
```
