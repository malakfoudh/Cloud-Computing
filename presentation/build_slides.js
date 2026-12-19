// Builds presentation/CS489_Phase2_Slides.pptx from results/*.json (needs: npm install pptxgenjs jszip)
// RESULTS_DIR=<folder> reads another results folder (default: results/); SLIDES_OUT=<file> writes somewhere else.
const fs = require("fs"), path = require("path");
const pptxgen = require("pptxgenjs");
const ROOT = path.join(__dirname, "..");
const RES = path.resolve(ROOT, process.env.RESULTS_DIR || "results");
const j = (p) => JSON.parse(fs.readFileSync(path.join(RES, p.replace(/^results\//, "")), "utf8"));
const team = JSON.parse(fs.readFileSync(path.join(ROOT, "team.json"), "utf8"));
const m = j("metrics.json"), ds = j("dataset_summary.json"), seeds = j("seed_summary.json").aggregate;
const who = (i) => team[i - 1].name;
// "STUDENT 3 and 4" in the notes becomes the first names
const named = (t) => t.replace(/STUDENT (\d)(?: and (\d))?/g, (_, a, b) => [a, b].filter(Boolean).map((i) => who(i).toUpperCase()).join(" and "));
const lat = j("api_latency.json").levels, scale = j("autoscaling.json"), sigAll = j("significance.json");
const sig = sigAll.all_seeds, nRuns = Object.keys(sigAll.runs).length;
const pub = j("real_data/metrics.json"), pds = j("real_data/dataset_summary.json"), file = j("real_data/real_data_summary.json").full;
// the four policies compared everywhere (keys of metrics.json "main")
const KEY = { base: "Baseline (static rules)", both: "Proposed (model + rules)", model: "Proposed model only (no rules)", rules: "Rules only" };
const policies = (d, name) => Object.fromEntries(Object.entries(KEY).map(([k, key]) => {
  if (!d.main[key]) throw new Error(`${name}: metrics.json has no main["${key}"] (run the experiments again)`);
  return [k, d.main[key]];
}));
const { base: B, both: P, model: MO, rules: RO } = policies(m, "results");
const { base: VB, both: VP, model: VMO, rules: VRO } = policies(pub, "results/real_data");
const nPub = pub.test_counts.ato, nGen = m.test_counts.ato;
// public results are judged on returning users (history > 0); the first login of an account is always challenged by policy
if (!pub.by_history) throw new Error("results/real_data/metrics.json has no by_history (run the experiments again): the slides compare the detectors on returning users");
const known = (key) => { const e = pub.by_history[key]; if (!e || !e.known_user || !e.first_login) throw new Error(`metrics.json by_history has no known_user/first_login for "${key}"`); return e.known_user; };
const first = (key) => { known(key); return pub.by_history[key].first_login; };
const { base: KB, both: KP, model: KMO, rules: KRO } = Object.fromEntries(Object.entries(KEY).map(([k, key]) => [k, known(key)]));
const FL = first(KEY.base), nKnown = KB.TP + KB.FN, nKnownLegit = KB.FP + KB.TN, nFirst = FL.TP + FL.FN, nFirstLegit = FL.FP + FL.TN, pKnown = KP.mcnemar_exact_p_vs_baseline;
if (nKnown + nFirst !== nPub || nKnownLegit + nFirstLegit !== pub.test_counts.legit) throw new Error("by_history (returning + first logins) does not add up to the public test counts: old results?");
for (const key of Object.values(KEY)) {
  const k = known(key), f = first(key);
  if (k.TP + k.FN !== nKnown || k.FP + k.TN !== nKnownLegit || f.TP !== nFirst || f.FP !== nFirstLegit) throw new Error(`by_history "${key}" counts differ from the baseline's`);
}
if (!(pKnown >= 0.05)) throw new Error("slides say the deployed policy and the baseline are not significantly different on public returning users, but McNemar p = " + pKnown);
const at = m.by_attack, th = m.thresholds.deployed, lk = m.lockout.constants, kmh = m.config.scoring.context.impossible_travel_kmh;
const cloud = m.environment.cloud;
if (cloud.platform !== "AWS EC2" || pub.environment.cloud.platform !== "AWS EC2") throw new Error("results/ is not from the AWS run");
const pc = (x, d = 1) => (100 * x).toFixed(d) + "%";
const r1 = (x, d = 1) => +(100 * x).toFixed(d);
const n = (x) => x.toLocaleString("en-US");
const sgn = (x) => (x > 0 ? "+" : x < 0 ? "-" : "") + Math.abs(x);
const fmtP = (p) => (p < 0.001 ? "p < 0.001" : "p = " + p.toFixed(2));
const sigWord = (p) => (p < 0.05 ? "significant" : "not significant");
const bullets = (items, gap = 8) => items.map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < items.length - 1, paraSpaceAfter: gap } }));
const more = (a, b) => (b ? (a / b).toFixed(1) + "x" : "n/a");

const THEME = { name: "RBA", headFontFace: "Arial", bodyFontFace: "Arial", colors: {
  dk1: "17262B", lt1: "FFFFFF", dk2: "0B3C49", lt2: "EEF4F4", accent1: "0F7C80", accent2: "E08A1E",
  accent3: "2E8B57", accent4: "C0392B", accent5: "5C7379", accent6: "B9D3D4", hlink: "0F7C80", folHlink: "5C7379" } };
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "Risk-Adaptive Authentication for Zero-Trust Cloud Access";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
const C = pres.SchemeColor, S = pres.ShapeType;
const num = (color) => ({ x: 12.2, y: 6.95, w: 0.6, h: 0.3, fontSize: 10, color, align: "right" });
const title = { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.6, w: 12.1, h: 0.65, fontSize: 30, bold: true, color: C.text2, align: "left", valign: "middle", margin: 0 }, text: "" } };
pres.defineSlideMaster({ title: "CONTENT", background: { color: C.background1 }, objects: [title], slideNumber: num(C.accent5) });
pres.defineSlideMaster({ title: "DARK", background: { color: C.text2 }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 1.7, w: 11.7, h: 1.9, fontSize: 42, bold: true, color: C.background1, align: "left", valign: "bottom", margin: 0 }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.85, w: 11.7, h: 0.9, fontSize: 20, color: C.accent6, align: "left", valign: "top", margin: 0 }, text: "" } }] });

let section;
const sec = (t) => { section = t; pres.addSection({ title: t }); };
// k = the section name from the instructor's list, shown small above the title
const add = (k, t, notes, master = "CONTENT") => {
  const s = pres.addSlide({ masterName: master, sectionTitle: section });
  s.addText(t, { placeholder: "title" }); s.addNotes(named(notes));
  if (master === "CONTENT") txt(s, k, { x: 0.6, y: 0.3, w: 12, h: 0.3, fontSize: 14, bold: true, color: C.accent1 });
  return s;
};
const txt = (s, t, o) => s.addText(t, { isTextBox: true, margin: 0, color: C.text1, fontSize: 16, valign: "top", ...o });
const card = (s, x, y, w, h, color = C.background2) => s.addShape(S.roundRect, { x, y, w, h, rectRadius: 0.1, fill: { color }, line: { color, width: 0 }, objectName: "Card" });
const dot = (s, x, y, label, color, d = 0.6) => s.addText(label, { shape: S.ellipse, x, y, w: d, h: d, fill: { color }, color: C.background1, bold: true, fontSize: 18, align: "center", valign: "middle", margin: 0 });

