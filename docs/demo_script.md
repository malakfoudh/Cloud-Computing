# Talk and live demo script (10 min + 5 min questions) - CS489 Phase 2

Every team member presents one part and must be able to explain it (Table X of the report).

## Before the session (30 min earlier)
1. `aws login --profile rba --region eu-north-1`
2. `.venv/bin/python infra/stack.py status` shows 2 web servers, the demo address (`http://...`) and the login site address (`site: https://.../site`). If there are no servers: `.venv/bin/python infra/stack.py live`.
3. **`.venv/bin/python infra/stack.py reset-demo`**, then wait a few seconds. It puts the demo users' profiles back to the trained ones. Approving MFA teaches a profile (user u02485 learns country AE, and then the "Travelling user" gets ALLOW instead of STEP_UP).
4. Open the demo address and try **Habitual login**, **Same user, new network**, **Travelling user** and **Account takeover** once.
   **Do not click "User passed MFA" in the rehearsal.** If you did, run `reset-demo` again after it.
5. E-mail for the step-up code: `.venv/bin/python infra/stack.py ses-status` must show the sender (`SesFromAddress`) and the address you will sign up with as `SUCCESS`. In the SES sandbox both must be verified: `.venv/bin/python infra/stack.py ses-verify ADDRESS...`, then click the link in each inbox. Deploy the sender with `.venv/bin/python infra/stack.py up --ses-from SENDER`. Without it the site answers 503 "email sending is not set up" on every step-up; with an unverified recipient it answers 503 "we could not e-mail the code: ... verified in Amazon SES (sandbox)". Keep that inbox open on the demo laptop: the code arrives in a few seconds (check spam).
6. Open the login site address in Chrome and try it once with a throw-away name (for example `rehearsal1`). Use a new name for the real demo: the rehearsal account is already known and may be locked.
   * Allow the location when the browser asks. If the page says "not shared", the position of the network from CloudFront is used.
   * Have a second browser ready (Firefox if you use Chrome, or a phone) with the site address open.
   * In Chrome open DevTools, **Sensors**, **Location**, and have a far-away place ready (for example Tokyo). Switch it off again afterwards.
7. Open these AWS pages (Region: Stockholm): EC2 instances, Auto Scaling group `rba-web`, VPC resource map, CloudFront distribution (the one with the comment `rba demo site`), S3 bucket, IAM roles, CloudWatch dashboard `rba-dashboard`.

## The 10 minutes
What to say on each slide is in the speaker notes of `presentation/CS489_Phase2_Slides.pptx`.

| Slides | Who | Topic | Time | Clock |
|---|---|---|---|---|
| 1 to 4 | Malak | Title, problem, related work, datasets | 1:40 | 1:40 |
| 5 to 7 | Omar | Method: score, simple guard against smart guard, hard rules | 1:15 | 2:55 |
| 8 to 9 | Mohamed | Services and why, architecture | 1:10 | 4:05 |
| 10 | Malak | Deployment | 0:20 | 4:25 |
| 11 | Malak | **Live demo** | 2:00 | 6:25 |
| 12 to 13 | Mohamed | Security, scaling and monitoring | 0:50 | 7:15 |
| 14 to 18 | Omar | Setup, results, a change we tested and did not adopt, discussion and limits | 2:10 | 9:25 |
| 19 | Malak | Conclusion | 0:30 | 9:55 |
| 20 | - | References: do not read them | | |

## The live demo (slide 11, 2 minutes)
Open both pages in browser tabs before the talk. Choose a scenario, then press **Sign in**.

| # | Sec | Show | Result | Say |
|---|---|---|---|---|
| 1 | 10 | Demo page: **Habitual login** | ALLOW | Normal behaviour, so no extra step. |
| 2 | 15 | **Same user, new network** | STEP_UP | Same device, unknown network. The model alone asks for a code: look at the red bars. |
| 3 | 15 | **Travelling user** | STEP_UP | New country: ask for a code, do not block. |
| 4 | 15 | **Account takeover** | BLOCK | Network, country, browser and system are all new. |
| 5 | 45 | Login site: sign up with a new name and an e-mail verified in SES, log in, open the e-mail, type the code | STEP_UP | A new account has no history. The code comes by e-mail and is never on the page. |
| 6 | 20 | Log in again | ALLOW | Now the system knows this user. |

