# Live demo script (about 8 min) - CS489 Phase 2

Every team member presents one part and must be able to explain it (Table V of the report).

## Before the session (30 min earlier)
1. `aws login --profile rba --region eu-north-1`
2. `.venv/bin/python infra/stack.py status` shows 2 web servers and the demo address. If there are none: `.venv/bin/python infra/stack.py live`.
3. Open the demo address and try all four scenarios once.
4. Open these AWS pages (Region: Stockholm): EC2 instances, Auto Scaling group `rba-web`, VPC resource map, S3 bucket, IAM roles, CloudWatch dashboard `rba-dashboard`.

## Flow
| # | Who | Show | Say |
|---|---|---|---|
| 1 | Malak | S3: `raw/`, `processed/`, `results/` | Two datasets: a public one and our own. EC2 prepared both. |
| 2 | Mohamed | Architecture slide, then the VPC map | Two zones. Web servers are in private subnets. Only the load balancer is public. |
| 3 | Mohamed | IAM roles | Each part has its own role with only the rights it needs. No keys in the code. |
| 4 | Mohamed | Start `.venv/bin/python infra/scale_test.py` now; it needs about 6 minutes to show scaling | We send many logins; new servers will start by themselves. |
| 5 | Malak | Demo: **Habitual login**, ALLOW | Normal behaviour, so no extra step. |
| 6 | Malak | **Travelling user**, STEP_UP | Known device, new country: ask for MFA, do not block. |
| 7 | Malak | **Account takeover**, BLOCK | Strange network, browser and system, and impossible speed. The page shows which server answered. |
| 8 | Omar | Results slides | Public data: a tie (49 against 48 of 55). Generated data: a small gain. Say both honestly. |
| 9 | Mohamed | Dashboard and Auto Scaling activity | 2 servers became 4 under load. |

## If something fails
* "Expired" error: run the `aws login` command again.
* The page does not open: use `http://`, not `https://`; check `stack.py status`.
* No internet: show the screenshots in `docs/evidence/` and the report.

## After grading
`.venv/bin/python infra/stack.py down` deletes everything, so nothing costs money.