// the order follows the instructor's e-mail of 18 December 2026; notes are short: the talk is 10 minutes
const IMG = (f) => path.join(__dirname, "img", f + ".png");
const icon = (s, name, x, y, d = 0.6) => s.addImage({ path: IMG("icon_" + name), x, y, w: d, h: d, altText: name + " icon" });
// screenshot: width fixed, height from the file, thin frame
const pngSize = (f) => { const b = fs.readFileSync(f); return [b.readUInt32BE(16), b.readUInt32BE(20)]; };
const shot = (s, name, x, y, w, caption, altText) => {
  const [pw, ph] = pngSize(IMG("shot_" + name)), hh = w * ph / pw;
  s.addImage({ path: IMG("shot_" + name), x, y, w, h: hh, altText });
  s.addShape(S.rect, { x, y, w, h: hh, fill: { color: C.background1, transparency: 100 }, line: { color: C.accent6, width: 1 }, objectName: "Frame" });
  if (caption) txt(s, caption, { x, y: y + hh + 0.06, w, h: 0.28, fontSize: 12, color: C.accent5 });
  return y + hh;
};
const SITE = "https://d3powe8k9hxpf9.cloudfront.net/site", DEMO = "http://rba-alb-917961809.eu-north-1.elb.amazonaws.com";
const pill = (s, t, color, o) => s.addText(t, { shape: S.roundRect, rectRadius: 0.1, fill: { color }, color: C.background1, bold: true, fontSize: 14, align: "center", valign: "middle", margin: 0, ...o });

// 1. title and team
sec("Problem and data");
let s = add("", "Risk-Adaptive Authentication\nfor Zero-Trust Cloud Access", `STUDENT 1. Hello, we are ${team.map((t) => t.name).join(", ")}. Our project is a smart guard for login pages. It runs live on Amazon Web Services.`, "DARK");
s.addText("Using user behaviour analytics on AWS", { placeholder: "body" });
team.forEach((t, i) => txt(s, [{ text: t.name, options: { bold: true, fontSize: 18, breakLine: true } }, { text: t.id, options: { fontSize: 16, color: C.accent6 } }], { x: 0.8 + i * 3.4, y: 5.1, w: 3.3, h: 0.75, color: C.background1 }));
txt(s, "CS489 Cloud Computing, Phase 2   ·   Supervisor: Dr. Rabab Nabawy   ·   MSA University   ·   December 2026", { x: 0.8, y: 6.3, w: 11.7, h: 0.4, color: C.accent6, fontSize: 14 });

// 2. problem, objectives, motivation
s = add("Problem, Objectives and Motivation", "A correct password does not prove it is you", "STUDENT 1. Passwords get stolen. If a site checks only the password, the thief gets in. If it asks everyone for a code every time, real users get annoyed. Our idea: check every login quietly, and ask for a code only when it looks risky. We wanted to score every login, compare fairly with simple rules, and run it on AWS.");
[["Problem", C.accent4, ["A thief with a stolen password walks straight in", "Simple rules miss thieves who look local"]],
 ["Motivation", C.accent2, ["A code at every login is safe but annoys real users", "Zero trust: check every login, trust nothing automatically"]],
 ["Objectives", C.accent3, ["Score every login: time, device, network, past behaviour", "Compare fairly with simple rules", "Run it on AWS: secure, scalable, monitored"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.7, 3.9, 3.6);
  txt(s, a, { x: x + 0.35, y: 2.0, w: 3.2, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, bullets(items, 10), { x: x + 0.35, y: 2.7, w: 3.3, h: 2.5 });
});
txt(s, "Our idea: check every login quietly. Ask for more proof only when it looks risky.", { x: 0.6, y: 5.8, w: 12, h: 0.5, fontSize: 20, italic: true, color: C.accent1 });

const h = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text2 } } });
const b = (t) => ({ text: t, options: { bold: true } });
const grid = { fontSize: 14, color: C.text1, valign: "middle", border: { type: "solid", pt: 0.75, color: C.accent6 } };

// 3. related work and gap
s = add("Related Work and Research Gap", "Others score logins, but few show a full cloud service", "STUDENT 1. Freeman made the first statistical model, tested offline. Wiefling studied real services and published the dataset we use. Amazon Cognito sells a similar feature, but nobody can look inside it. The gap: in the work we read, we did not find an open guard that explains its answers and runs as a measured cloud service.");
s.addTable([[h("Work"), h("What they did"), h("What is missing for us")],
  [b("Freeman et al., 2016 [1]"), "First statistical risk score from IP and browser", "Tested offline, not a cloud service"],
  [b("Wiefling et al., 2019 and 2023 [2, 3]"), "Studied large online services; published the dataset we use", "No cloud deployment"],
  [b("Unsel et al., 2023 [9]"), "Added Freeman's model to OpenStack", "Plug-in for one product; no scaling test"],
  [b("Sasikumar 2026, Ombiro 2026 [10, 11]"), "Combined classifiers; studied the cost of challenges", "Focus on the model, not on a live service"],
  [b("Amazon Cognito [6]"), "Ready-made adaptive login", "Closed: its model cannot be inspected"]],
  { ...grid, x: 0.6, y: 1.6, w: 12.1, colW: [3.9, 4.6, 3.6], rowH: 0.58 });
card(s, 0.6, 5.5, 12.1, 1.15, C.text2);
txt(s, [{ text: "Gap we fill:  ", options: { bold: true, color: C.accent6 } }, { text: "an open guard that explains every answer and runs as a real AWS service, with both its detection and its scaling measured." }], { x: 0.95, y: 5.5, w: 11.4, h: 1.15, fontSize: 18, color: C.background1, valign: "middle" });

// 4. dataset
s = add("Dataset Description and Source", "We tested on two datasets", `STUDENT 1. The first dataset is public, from Zenodo. It was made from real logins in Norway. The full file has ${(file.logins / 1e6).toFixed(0)} million logins but only ${file.takeover_logins} thieves, so we took all users with a thief and 100 thousand random users. The second one we generated, because the public one has few thieves and short histories. Both are in S3.`);
[["Public data", C.accent1, pds, "Login Data Set for Risk-Based Authentication, Zenodo [7]", ["Source: doi.org/10.5281/zenodo.6782156 (CC BY 4.0)", `Our sample of a file with ${(file.logins / 1e6).toFixed(0)} million logins`, "Half of the users have 2 successful logins or fewer"]],
 ["Our generated data", C.accent2, ds, "Made by our own program on EC2", ["Source: rba/generate_data.py, seed 42", "Long history: 120 days for each user", "3 attacks: stuffing, phishing, targeted"]]].forEach(([a, c, d, sub, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.6, 5.9, 4.3);
  txt(s, a, { x: x + 0.4, y: 1.8, w: 5.1, h: 0.45, fontSize: 22, bold: true, color: c }); txt(s, sub, { x: x + 0.4, y: 2.3, w: 5.2, h: 0.35, fontSize: 13, color: C.accent5 });
  [[n(d.rows), "logins"], [n(d.users), "users"], [n(d.ato_logins), "by thieves"]].forEach(([v, l], k) => {
    const q = x + 0.4 + [0, 2.15, 3.8][k];
    txt(s, v, { x: q, y: 2.8, w: 2.0, h: 0.6, fontSize: 28, bold: true, color: C.text2, valign: "middle" }); txt(s, l, { x: q, y: 3.4, w: 1.6, h: 0.35, fontSize: 14 });
  });
  txt(s, bullets(items, 7), { x: x + 0.4, y: 4.1, w: 5.3, h: 1.6, fontSize: 15 });
});
txt(s, "Each login has: IP, network, country, city, device, system, browser, time, success and the label (real user or thief). Cleaned and split by time on EC2, stored in S3.", { x: 0.6, y: 6.15, w: 11.4, h: 0.6, fontSize: 14, color: C.accent5 });