If the e-mail does not arrive in 20 seconds, go on: the picture on slide 11 shows the same step.

Slide 17 is new: keep it to about 15 seconds. If you are late, say in one sentence that we tested one more change and did not adopt it, and go on.

## Only if the instructor asks (questions time)
* **S3 bucket**: `raw/`, `processed/`, `results/`. Two datasets, prepared on EC2.
* **IAM roles**: each part has its own role with only the rights it needs.
* **CloudFront**: gives https and adds the visitor's country, city and network, plus a secret header.
* **Second browser** (Firefox or a phone), log in with the same account: STEP_UP, reason `new device`. A new version of the same browser does not count.
* **Impossible travel**: in Chrome DevTools, Sensors, choose a far-away place and log in: STEP_UP, reason `impossible travel`. **Do not enter these codes**: a code teaches the account the new device or place.
* **Lockout**: type 5 wrong passwords: locked for 5 minutes, with a countdown. Do this last.
* **What each rule catches**: on our data new country flags 211 thieves and 140 real logins, new device 163 and 185, impossible travel 51 and 427 (Table V of the report).
* **Why are the public results for returning users?** The first login of an account has no history, so every policy asks for a code there (12 takeovers and 23,617 real logins in the public test). That is a fixed rule, not a detection, so it cannot separate the methods. For returning users: ours caught 37 of 43 takeovers, the baseline 36 of 43 (p = 1.00, not significant). With first logins: 49 and 48 of 55.
* **Why were real users asked?** Table VI of the report. On the public data 24,681 of the 39,891 questions to returning users came from a changed behaviour (new device 24,294) and 15,210 did not: a new IP address on a known network (11,383) or a new network (3,750). On our data: 742 changed and 204 not.
* **Did you try to fix that?** Slide 17: a new IP on a known network counted as normal. It helped on public validation data (25,842 to 20,332 questions) but was slightly worse on our data (399 to 420), so by the rule we fixed before, we did not adopt it. Result file: `results/experiments/ip_known_asn.json`.
* **Dashboard**: CloudWatch `rba-dashboard`. In our test 2 servers became 4.

Good to know:
* Do not explain the block of the takeover scenario with the travel speed. It is worked out from the time since the last login, so it gets smaller every hour.
* In the model, country and failed passwords have weight 0. The new-country rule and the lockout cover them, and they show up as reasons.
* The DevTools location override changes only the latitude and longitude. The country still comes from CloudFront, so it shows `impossible travel` and not `new country`.
* Do the lockout last: the account stays locked for 5 minutes. For another try use a new name.
* Do not run `infra/scale_test.py` in the demo. It takes about 8 minutes and overwrites `results/autoscaling.json`.

## If something fails
* The login site says "email sending is not set up": the stack has no sender. Run `.venv/bin/python infra/stack.py up --ses-from SENDER` (the sender must be verified).
* The login site says "we could not e-mail the code: this demo can only send to addresses verified in Amazon SES (sandbox)": the sign-up address is not verified. Sign up with a verified address, or verify it with `.venv/bin/python infra/stack.py ses-verify ADDRESS`, click the link in the e-mail, and check `ses-status`.
* The login site says "we could not send the e-mail code, try again": another SES failure. Try again; look at the application log if it repeats.
* "Expired" error: run the `aws login` command again.
* The scenario page does not open: use `http://`, not `https://`; check `stack.py status`. The login site needs `https://` and the address that ends in `/site`. Calling the load balancer directly gives "use the HTTPS site address".
* The "Travelling user" gives ALLOW, or a demo user behaves differently: run `.venv/bin/python infra/stack.py reset-demo` and try again in a few seconds.
* The browser does not share its location: allow it in the site settings, or go on: the network position is used.
* No internet: show the screenshots in `docs/evidence/` and the report.

## After grading
`.venv/bin/python infra/stack.py down` deletes everything, so nothing costs money.
