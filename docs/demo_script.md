# Live demo script (about 9 min) - CS489 Phase 2

Every team member presents one part and must be able to explain it (Table V of the report).

## Before the session (30 min earlier)
1. `aws login --profile rba --region eu-north-1`
2. `.venv/bin/python infra/stack.py status` shows 2 web servers, the demo address (`http://...`) and the login site address (`site: https://.../site`). If there are no servers: `.venv/bin/python infra/stack.py live`.
3. **`.venv/bin/python infra/stack.py reset-demo`**, then wait a few seconds. It puts the demo users' profiles back to the trained ones. Approving MFA teaches a profile (user u02485 learns country AE, and then the "Travelling user" gets ALLOW instead of STEP_UP).
4. Open the demo address and try **Habitual login**, **Travelling user** and **Account takeover** once.
   **Do not click "User passed MFA" in the rehearsal.** If you did, run `reset-demo` again after it.
5. Open the login site address in Chrome and try it once with a throw-away name (for example `rehearsal1`). Use a new name for the real demo: the rehearsal account is already known and may be locked.
   * Allow the location when the browser asks. If the page says "not shared", the position of the network from CloudFront is used.
   * Have a second browser ready (Firefox if you use Chrome, or a phone) with the site address open.
   * In Chrome open DevTools, **Sensors**, **Location**, and have a far-away place ready (for example Tokyo). Switch it off again afterwards.
6. Open these AWS pages (Region: Stockholm): EC2 instances, Auto Scaling group `rba-web`, VPC resource map, CloudFront distribution (the one with the comment `rba demo site`), S3 bucket, IAM roles, CloudWatch dashboard `rba-dashboard`.

## Flow
| # | Min | Who | Show | Say |
|---|---|---|---|---|
| 1 | 0.5 | Malak | S3: `raw/`, `processed/`, `results/` | Two datasets: a public one and our own. EC2 prepared both. |
| 2 | 1.5 | Mohamed | Architecture slide, the VPC map, then the CloudFront distribution | Two zones. Web servers are in private subnets. Only CloudFront and the load balancer are public. CloudFront gives https (the browser shares its location only on https) and adds the visitor's country, city and network, and a secret header. |
| 3 | 0.5 | Mohamed | IAM roles | Each part has its own role with only the rights it needs. No keys in the code. |
| 4 | 0.5 | Malak | Demo page: **Habitual login**, ALLOW | Normal behaviour, so no extra step. |
| 5 | 0.5 | Malak | **Travelling user**, STEP_UP | New country: ask for MFA, do not block. Point to the reasons (`new_country`). |
| 6 | 0.5 | Malak | **Account takeover**, BLOCK | The network, browser and system are all new for this user. The page shows which server answered. |
| 7 | 1.5 | Malak | Login site: sign up with a new name, then log in. Show the **reasons panel** (`new user`) and the tables "What we send" and "Captured by the server". Enter the 6-digit code shown on the page, then log in again: ALLOW | A new account always gets MFA on its first login. The browser sends position, browser and system. The server adds time, IP, network and country itself, the page cannot fake them. The SMS is simulated: the code is shown on the page. After the code the system knows the user, so the second login is ALLOW. |
| 8 | 1 | Malak | Log in from the **second browser** (Firefox or phone): STEP_UP, reason `new device`. Then, in the first browser, set DevTools Sensors to a far-away place and log in: STEP_UP, reason `impossible travel` | A browser family or system never used on the account asks for MFA. A new version of the same browser does not. A far-away position, too fast for the time since the last login, asks for MFA. **Do not enter the codes.** Entering one teaches the account the new device or position, and the next steps change. |
| 9 | 0.5 | Malak | Switch Sensors off. Type **5 wrong passwords**: the page shows the lock and a countdown (5 min) | After 5 wrong passwords in 1 hour the account is locked, and the password is not even checked while it is locked. |
| 10 | 1.5 | Omar | Results slides (10 to 13) | Four guards: simple rules, model only, rules only, model + rules. Say where model + rules catch more, what it costs (more MFA prompts), which rule is efficient (new country, new device) and which is expensive (impossible travel). Public data has few takeovers: say that honestly. |
| 11 | 0.5 | Mohamed | Dashboard, and the Auto Scaling screenshot (`docs/evidence/autoscaling_activity.png`) | In our test, 2 servers became 4 under load. |

Total: about 9 min.

Good to know:
* Do not explain the block of the takeover scenario with the travel speed. It is worked out from the time since the last login, so it gets smaller every hour.
* In the model, country and failed passwords have weight 0. The new-country rule and the lockout cover them, and they show up as reasons.
* The DevTools location override changes only the latitude and longitude. The country still comes from CloudFront, so step 8 shows `impossible travel` and not `new country`.
* Do the lockout (step 9) last: the account stays locked for 5 minutes. For another try use a new name.
* Do not run `infra/scale_test.py` in the demo. It takes about 8 minutes and overwrites `results/autoscaling.json`.

## If something fails
* "Expired" error: run the `aws login` command again.
* The scenario page does not open: use `http://`, not `https://`; check `stack.py status`. The login site needs `https://` and the address that ends in `/site`. Calling the load balancer directly gives "use the HTTPS site address".
* The "Travelling user" gives ALLOW, or a demo user behaves differently: run `.venv/bin/python infra/stack.py reset-demo` and try again in a few seconds.
* The browser does not share its location: allow it in the site settings, or go on: the network position is used.
* No internet: show the screenshots in `docs/evidence/` and the report.

## After grading
`.venv/bin/python infra/stack.py down` deletes everything, so nothing costs money.