// 5-7. method
sec("Method");
s = add("Methodology and Implementation (1 of 3)", "Every login gets a risk score and one of three answers", "STUDENT 3. After the password is correct, we compare the login with how this user normally behaves and give a risk score. Low risk: allow. Medium risk: ask for a code, this is called step up. Very high risk: block. The programs are in Python, and the same scoring file runs in the experiments and on the live servers.");
const arrow = (s, x, y) => s.addShape(S.rightArrow, { x, y, w: 0.6, h: 0.4, fill: { color: C.accent6 }, line: { color: C.accent6, width: 0 } });
card(s, 0.6, 2.2, 3.3, 2.6); txt(s, "Login", { x: 0.95, y: 2.45, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.text2 });
txt(s, bullets(["Network (IP)", "Country", "Device and browser", "Time of day"], 4), { x: 0.95, y: 2.95, w: 2.8, h: 1.6 });
arrow(s, 4.1, 3.3);
card(s, 4.9, 2.2, 3.3, 2.6, C.text2); txt(s, "Risk score", { x: 5.25, y: 2.45, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.background1 });
txt(s, "How unusual is this login for this user? Then a few hard rules.", { x: 5.25, y: 2.95, w: 2.7, h: 1.4, color: C.background1 });
arrow(s, 8.4, 3.3);
[["ALLOW", "Looks normal", C.accent3], ["STEP UP", "Ask for a code (MFA)", C.accent2], ["BLOCK", "Looks like a thief", C.accent4]].forEach(([a, t, c], i) => {
  s.addText([{ text: a, options: { bold: true, fontSize: 20, breakLine: true } }, { text: t, options: { fontSize: 14 } }], { shape: S.roundRect, rectRadius: 0.1, x: 9.2, y: 1.65 + i * 1.3, w: 3.5, h: 1.1, fill: { color: c }, color: C.background1, align: "center", valign: "middle", margin: 4 });
});
txt(s, bullets(["Built with Python, NumPy, pandas and scikit-learn; boto3 talks to AWS.", "The same scoring file (rba/scoring.py) runs in the experiments and on the live servers.", "The system learns only from logins that were allowed or passed the code, so a thief cannot teach it."], 6), { x: 0.6, y: 5.6, w: 12, h: 1.2, fontSize: 15 });

s = add("Methodology and Implementation (2 of 3)", "Simple rules against a guard that weighs all clues", "STUDENT 3. The baseline is a simple guard: is the country new, or is the device new? Our smart guard looks at all clues together. A machine learning model, logistic regression, learned how much each clue counts. The strongest clues are a new IP address and a new network. A suspicious clue can never lower the risk.");
card(s, 0.6, 1.7, 4.6, 4.6); txt(s, "Baseline: simple guard", { x: 0.95, y: 2.0, w: 4, h: 0.4, fontSize: 20, bold: true, color: C.accent2 });
txt(s, bullets(["New country?", "New device?", "First login?"]), { x: 0.95, y: 2.65, w: 3.9, h: 1.5, fontSize: 18 });
txt(s, "Any yes: ask for a code. It can never block.", { x: 0.95, y: 4.9, w: 3.9, h: 1.0 });
card(s, 5.6, 1.7, 7.1, 4.6); txt(s, "Proposed: smart guard", { x: 5.95, y: 2.0, w: 6.4, h: 0.4, fontSize: 20, bold: true, color: C.accent1 });
const col = (t, items, x) => { txt(s, t, { x, y: 2.65, w: 3.1, h: 0.35, bold: true }); txt(s, bullets(items, 5), { x, y: 3.1, w: 3.0, h: 1.6 }); };
col("Unusual for this user?", ["IP address and network", "Country", "Browser and device", "Time of day"], 5.95);
col("Suspicious situation?", ["Travel speed since last login", "Many accounts on one IP", "Long time since last login"], 9.3);
txt(s, "Logistic regression learns how much each clue counts and gives one score. A suspicious clue can never lower the risk. Hard rules go on top.", { x: 5.95, y: 4.95, w: 6.4, h: 1.1 });

s = add("Methodology and Implementation (3 of 3)", "Hard rules sit on top and can only raise the answer", `STUDENT 3. Some cases must never depend on a learned number, so we added hard rules. A new user, a new country, a new device, or travel faster than ${kmh} kilometres per hour: we ask for a code. After ${lk.failures} wrong passwords in an hour the account is locked for ${lk.lock_s / 60} minutes. A rule can only raise the answer, never lower it.`);
[["New user", "No history yet for this account", "CODE", C.accent2], ["New country", "Country never seen for this account", "CODE", C.accent2],
 ["New device", "Browser family or system never used here", "CODE", C.accent2],
 ["Impossible travel", `Faster than ${kmh} km/h since the last login`, "CODE", C.accent2], ["Lockout", `${lk.failures} wrong passwords in ${lk.window_s / 3600} hour`, `BLOCK ${lk.lock_s / 60} MIN`, C.accent4]].forEach(([a, t, c, k], i) => {
  const x = 0.6 + i * 2.45; card(s, x, 1.6, 2.3, 2.45);
  txt(s, a, { x: x + 0.2, y: 1.8, w: 2.0, h: 0.4, fontSize: 16, bold: true, color: C.text2 });
  txt(s, t, { x: x + 0.2, y: 2.25, w: 1.95, h: 1.0, fontSize: 14 });
  pill(s, c, k, { x: x + 0.2, y: 3.35, w: 1.9, h: 0.5 });
});
card(s, 0.6, 4.3, 12.1, 2.35);
txt(s, bullets([
  "Every answer lists its reasons. The time comes from our server, never from the visitor.",
  "Why not a \"new IP\" rule? Real users change IP all the time, so it would disturb far more of them.",
  `A score above ${th.step_up.toFixed(2)} asks for a code: set so the model asks about as often as the baseline.`,
  `A score above ${th.block.toFixed(2)} blocks: set so no real login was blocked when we chose it. In the test it blocked ${pc(P.block_rate_ato, 0)} of thief logins.`], 8), { x: 0.9, y: 4.5, w: 11.5, h: 2.0, fontSize: 16 });

