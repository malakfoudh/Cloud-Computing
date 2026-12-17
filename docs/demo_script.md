# Live demo script (about 8 min) - CS489 Phase 2

Every team member presents one part and must be able to explain it (Table V of the report).

## Before the session (30 min earlier)
1. `aws login --profile rba --region eu-north-1`
2. `.venv/bin/python infra/stack.py status` shows 2 web servers and the demo address. If there are none: `.venv/bin/python infra/stack.py live`.
3. Open the demo address and try **Habitual login**, **Travelling user** and **Account takeover** once.
   **Do not click "User passed MFA" before the real demo.** The system learns from it, and the travelling user then gets ALLOW.
4. Open these AWS pages (Region: Stockholm): EC2 instances, Auto Scaling group `rba-web`, VPC resource map, S3 bucket, IAM roles, CloudWatch dashboard `rba-dashboard`.

## Flow
| # | Who | Show | Say |
|---|---|---|---|
| 1 | Malak | S3: `raw/`, `processed/`, `results/` | Two datasets: a public one and our own. EC2 prepared both. |
| 2 | Mohamed | Architecture slide, then the VPC map | Two zones. Web servers are in private subnets. Only the load balancer is public. |
| 3 | Mohamed | IAM roles | Each part has its own role with only the rights it needs. No keys in the code. |
| 4 | Malak | Demo: **Habitual login**, ALLOW | Normal behaviour, so no extra step. |
| 5 | Malak | **Travelling user**, STEP_UP | New network, but the usual browser and system: ask for MFA, do not block. |
| 6 | Malak | **Account takeover**, BLOCK | The network, browser and system are all new for this user. The page shows which server answered. |
| 7 | Omar | Results slides | Public data: a tie (49 against 48 of 55). Generated data: a small gain. Say both honestly. |
| 8 | Mohamed | Dashboard, and the Auto Scaling screenshot (`docs/evidence/autoscaling_activity.png`) | In our test, 2 servers became 4 under load. |

Good to know:
* Do not explain the block with the travel speed. It is worked out from the time since the last login, so it gets smaller every hour.
* Country and failed passwords are shown on the page, but they have weight 0 in the live model.
* Do not run `infra/scale_test.py` in the demo. It takes about 8 minutes and overwrites `results/autoscaling.json`.

## If something fails
* "Expired" error: run the `aws login` command again.
* The page does not open: use `http://`, not `https://`; check `stack.py status`.
* No internet: show the screenshots in `docs/evidence/` and the report.

## After grading
`.venv/bin/python infra/stack.py down` deletes everything, so nothing costs money.