// 8. services
sec("Cloud system");
s = add("Cloud Platform and Services Used", "AWS services, and why we chose each one", "STUDENT 2. The web servers are EC2, infrastructure as a service: they stay on, so there is no cold start. User habits are in DynamoDB and not in RDS, because we only look up one user by key. Lambda runs for a few seconds when a new model is saved. Cognito keeps the passwords, so our code never stores them.");
const SV = [["ec2", "EC2 + Auto Scaling", "IaaS", "Login servers; training computer", "Not Lambda: the model stays in memory, no cold start; training needs a bigger computer"],
 ["alb", "Application Load Balancer", "PaaS", "Shares logins between servers", "Not one server's address: it checks health and covers two zones"],
 ["cloudfront", "CloudFront", "PaaS", "https; adds country and network", "Not https on the balancer: that needs our own domain name"],
 ["dynamodb", "DynamoDB", "Serverless", "User habits, decisions, codes", "Not RDS: we look up one user by key, so no SQL or database server"],
 ["s3", "S3", "Serverless", "Data, results, model", "Not EBS disks: shared by all parts, versioned, and can start Lambda"],
 ["lambda", "Lambda", "Serverless", "Copies new habits into DynamoDB", "Not EC2: it runs only for seconds, when a new model is saved"],
 ["cognito", "Cognito", "PaaS", "Accounts and passwords", "Not our own table: we never store passwords ourselves"],
 ["ses", "SES", "PaaS", "E-mails the 6-digit code", "Not SMS: each SMS costs more and needs a phone number"],
 ["cloudwatch", "CloudWatch + SNS", "PaaS", "Dashboard, logs, alarm e-mails", "Not our own Grafana: built in, no extra server"],
 ["nat", "VPC, NAT, endpoints", "IaaS", "Private network in two zones", "Not the default VPC: there every subnet is public"],
 ["cloudformation", "CloudFormation", "PaaS", "Builds everything from one file", "Not Terraform: part of AWS, no extra tool or state file"]];
const RH = 0.425, TY = 1.4;
s.addTable([[h(""), h("Service"), h("Model"), h("What it does here"), h("Why this one")], ...SV.map(([, a, m1, w, y]) => ["", b(a), m1, w, y])],
  { ...grid, fontSize: 12, margin: [0, 0.08, 0, 0.08], x: 0.6, y: TY, w: 12.1, colW: [0.5, 2.5, 1.1, 2.9, 5.1], rowH: RH });
SV.forEach(([ic], i) => icon(s, ic, 0.69, TY + RH * (i + 1) + 0.055, 0.315));
txt(s, "Also used: IAM (access), Systems Manager (no SSH), Budgets (cost alert). No SaaS product is used.", { x: 0.6, y: 6.68, w: 11.4, h: 0.3, fontSize: 13, color: C.accent5 });

// 9. architecture, drawn with the official AWS icons
s = add("Cloud Architecture Diagram", "The whole system runs on AWS", "STUDENT 2. Follow the orange numbers: this is a live login. One, the visitor reaches CloudFront with https. Two, CloudFront adds the country and network and passes it to the load balancer. Three, the balancer picks a healthy web server in one of two zones. Four, the server reads the user's habits from DynamoDB and gives the answer. Five, Cognito checks the password. Six, SES e-mails the code. Blue letters are training: a bigger computer trains, saves to S3, and Lambda copies the new habits into DynamoDB.");
const OR = "C2410C", BL = "1D4ED8";
const frame = (x, y, w, hh, color, label, dash = "solid", fill) => {
  s.addShape(S.rect, { x, y, w, h: hh, fill: fill ? { color: fill } : { color: C.background1, transparency: 100 }, line: { color, width: 1.5, dashType: dash }, objectName: "Frame " + label });
  txt(s, label, { x: x + 0.12, y: y + 0.06, w: w - 0.2, h: 0.28, fontSize: 12, bold: true, color });
};
// line from (x1,y1) to (x2,y2), arrow at the end
const link = (x1, y1, x2, y2, color, head = true) => s.addShape(S.line, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1), flipH: x2 < x1, flipV: y2 < y1, line: { color, width: 2, ...(head ? { endArrowType: "triangle" } : {}) }, objectName: "Flow" });
const tag = (t, x, y, color) => s.addText(t, { shape: S.ellipse, x: x - 0.14, y: y - 0.14, w: 0.28, h: 0.28, fill: { color }, color: C.background1, bold: true, fontSize: 11, align: "center", valign: "middle", margin: 0 });
const node = (ic, x, y, name, sub, w = 1.5) => { // x = centre, y = top of the icon
  icon(s, ic, x - 0.28, y, 0.56);
  txt(s, [{ text: name, options: { bold: true, fontSize: 12, breakLine: !!sub } }, ...(sub ? [{ text: sub, options: { fontSize: 10, color: C.accent5 } }] : [])], { x: x - w / 2, y: y + 0.6, w, h: 0.42, align: "center" });
};
frame(3.0, 1.4, 9.75, 4.95, "0E7490", "AWS Region eu-north-1 (Stockholm)");
frame(3.2, 1.8, 5.6, 4.4, "7C3AED", "VPC (private network)");
frame(4.85, 2.15, 3.75, 1.95, "2563EB", "Zone A", "dash", "F1F7FD");
frame(4.85, 4.15, 3.75, 1.95, "2563EB", "Zone B", "dash", "F1F7FD");
s.addShape(S.rect, { x: 5.0, y: 2.5, w: 1.5, h: 3.5, fill: { color: C.background1, transparency: 100 }, line: { color: "EA580C", width: 1.5, dashType: "dash" }, objectName: "Auto Scaling group" });
txt(s, "Auto Scaling 2 to 4", { x: 6.6, y: 5.7, w: 1.9, h: 0.28, fontSize: 12, bold: true, color: "C2410C" });
link(1.33, 3.98, 1.92, 3.98, OR); link(2.48, 3.98, 3.72, 3.98, OR);
link(4.28, 3.98, 4.68, 3.98, OR, false); link(4.68, 3.08, 4.68, 4.98, OR, false); link(4.68, 3.08, 5.47, 3.08, OR); link(4.68, 4.98, 5.47, 4.98, OR);
link(6.03, 4.98, 9.0, 4.98, OR, false); link(9.0, 2.18, 9.0, 5.48, OR, false); link(9.0, 2.18, 9.47, 2.18, OR); link(9.0, 4.38, 9.47, 4.38, OR); link(9.0, 5.48, 9.47, 5.48, OR);
link(7.58, 3.28, 9.47, 3.28, BL); link(10.03, 3.28, 11.6, 3.28, BL, false); link(11.6, 3.28, 11.6, 3.14, BL, false); link(11.6, 3.2, 11.6, 3.0, BL); link(11.32, 2.18, 10.03, 2.18, BL);
node("users", 1.05, 3.7, "Users", "browser", 1.2); node("cloudfront", 2.2, 3.7, "CloudFront", "https", 1.4); node("alb", 4.0, 3.7, "Load balancer", "public subnets", 1.3);
node("ec2", 5.75, 2.8, "Web server", "private", 1.4); node("ec2", 5.75, 4.7, "Web server", "private", 1.4); node("ec2", 7.3, 3.0, "Training", "private, turns off", 1.5);
icon(s, "nat", 7.7, 2.22, 0.36); txt(s, "NAT", { x: 8.1, y: 2.22, w: 0.45, h: 0.36, fontSize: 11, valign: "middle" });
node("dynamodb", 9.75, 1.9, "DynamoDB", "habits"); node("s3", 9.75, 3.0, "S3", "data, model"); node("cognito", 9.75, 4.1, "Cognito", "passwords", 1.4); node("ses", 9.75, 5.2, "SES", "e-mail code");
node("lambda", 11.6, 1.9, "Lambda", "loads new habits", 1.7); node("cloudwatch", 11.6, 4.1, "CloudWatch + SNS", "logs, alarms", 1.8); node("iam", 11.6, 5.2, "IAM", "a role for each part", 1.8);
[["1", 1.62, 3.98], ["2", 3.1, 3.98], ["3", 4.68, 3.98], ["4", 9.22, 2.18], ["5", 9.22, 4.38], ["6", 9.22, 5.48]].forEach(([t, x, y]) => tag(t, x, y, OR));
[["A", 8.3, 3.28], ["B", 10.9, 3.28], ["C", 10.68, 2.18]].forEach(([t, x, y]) => tag(t, x, y, BL));
txt(s, [{ text: "Live login:  ", options: { bold: true, color: OR } }, { text: "1 https   2 add country, network and secret header   3 pick a healthy server   4 read habits, save answer   5 check password   6 e-mail the code", options: { breakLine: true } },
  { text: "Training:  ", options: { bold: true, color: BL } }, { text: "A save data, results and model   B a new model starts Lambda   C copy the habits" }], { x: 0.6, y: 6.5, w: 11.5, h: 0.6, fontSize: 12 });

// 10. deployment
s = add("Deployment", "One file builds everything: Infrastructure as Code", "STUDENT 1. We did not click the system together by hand. It is written in one CloudFormation file, and one command builds it or deletes it. Here is our stack in the AWS console, and the two web servers running in two different zones. Both addresses on this slide work now.");
[["1", "Write", "infra/template.yaml describes the network, servers, tables and roles"], ["2", "Deploy", "One command: infra/stack.py up. CloudFormation builds it"], ["3", "Install", "New servers fetch our code from S3 and start by themselves"], ["4", "Delete", "One command removes everything, so nothing costs money"]].forEach(([k, a, t], i) => {
  const y = 1.6 + i * 0.95; dot(s, 0.6, y + 0.05, k, C.accent1, 0.5);
  txt(s, [{ text: a, options: { bold: true, fontSize: 18, color: C.text2, breakLine: true } }, { text: t, options: { fontSize: 14 } }], { x: 1.3, y, w: 4.2, h: 0.85 });
});
let end = shot(s, "cloudformation", 5.9, 1.6, 6.8, "CloudFormation: stack rba, UPDATE_COMPLETE", "CloudFormation console with stack rba in state UPDATE_COMPLETE");
shot(s, "ec2_instances", 5.9, end + 0.5, 6.8, "EC2: two web servers running, one in each zone (the terminated ones were replaced by an update)", "EC2 console with two running web servers in two zones");
txt(s, [{ text: "Live now", options: { bold: true, fontSize: 18, color: C.accent1, breakLine: true } }, { text: "Login site: ", options: { bold: true } }, { text: SITE, options: { hyperlink: { url: SITE }, breakLine: true } }, { text: "Demo page: ", options: { bold: true } }, { text: DEMO, options: { hyperlink: { url: DEMO } } }], { x: 0.6, y: 5.5, w: 5.0, h: 1.3, fontSize: 12 });

// 11. demo
s = add("Live Demo", "Live demo: four logins, then a real account", "STUDENT 1. (About 2 minutes. Follow docs/demo_script.md.) On the demo page, choose each scenario and press Sign in. Habitual login: allowed. New network: asks for a code. Travelling user: asks for a code, it does not block. Account takeover: blocked, look at the red bars. Now the login site: I sign up, log in, the code comes by e-mail, I type it. I log in again and I am allowed. Do NOT press User passed MFA on the demo page. If the internet fails, use this picture.");
[["Habitual login", "Usual device, network and place", "ALLOW", C.accent3], ["Same user, new network", "Same device, unknown network", "STEP UP", C.accent2], ["Travelling user", "Known device, new country", "STEP UP", C.accent2], ["Account takeover", "Everything is new", "BLOCK", C.accent4],
 ["Login site: new account", "No history yet: code by e-mail", "STEP UP", C.accent2], ["Login site: after the code", "Now the habits are known", "ALLOW", C.accent3]].forEach(([a, t, c, k], i) => {
  const y = 1.6 + i * 0.83; card(s, 0.6, y, 6.0, 0.73); dot(s, 0.75, y + 0.14, String(i + 1), C.text2, 0.45);
  txt(s, [{ text: a, options: { bold: true, fontSize: 15, color: C.text2, breakLine: true } }, { text: t, options: { fontSize: 12 } }], { x: 1.4, y, w: 3.5, h: 0.73, valign: "middle" });
  pill(s, c, k, { x: 5.1, y: y + 0.16, w: 1.3, h: 0.42, fontSize: 13 });
});
end = shot(s, "site_login", 6.95, 1.6, 5.75, "Our login site: first login of a new account asks for the e-mailed code", "Login site showing STEP-UP for a new account and a field for the e-mailed code");
txt(s, [{ text: "Try it: ", options: { bold: true } }, { text: SITE, options: { hyperlink: { url: SITE } } }], { x: 6.95, y: end + 0.6, w: 5.75, h: 0.35, fontSize: 14 });
txt(s, "The page shows the reasons for every answer.", { x: 6.95, y: end + 1.0, w: 5.75, h: 0.35, fontSize: 14, color: C.accent5 });

// 12. security
s = add("Security", "Few open doors, few rights, encrypted data", "STUDENT 2. Each part has its own role with only the rights it needs, and there are no keys in our code. Web servers are in private subnets. Data is encrypted when it is stored. Visitors use https, and S3 refuses connections without https. Cognito keeps the passwords. One honest limit: from CloudFront to the load balancer it is still http, because we have no domain name.");
[["IAM, least privilege", C.accent2, "iam", ["3 roles, one for each part", "The loader reads 1 file and writes 1 table", "One read-only user per member"]],
 ["Encryption", C.accent3, "s3", ["Stored: S3, tables and server disks", "Moving: https for visitors; S3 refuses http", "Gap: http from CloudFront to the balancer"]],
 ["Network", C.accent1, "alb", ["Own VPC, servers in private subnets", "Servers accept only the load balancer", "No SSH port is open"]],
 ["Secrets", C.accent4, "cognito", ["No access keys in the code or GitHub", "Passwords in Cognito, codes only as hashes", "Secret header proves a visit came through CloudFront"]]].forEach(([a, c, ic, items], i) => {
  const x = 0.6 + (i % 2) * 3.8, y = 1.6 + Math.floor(i / 2) * 2.6; card(s, x, y, 3.6, 2.4); icon(s, ic, x + 0.25, y + 0.2, 0.42);
  txt(s, a, { x: x + 0.8, y: y + 0.2, w: 2.7, h: 0.42, fontSize: 17, bold: true, color: c, valign: "middle" });
  txt(s, bullets(items, 5), { x: x + 0.25, y: y + 0.8, w: 3.2, h: 1.5, fontSize: 14 });
});
end = shot(s, "iam_users", 8.2, 1.6, 4.5, "IAM: one user per member", "IAM console with three users");
shot(s, "cognito", 8.2, end + 0.45, 2.7, "Cognito: user pool of the login site", "Cognito console with user pool rba-users");

// 13. scaling, reliability, monitoring
const tl = scale.timeline, up = tl.find((r) => r.in_service === 4).second / 60;
const load = lat.reduce((a, r) => a + r.requests, 0), bad = lat.reduce((a, r) => a + r.errors, 0);
if (scale.total.errors || bad) throw new Error("the slide says 0 errors");
s = add("Scalability, Reliability and Monitoring", "Under load, AWS added two servers by itself", `STUDENT 2. We sent logins without stopping for ${scale.minutes} minutes. We started with two servers, and after ${up.toFixed(1)} minutes four were working. Nobody clicked anything, and there were zero errors. The servers are in two zones, so if one zone fails the other still answers. CloudWatch shows everything and e-mails us when something is wrong.`);
[[n(scale.total.ok), `logins in ${scale.minutes} minutes, 0 errors`], ["2 → 4", `servers after ${up.toFixed(1)} minutes`], [(lat[0].p50_ms / 1000).toFixed(2) + " s", "typical answer, over the internet"]].forEach(([a, t], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.55, 3.9, 1.2);
  txt(s, a, { x: x + 0.3, y: 1.62, w: 3.4, h: 0.65, fontSize: 30, bold: true, color: C.accent1, valign: "middle" }); txt(s, t, { x: x + 0.3, y: 2.28, w: 3.4, h: 0.35, fontSize: 14 });
});
[["Scalability", C.accent1, ["2 to 4 servers, target 300 requests per minute each", "DynamoDB and Lambda grow by themselves"]],
 ["Reliability", C.accent3, ["Two zones; broken servers are replaced", "S3 keeps old versions", "Gap: only one NAT gateway"]],
 ["Monitoring", C.accent2, ["CloudWatch dashboard and 3 log groups", "3 alarms by e-mail: many blocks, broken server, errors"]]].forEach(([a, c, items], i) => {
  const y = [2.95, 4.2, 5.6][i];
  txt(s, a, { x: 0.6, y, w: 4.9, h: 0.35, fontSize: 17, bold: true, color: c }); txt(s, bullets(items, 3), { x: 0.6, y: y + 0.37, w: 4.9, h: 0.95, fontSize: 14 });
});
end = shot(s, "dashboard_top", 5.8, 3.0, 6.9, "CloudWatch during a load test: logins per minute; servers from 2 to 4", "CloudWatch dashboard: login decisions per minute and number of web servers");
shot(s, "autoscaling_activity", 5.8, end + 0.45, 6.9, "Auto Scaling history: an alarm raised the servers from 2 to 4", "Auto Scaling activity: capacity raised from 2 to 4 by an alarm");

// 14-16. experiments
sec("Results");
// bar chart drawn from shapes (native charts render blank in Keynote)
const barChart = (s, { x, y, w, h, title, groups, series, colors, max, fmt = String, legend = true }) => {
  const k = series.length, showLegend = legend && k > 1;
  const titleH = 0.45, labelH = 0.3, catH = 0.6, legH = showLegend ? 0.4 : 0;
  const top = y + titleH + labelH, base = y + h - catH - legH, plotH = base - top;
  const cw = w / groups.length, bw = cw / (k + 1);
  txt(s, title, { x, y, w, h: titleH, fontSize: 16, bold: true, color: C.text2, valign: "middle" });
  groups.forEach((g, gi) => {
    const x0 = x + gi * cw + bw / 2;
    series.forEach((se, si) => {
      const v = se.values[gi], bh = Math.max(0, v / max * plotH), bx = x0 + si * bw;
      if (bh > 0) s.addShape(S.rect, { x: bx, y: base - bh, w: bw, h: bh, fill: { color: colors[si] }, line: { color: colors[si], width: 0 }, objectName: "Bar" });
      txt(s, fmt(v), { x: bx - 0.1, y: base - bh - labelH, w: bw + 0.2, h: labelH, fontSize: 12, align: "center", valign: "bottom", fit: "none" });
    });
    txt(s, g, { x: x + gi * cw, y: base + 0.08, w: cw, h: catH - 0.08, fontSize: 13, align: "center" });
  });
  s.addShape(S.line, { x, y: base, w, h: 0, line: { color: C.accent6, width: 1.5 }, objectName: "Baseline" });
  if (showLegend) {
    const lw = w / k, ly = y + h - legH + 0.08;
    series.forEach((se, si) => {
      const lx = x + si * lw;
      s.addShape(S.rect, { x: lx, y: ly + 0.07, w: 0.16, h: 0.16, fill: { color: colors[si] }, line: { color: colors[si], width: 0 }, objectName: "Legend key" });
      txt(s, se.name, { x: lx + 0.24, y: ly, w: lw - 0.28, h: 0.3, fontSize: 12, valign: "middle" });
    });
  }
};
const POL = [["Simple rules (baseline)", "base", "Simple"], ["Model only", "model", "Model"], ["Rules only", "rules", "Rules"], ["Model + rules (ours)", "both", "Both"]];
const pubSet = { base: KB, model: KMO, rules: KRO, both: KP }, genSet = { base: B, model: MO, rules: RO, both: P };
s = add("Experimental Setup and Evaluation Metrics", "Every guard saw the same logins, in time order", `STUDENT 3. All tests ran on an EC2 computer, reading from S3. We train on the oldest logins, choose the settings on the middle part, and test on the newest, so nothing leaks from the future. We measure two things. How many thieves are caught, higher is better. How many real users are asked for a code, lower is better. A statistics test tells us if a difference is real or luck.`);
[["Setup", C.accent1, [`EC2 ${cloud.instance_type} in Stockholm, data in S3`, "Train on old logins, set limits on the middle, test on the newest", `Test on generated data: ${nGen} thief logins; on public data: ${nPub} (${nKnown} returning, ${nFirst} first logins)`, `Generated data repeated ${nRuns} times with different seeds`]],
 ["Metrics", C.accent2, ["Detection rate: thieves caught (higher is better)", "False challenges: real logins asked for a code (lower is better)", "Block rate: logins stopped completely", "McNemar test: is the difference real or luck?"]],
 ["Guards compared", C.accent3, ["Simple rules: the baseline", "Model only: our score, no rules", "Rules only: no model", "Model + rules: ours, the one running live"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.7, 3.9, 4.4);
  txt(s, a, { x: x + 0.35, y: 2.0, w: 3.2, h: 0.45, fontSize: 22, bold: true, color: c }); txt(s, bullets(items, 10), { x: x + 0.35, y: 2.7, w: 3.3, h: 3.3 });
});
txt(s, "Accuracy is not used: almost all logins are real, so a guard that never asks would look perfect.", { x: 0.6, y: 6.35, w: 11.4, h: 0.4, italic: true, color: C.accent1 });

if (!(P.TP > B.TP && P.FP > B.FP && sig.mcnemar_exact_p < 0.05)) throw new Error("slides 15 to 19 say: more takeovers caught (significant), at the price of more MFA prompts. Rewrite them for these results.");
s = add("Results and Comparison with the Baseline (1 of 2)", "We catch more thieves, but ask more real users", `STUDENT 3. On our generated data we caught ${P.TP} of ${nGen} thieves, the simple rules ${B.TP}. The price: we ask ${pc(P.false_challenge_rate, 2)} of real logins for a code, the simple rules ${pc(B.false_challenge_rate, 2)}. That is about ${more(P.FP, B.FP).replace("x", "")} times as many. On the public data, for returning users, it is ${KP.TP} against ${KB.TP} of ${nKnown}, not significantly different. A first login is always asked for a code, so we compare returning users. There we ask ${pc(KP.FP / nKnownLegit)} of real logins, the model alone ${pc(KMO.FP / nKnownLegit)} and the simple rules ${pc(KB.FP / nKnownLegit)}: we ask everyone the simple rules ask, a new device or country, and on top the logins the model finds odd for a new IP address or network.`);
barChart(s, { x: 0.5, y: 1.55, w: 6.8, h: 4.7, title: "Thief logins caught (%), higher is better", groups: ["Public (returning users)", "Our generated data"], series: POL.map(([name, k]) => ({ name, values: [r1(pubSet[k].TP / nKnown), r1(genSet[k].detection_rate)] })), colors: [C.accent2, C.accent6, C.accent5, C.accent1], max: 110, fmt: (v) => v.toFixed(1) });
txt(s, "Real logins asked for a code, lower is better", { x: 7.6, y: 1.65, w: 5.2, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), h("Simple"), h("Model"), h("Rules"), h("Both")], ["Public (returning)", ...POL.map(([, k]) => pc(pubSet[k].FP / nKnownLegit))], ["Ours", ...POL.map(([, k]) => pc(genSet[k].false_challenge_rate, 2))]], { ...grid, fontSize: 13, x: 7.6, y: 2.15, w: 5.1, colW: [1.5, 0.9, 0.9, 0.9, 0.9], rowH: 0.5 });
txt(s, bullets([`Our data: ${P.TP} of ${nGen} thieves against ${B.TP} (${fmtP(m.uncertainty.mcnemar_exact_p)}), with ${more(P.FP, B.FP)} as many questions to real users.`, `Public, returning users: ${KP.TP} of ${nKnown} against ${KB.TP}, not significant (${fmtP(pKnown)}).`, `Blocked completely on our data: ${pc(P.block_rate_ato, 0)} of thief logins and ${pc(P.block_rate_legit, 2)} of real ones. The baseline cannot block.`], 8), { x: 7.6, y: 4.0, w: 5.1, h: 2.3, fontSize: 15 });
txt(s, `A first login has no history, so it is always asked for a code: ${nFirst} thieves and ${n(nFirstLegit)} real logins on public data.`, { x: 0.6, y: 6.45, w: 12.1, h: 0.35, fontSize: 14, italic: true, color: C.accent1 });

const SEEDP = [["Simple", "baseline"], ["Model", "modelonly"], ["Rules", "rulesonly"], ["Both", "proposed"]];
const pm = (a, d = 1) => `${(100 * a.mean).toFixed(d)} ± ${(100 * a.std).toFixed(d)}`;
s = add("Results and Comparison with the Baseline (2 of 2)", `The gain holds over ${nRuns} runs on our data`, `STUDENT 3. One run can be luck, so we made ${nRuns} different datasets. On average we caught ${pc(seeds.proposed_detection.mean)} of thieves, the simple rules ${pc(seeds.baseline_detection.mean)}. Only our guard caught ${sig.only_proposed_caught} thieves, and only the simple rules caught ${sig.only_baseline_caught}. So the gain is real on our data. The hardest thieves are targeted: they copy the victim's country. There we caught ${pc(at.targeted.proposed, 0)} and the simple rules ${pc(at.targeted.baseline, 0)}, but there are only ${at.targeted.n} of them.`);
barChart(s, { x: 0.5, y: 1.55, w: 6.6, h: 5.1, title: "Our data: caught by attack type (%)", groups: [`Phishing (${at.phishing.n})`, `Stuffing (${at.stuffing.n})`, `Targeted (${at.targeted.n})`], series: [["Simple rules", "baseline"], ["Model only", "proposed_model_only"], ["Rules only", "rules_only"], ["Model + rules", "proposed"]].map(([name, k]) => ({ name, values: ["phishing", "stuffing", "targeted"].map((a) => 100 * at[a][k]) })), colors: [C.accent2, C.accent6, C.accent5, C.accent1], max: 115, fmt: (v) => String(Math.round(v)) });
txt(s, `Our data: average of ${nRuns} runs (%)`, { x: 7.4, y: 1.65, w: 5.3, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), ...SEEDP.map(([a]) => h(a))], ["Thieves caught", ...SEEDP.map(([, k]) => pm(seeds[k + "_detection"]))], ["Real users asked", ...SEEDP.map(([, k]) => pm(seeds[k + "_fcr"], 2))]], { ...grid, fontSize: 11, x: 7.4, y: 2.15, w: 5.3, colW: [1.3, 1.0, 1.0, 1.0, 1.0], rowH: 0.6 });
const rs = m.rule_stats;
txt(s, bullets([`Same thieves, all runs: only ours caught ${sig.only_proposed_caught}, only simple rules ${sig.only_baseline_caught} (${fmtP(sig.mcnemar_exact_p)}).`, `Best rule: new country, ${rs.rule_new_country.takeovers} thieves for ${rs.rule_new_country.legit} real logins.`, `Most expensive rule: impossible travel, ${rs.rule_impossible_travel.takeovers} thieves for ${rs.rule_impossible_travel.legit} real logins.`], 8), { x: 7.4, y: 4.2, w: 5.3, h: 2.3, fontSize: 15 });

// a change we tested and did not adopt (results/experiments/ip_known_asn.json, from rba.summarize_ip_experiment)
const ipx = j("experiments/ip_known_asn.json");
if (ipx.decision !== "REJECT") throw new Error("the slide 'A change we tested and did not adopt' no longer matches results/experiments/ip_known_asn.json: decision is " + ipx.decision);
{
  const xp = ipx.datasets.public, xg = ipx.datasets.generated, xt = xp.test;
  const rb = xt.base.deployed.returning_users, rv = xt.variant.deployed.returning_users, rr = xt.base.baseline_reference.returning_users;
  const pBase = pub.by_history[KEY.base].known_user, pDep = pub.by_history[KEY.both].known_user;
  if (pBase.false_challenge_rate !== rr.false_challenge_rate || pDep.false_challenge_rate !== rb.false_challenge_rate || pDep.TP !== rb.TP) throw new Error("results/real_data/metrics.json and the experiment's base run differ");
  const pP = xt.mcnemar_variant_vs_base_deployed.returning_takeovers.exact_p, vp = xp.validation, vg = xg.validation;
  s = add("Results: a Change We Tested", "A change we tested and did not adopt", `STUDENT 3. One more thing we tried. On the public data, most extra questions to real users come from a new IP address on a network the user already knows. So we counted that clue as normal and trained again. We fixed the rule for keeping the change before we looked at the test data. It helped on the public data but was slightly worse on our data, so we did not keep it. Afterwards we looked at the test data once: on returning users, thieves caught went from ${rb.TP} to ${rv.TP} of ${rv.n_takeovers} and real users asked from ${pc(rb.false_challenge_rate)} to ${pc(rv.false_challenge_rate)}, but with so few thieves this is ${sigWord(pP)} (${fmtP(pP)}). It is an idea for future work.`);
  txt(s, bullets([
    "What we changed: a new IP address on a network the user already uses counts as normal.",
    "The rule to keep it was fixed in advance: it must help on both datasets, on validation data.",
    `Validation: public data better (real users asked ${n(vp.base.fcr_at_baseline_detection.count)} → ${n(vp.variant.fcr_at_baseline_detection.count)}), our data slightly worse (${n(vg.base.fcr_at_baseline_detection.count)} → ${n(vg.variant.fcr_at_baseline_detection.count)}). So we did not adopt it.`,
    `Test, seen once: public returning users asked ${pc(rb.false_challenge_rate)} → ${pc(rv.false_challenge_rate)}, thieves caught ${rb.TP} → ${rv.TP} of ${rv.n_takeovers}, ${fmtP(pP)}: not significant.`], 12), { x: 0.6, y: 1.75, w: 6.1, h: 4.4, fontSize: 17 });
  barChart(s, { x: 7.1, y: 1.55, w: 5.6, h: 4.7, title: "Public, returning users: real logins asked (%)", groups: ["Baseline", "Deployed now", "With change"], series: [{ name: "Real logins asked (%)", values: [r1(rr.false_challenge_rate), r1(rb.false_challenge_rate), r1(rv.false_challenge_rate)] }], colors: [C.accent2], max: 55, fmt: (v) => v.toFixed(1) + "%", legend: false });
  txt(s, "Returning users only: a first login is always asked for a code. Lower is better.", { x: 0.6, y: 6.45, w: 11.4, h: 0.35, fontSize: 14, italic: true, color: C.accent1 });
}

// 17. discussion
sec("Discussion and conclusion");
s = add("Discussion, Limitations and Future Work", "What the numbers mean, and what is still missing", `STUDENT 3. Our guard works best when it knows the user's history. That is why it helps on our data, while on the public data, for returning users, it is not significantly different from the simple rules. It is not free: it asks more real users, and the biggest reason is the impossible travel rule. Our main limits: only ${nKnown} thieves among the public returning users (${nPub} in all) and our second dataset is generated. Next we would tune the travel rule, remember trusted devices, and add our own domain name.`);
[["Discussion", C.accent1, ["Behaviour needs history: a clear gain on our data, no significant difference on public data", `On our data, the rules added to the model: ${sgn(P.TP - MO.TP)} thieves caught, but ${sgn(P.FP - MO.FP)} real logins asked`, "The learned score can be tuned; a simple rule cannot", "Every answer has a reason people can read"]],
 ["Limitations", C.accent4, [`Only ${nKnown} thieves among public returning users (${nPub} in the test)`, "Our second dataset is generated, not real", "The new-user rule and the lockout never fire in our data; we checked them by tests and in the demo", "SES sandbox: codes go only to registered e-mails"]],
 ["Future work", C.accent3, ["Tune the impossible-travel rule", "Remember trusted devices with a cookie", "Own domain name: https all the way", "Codes by app or SMS", "Secrets Manager and a second NAT gateway"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.6, 3.9, 5.0);
  txt(s, a, { x: x + 0.35, y: 1.85, w: 3.2, h: 0.45, fontSize: 22, bold: true, color: c }); txt(s, bullets(items, 10), { x: x + 0.35, y: 2.5, w: 3.3, h: 4.0 });
});

// 18. conclusion
s = add("Conclusion", "A working login guard, live on AWS", `STUDENT 1. To finish: we built a login guard that really works on AWS, and it grew by itself under load. On our data it caught ${P.TP} of ${nGen} thieves against ${B.TP}. It costs more questions to real users, and on public data, for returning users, it is not significantly different from the simple rules. Every answer comes with a reason. Thank you. We are ready for your questions.`);
[[pc(P.detection_rate), `of thieves caught on our data, against ${pc(B.detection_rate)} for simple rules`, C.accent1], [pc(P.false_challenge_rate, 2), `of real logins asked for a code, against ${pc(B.false_challenge_rate, 2)}: the price we pay`, C.accent2], ["2 → 4", `servers under load, with 0 errors in ${n(scale.total.ok)} logins`, C.accent3]].forEach(([a, t, c], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.7, 3.9, 2.3);
  txt(s, a, { x: x + 0.35, y: 1.9, w: 3.3, h: 0.9, fontSize: 40, bold: true, color: c, valign: "middle" }); txt(s, t, { x: x + 0.35, y: 2.85, w: 3.3, h: 1.0 });
});
txt(s, bullets(["We met our objectives: score every login, compare fairly, run it on AWS.", `Public data, returning users: not significantly different from the simple rules (${KP.TP} against ${KB.TP} of ${nKnown}).`, "Our guard adds a score we can adjust, a block, a lockout and a reason for every answer."], 10), { x: 0.6, y: 4.5, w: 12, h: 1.5, fontSize: 18 });
txt(s, "Thank you. Any questions?", { x: 0.6, y: 6.2, w: 11.4, h: 0.5, fontSize: 22, bold: true, color: C.text2 });

// 19. references
s = add("References", "References", "Not spoken. Keep this slide ready for questions about sources.");
const REFS = ["D. Freeman et al., “Who are you? A statistical approach to measuring user authenticity,” NDSS, 2016.",
 "S. Wiefling, L. Lo Iacono, M. Dürmuth, “Is this really you? An empirical study on risk-based authentication applied in the wild,” IFIP SEC, 2019.",
 "S. Wiefling et al., “Pump up password security! Evaluating and enhancing risk-based authentication on a real-world large-scale online service,” ACM TOPS, vol. 26, no. 1, 2023.",
 "S. Rose et al., “Zero trust architecture,” NIST SP 800-207, 2020.",
 "R. Ward, B. Beyer, “BeyondCorp: A new approach to enterprise security,” ;login:, vol. 39, no. 6, 2014.",
 "Amazon Web Services, “Advanced security with threat protection,” Amazon Cognito Developer Guide, 2026.",
 "S. Wiefling et al., Login Data Set for Risk-Based Authentication, Zenodo, 2022, doi: 10.5281/zenodo.6782156.",
 "J.-P. Makowski, D. Pöhn, “Evaluation of real-world risk-based authentication at online services revisited: Complexity wins,” ARES, 2023.",
 "V. Unsel et al., “Risk-based authentication for OpenStack: A fully functional implementation and guiding example,” ACM CODASPY, 2023.",
 "K. Sasikumar, S. Nagarajan, “A hybrid machine learning and explainable AI framework for optimizing risk-based authentication,” PLOS ONE, vol. 21, no. 5, 2026.",
 "Z. Ombiro, “Friction control for risk-based authentication: The price of the guarantee in poisoned events,” arXiv:2612.09077, 2026 (preprint)."];
s.addTable(REFS.map((t, i) => [{ text: `[${i + 1}]`, options: { bold: true, color: C.accent1 } }, t]), { x: 0.6, y: 1.45, w: 12.1, colW: [0.6, 11.5], fontSize: 13, color: C.text1, valign: "middle", rowH: 0.46, margin: [0, 0.05, 0, 0.05], border: { type: "none" } });

// pptxgenjs always writes the "Office" colours: put our colours into ppt/theme/theme1.xml (the shapes use theme colours)
async function applyTheme(file) {
  const JSZip = require("jszip");
  const zip = await JSZip.loadAsync(fs.readFileSync(file));
  const name = "ppt/theme/theme1.xml";
  const c = THEME.colors;
  const scheme = `<a:clrScheme name="${THEME.name}">` + ["dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"]
    .map((k) => `<a:${k}><a:srgbClr val="${c[k]}"/></a:${k}>`).join("") + "</a:clrScheme>";
  const xml = (await zip.file(name).async("string")).replace(/<a:clrScheme[\s\S]*?<\/a:clrScheme>/, scheme).replace('name="Office Theme"', `name="${THEME.name}"`);
  zip.file(name, xml);
  Object.keys(zip.files).filter((k) => zip.files[k].dir).forEach((k) => delete zip.files[k]); // folder entries can stop cloud editors from opening the file
  fs.writeFileSync(file, await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
}
const out = process.env.SLIDES_OUT || path.join(__dirname, "CS489_Phase2_Slides.pptx");
pres.writeFile({ fileName: out }).then(async () => {
  if (process.env.APPLY_THEME) await require(process.env.APPLY_THEME).applyTheme(out, THEME);
  else await applyTheme(out);
  console.log("wrote", out);
});
