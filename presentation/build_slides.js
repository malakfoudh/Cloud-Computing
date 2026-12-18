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
const title = { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.45, w: 12.1, h: 0.9, fontSize: 32, bold: true, color: C.text2, align: "left", valign: "middle", margin: 0 }, text: "" } };
pres.defineSlideMaster({ title: "CONTENT", background: { color: C.background1 }, objects: [title], slideNumber: num(C.accent5) });
pres.defineSlideMaster({ title: "DARK", background: { color: C.text2 }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 1.7, w: 11.7, h: 1.9, fontSize: 42, bold: true, color: C.background1, align: "left", valign: "bottom", margin: 0 }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.85, w: 11.7, h: 0.9, fontSize: 20, color: C.accent6, align: "left", valign: "top", margin: 0 }, text: "" } }] });

let section;
const sec = (t) => { section = t; pres.addSection({ title: t }); };
const add = (t, notes, master = "CONTENT") => {
  const s = pres.addSlide({ masterName: master, sectionTitle: section });
  s.addText(t, { placeholder: "title" }); s.addNotes(named(notes)); return s;
};
const txt = (s, t, o) => s.addText(t, { isTextBox: true, margin: 0, color: C.text1, fontSize: 16, valign: "top", ...o });
const card = (s, x, y, w, h, color = C.background2) => s.addShape(S.roundRect, { x, y, w, h, rectRadius: 0.1, fill: { color }, line: { color, width: 0 }, objectName: "Card" });
const dot = (s, x, y, label, color, d = 0.6) => s.addText(label, { shape: S.ellipse, x, y, w: d, h: d, fill: { color }, color: C.background1, bold: true, fontSize: 18, align: "center", valign: "middle", margin: 0 });

// 1
sec("Introduction");
let s = add("Risk-Adaptive Authentication\nfor Zero-Trust Cloud Access", `STUDENT 1. Hello, we are ${team.map((t) => t.name).join(", ")}. Our project is a smart guard for login pages. It checks harder only when a login looks risky. It runs on Amazon Web Services.`, "DARK");
s.addText("Using user behaviour analytics on AWS", { placeholder: "body" });
txt(s, team.map((t) => t.name).join("   ·   "), { x: 0.8, y: 5.6, w: 11.7, h: 0.4, color: C.background1, fontSize: 18 });
txt(s, "CS489 Phase 2   ·   MSA University   ·   December 2026", { x: 0.8, y: 6.1, w: 11.7, h: 0.4, color: C.accent6, fontSize: 14 });

// 2
s = add("A correct password does not prove it is you", "STUDENT 1. Passwords get stolen every day. If a website only checks the password, a thief gets in. If it asks everyone for a phone code every time, real users get annoyed. Zero trust means: never trust a login automatically, check every one. We want strong security without annoying people.");
[["1", "Password only", "A thief with a stolen password walks straight in.", C.accent4],
 ["2", "Phone code every time", "Safe, but real users are interrupted at every login.", C.accent2],
 ["3", "Our idea", "Check every login quietly. Ask for more proof only when it looks risky.", C.accent3]].forEach(([k, h, t, c], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.9, 3.8, 3.5); dot(s, x + 0.35, 2.25, k, c);
  txt(s, h, { x: x + 0.35, y: 3.1, w: 3.1, h: 0.45, fontSize: 20, bold: true, color: C.text2 });
  txt(s, t, { x: x + 0.35, y: 3.7, w: 3.1, h: 1.4, fontSize: 16 });
});
txt(s, "Project goal: catch stolen accounts while challenging very few real users.", { x: 0.6, y: 5.9, w: 12, h: 0.5, fontSize: 18, italic: true, color: C.accent1 });

// 3
sec("Approach");
s = add("Every login gets a risk score and one of three answers", "STUDENT 3. After the password is correct, our system compares the login with how this user normally behaves. It gives a risk score. Low risk: allow. Medium risk: ask for extra proof, for example a phone code. That is called step up. Very high risk, or too many wrong passwords: block. A few hard rules can also raise the answer, we show them on the next slides.");
card(s, 0.6, 2.5, 3.3, 2.6); txt(s, "Login", { x: 0.95, y: 2.75, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.text2 });
txt(s, ["Network (IP)", "Country", "Device and browser", "Time of day"].map((t, i, a) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < a.length - 1, paraSpaceAfter: 4 } })), { x: 0.95, y: 3.25, w: 2.8, h: 1.6 });
s.addShape(S.rightArrow, { x: 4.1, y: 3.6, w: 0.6, h: 0.4, fill: { color: C.accent6 }, line: { color: C.accent6, width: 0 } });
card(s, 4.9, 2.5, 3.3, 2.6, C.text2); txt(s, "Risk score", { x: 5.25, y: 2.75, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.background1 });
txt(s, "How unusual is this login for this user? Then a few hard rules.", { x: 5.25, y: 3.25, w: 2.7, h: 1.4, color: C.background1 });
s.addShape(S.rightArrow, { x: 8.4, y: 3.6, w: 0.6, h: 0.4, fill: { color: C.accent6 }, line: { color: C.accent6, width: 0 } });
[["ALLOW", "Looks normal", C.accent3], ["STEP UP", "Ask for extra proof", C.accent2], ["BLOCK", "Looks like a thief", C.accent4]].forEach(([h, t, c], i) => {
  const y = 1.95 + i * 1.3;
  s.addText([{ text: h, options: { bold: true, fontSize: 20, breakLine: true } }, { text: t, options: { fontSize: 14 } }], { shape: S.roundRect, rectRadius: 0.1, x: 9.2, y, w: 3.5, h: 1.1, fill: { color: c }, color: C.background1, align: "center", valign: "middle", margin: 4 });
});

// 4
s = add("Simple rules against a guard that weighs all clues", "STUDENT 3. The baseline is a simple rule: is the country new, or is the device new? Our approach looks at all clues together. Behaviour clues ask how unusual something is for this user. Context clues look at the situation, like how fast the user would have travelled, or many accounts on one IP. A machine learning model, logistic regression, learned how important each clue is. It found that some clues, like impossible travel and wrong passwords before, did not help on our data, so their weight in the model became zero; impossible travel is now a hard rule instead. The strongest clues are a new network and a new provider. We force the weights to be positive, so a suspicious clue can never lower the risk. On top of the model we put a few hard rules, next slide.");
card(s, 0.6, 1.8, 4.6, 4.6); txt(s, "Baseline: simple guard", { x: 0.95, y: 2.1, w: 4, h: 0.4, fontSize: 20, bold: true, color: C.accent2 });
txt(s, ["New country?", "New device?", "First login?"].map((t, i) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < 2, paraSpaceAfter: 8 } })), { x: 0.95, y: 2.75, w: 3.9, h: 1.5, fontSize: 18 });
txt(s, "Any yes: ask for extra proof. It can never block.", { x: 0.95, y: 4.9, w: 3.9, h: 1.0 });
card(s, 5.6, 1.8, 7.1, 4.6); txt(s, "Proposed: smart guard", { x: 5.95, y: 2.1, w: 6.4, h: 0.4, fontSize: 20, bold: true, color: C.accent1 });
const col = (h, items, x) => { txt(s, h, { x, y: 2.75, w: 3.0, h: 0.35, bold: true }); txt(s, items.map((t, i) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < items.length - 1, paraSpaceAfter: 5 } })), { x, y: 3.2, w: 3.0, h: 1.6 }); };
col("Unusual for this user?", ["Network and ISP", "Country", "Browser and device", "Time of day"], 5.95);
col("Suspicious situation?", ["Travel speed since last login", "Many accounts on one IP", "Long time since last login"], 9.3);
txt(s, "Logistic regression learns how much each clue counts and gives one score. A suspicious clue can never lower the risk. Hard rules go on top (next slide).", { x: 5.95, y: 5.0, w: 6.4, h: 1.2 });

// 5
s = add("Hard rules sit on top and can only raise the answer", `STUDENT 3. The model is learned from data, but some cases must never depend on a learned weight. So we added hard rules. A new user has no history, so we ask for a code. A country never seen for this account asks for a code. So does a browser family or system never used on the account, a new device. A new version of the same browser does not count. We chose new device and not new IP, because real users change their IP all the time, at home, in a cafe or on the phone network, and a new IP rule would disturb many more real users. Travel faster than ${kmh} kilometres per hour is impossible, so we ask for a code. After ${lk.failures} wrong passwords in an hour the account is locked for ${lk.lock_s / 60} minutes. A rule can only raise the answer, never lower it. The time always comes from the server clock, a time sent by the browser is ignored, and every answer carries the reasons. Two thresholds are set on the validation data. The step up threshold, ${th.step_up.toFixed(2)}, makes the model ask for a code as often as the baseline does. The block threshold, ${th.block.toFixed(2)}, is set so that no real login in the validation data is blocked. A thief who is no longer blocked still gets a code, so we do not lose any detection. In the test, ${pc(P.block_rate_ato, 0)} of the thieves were blocked and ${pc(P.block_rate_legit, 2)} of real logins.`);
[["New user", "No history yet for this account", "MFA", C.accent2], ["New country", "Country never seen for this account", "MFA", C.accent2],
 ["New device", "Browser family or system never used on the account", "MFA", C.accent2],
 ["Impossible travel", `Faster than ${kmh} km/h since the last login`, "MFA", C.accent2], ["Lockout", `${lk.failures} wrong passwords in ${lk.window_s / 3600} hour`, `BLOCK ${lk.lock_s / 60} MIN`, C.accent4]].forEach(([a, b, c, k], i) => {
  const x = 0.6 + i * 2.45; card(s, x, 1.65, 2.3, 2.45);
  txt(s, a, { x: x + 0.2, y: 1.85, w: 1.95, h: 0.4, fontSize: 16, bold: true, color: C.text2 });
  txt(s, b, { x: x + 0.2, y: 2.3, w: 1.95, h: 1.0, fontSize: 13 });
  s.addText(c, { shape: S.roundRect, rectRadius: 0.1, x: x + 0.2, y: 3.4, w: 1.9, h: 0.5, fill: { color: k }, color: C.background1, bold: true, fontSize: 14, align: "center", valign: "middle", margin: 0 });
});
card(s, 0.6, 4.3, 12.1, 2.55);
txt(s, bullets([
  "A rule can only raise the model's answer, never lower it. Time comes from the server clock only. Every answer lists its reasons.",
  "New device, not new IP: real users change IP all the time, so a new-IP rule would disturb far more real logins.",
  `Step-up threshold ${th.step_up.toFixed(2)}: set on validation so the model asks as often as the baseline.`,
  `Block threshold ${th.block.toFixed(2)}: set so no real login in validation is blocked. A thief who is not blocked still gets MFA.`,
  `In the test: ${pc(P.block_rate_ato, 0)} of thief logins blocked, ${pc(P.block_rate_legit, 2)} of real logins.`], 8), { x: 0.9, y: 4.5, w: 11.5, h: 2.2, fontSize: 16 });

// 6
sec("Cloud system");
s = add("The whole system runs on AWS", "STUDENT 2. Orange numbers are a live login. The visitor reaches CloudFront, which gives us https and tells us the visitor's country, city and network. CloudFront passes the request to the load balancer. The load balancer sends the login to one of our web servers. The server reads the user's habits from DynamoDB, calculates the risk and answers. The login site keeps accounts and passwords in Amazon Cognito, and sends the step up code by e-mail with Amazon SES; only our web servers talk to them. Blue letters are the training work. A bigger EC2 computer gets the data, trains and tests, saves everything in S3 and turns itself off. When a new model is saved, a Lambda function copies the user habits into DynamoDB. One CloudFormation file builds the system.");
s.addImage({ path: path.join(ROOT, "docs/architecture.png"), x: 0.5, y: 1.45, w: 6.6, h: 5.65, altText: "Architecture diagram: CloudFront, VPC with two zones, load balancer, Auto Scaling web servers, EC2 batch worker, S3, Lambda, DynamoDB tables, Cognito, SES and CloudWatch" });
[["CloudFront", "https for visitors; adds their country, city and network"], ["EC2 web servers", "Two small t3.micro computers answer logins"], ["EC2 batch worker", `One ${cloud.instance_type} trains and tests, then turns off`], ["S3", "Stores data, results and the model"], ["DynamoDB and Lambda", "User habits and decisions; Lambda loads new habits"], ["Cognito and SES", "Accounts and passwords; e-mails the step up code"], ["CloudWatch", "Dashboard, logs and alarms by e-mail"]].forEach(([h, t], i) => {
  const y = 1.45 + i * 0.8;
  txt(s, [{ text: h, options: { bold: true, fontSize: 16, color: C.accent1, breakLine: true } }, { text: t, options: { fontSize: 13 } }], { x: 7.6, y, w: 5.1, h: 0.75 });
});

// 7
s = add("Only CloudFront and the load balancer face the internet", "STUDENT 2. Our network has two zones, like two buildings. If one building has a problem, web servers in the other one still work. The web servers are in private subnets, so nobody on the internet can reach them directly. Each part has its own role with only the rights it needs, and there are no keys in our code. The login site needs a secret header that only CloudFront adds, so nobody can fake the location headers by calling the load balancer directly. Passwords are kept by Amazon Cognito, not by our code, and the public decision API refuses accounts of the login site, so the e-mailed code cannot be skipped. Honest limits: the e-mail service is in the SES sandbox, so it sends only to verified addresses, our account type does not allow console passwords for the three member users, we have no own domain name, so https uses the CloudFront default certificate, and the older demo page is still http.");
[["Network", C.accent1, ["Own VPC in Stockholm, in 2 zones", "Web servers in private subnets", "Only CloudFront and load balancer port 80 are public", "No SSH port is open"]],
 ["Access", C.accent2, ["3 roles, each with only the rights it needs", "No keys in the code", "Site calls need CloudFront's secret header (X-Origin-Verify)", "One read-only user per member"]],
 ["Data", C.accent3, ["S3 bucket is private", "Disks, S3 and tables are encrypted", "Passwords kept by Amazon Cognito", "Old login records delete themselves"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.75, 3.8, 4.1);
  txt(s, a, { x: x + 0.3, y: 2.0, w: 3.2, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, bullets(items, 10), { x: x + 0.3, y: 2.65, w: 3.25, h: 3.0 });
});
txt(s, "Still missing: our own domain name (https uses the CloudFront certificate), SES production access (sandbox), and the old demo page is still http.", { x: 0.6, y: 6.2, w: 11.4, h: 0.4, color: C.accent5 });

// 8
s = add("The login site: what is captured, and where", "STUDENT 1. Besides the scenario page we built a real sign up and login site. You make an account with a user name, an e-mail address and a password. The account and password are kept in Amazon Cognito, and only our server talks to it. The browser tells us the position, if you allow it, and the browser, system and device type. The server adds the time from its own clock, and the IP address, network, country and city from the CloudFront headers. The page cannot send these, so a thief cannot fake them. This is why we need https: browsers share their position only on https. When the answer is step up, our server sends a six digit code to the user's e-mail with Amazon SES. The code is never shown on the page. The e-mail service is in the sandbox, so it sends only to addresses we verified first.");
[["From your device", C.accent1, ["Latitude and longitude (browser location; if refused, the position of your network)", "Browser and its version", "Operating system", "Device type"]],
 ["From the server", C.accent2, ["Time: the server clock, a time sent by the page is ignored", "IP address and network (ASN)", "Country and city", "All from CloudFront headers, never from the page"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.65, 5.9, 3.2);
  txt(s, a, { x: x + 0.35, y: 1.85, w: 5.2, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, bullets(items, 7), { x: x + 0.35, y: 2.4, w: 5.25, h: 2.4, fontSize: 15 });
});
[["Sign up", "account in Amazon Cognito"], ["Log in", "password in Cognito, then risk score"], ["Decision", "ALLOW, STEP UP or BLOCK, with reasons"], ["E-mail code", "sent by Amazon SES, not shown"], ["Lockout", `${lk.failures} wrong passwords: ${lk.lock_s / 60} min`]].forEach(([a, b], i) => {
  const x = 0.6 + i * 2.45;
  s.addText([{ text: a, options: { bold: true, fontSize: 16, breakLine: true } }, { text: b, options: { fontSize: 12 } }], { shape: S.roundRect, rectRadius: 0.1, x, y: 5.1, w: 2.25, h: 1.05, fill: { color: C.text2 }, color: C.background1, align: "center", valign: "middle", margin: 4 });
});
txt(s, "Why CloudFront: browsers share their position only on https. It also adds a secret header, so the site works only through it.", { x: 0.6, y: 6.35, w: 11.4, h: 0.4, fontSize: 14, color: C.accent5 });

// 9
s = add("We tested on two datasets", `STUDENT 1. The first dataset is public. Researchers made it from real logins of an online service in Norway and changed it to protect people. The full file has ${(file.logins / 1e6).toFixed(0)} million logins but only ${file.takeover_logins} are marked as thieves. We used all the users with a thief and 100 thousand random users. The second dataset we generated ourselves, because the public one has few thieves and most users log in only a few times. In both, we trained on the oldest part and tested on the newest part.`);
[["Public data", C.accent1, pds, "Made by researchers from real logins", ["Half of the users have 2 successful logins or fewer", `Our sample of a file with ${(file.logins / 1e6).toFixed(0)} million logins`]],
 ["Our generated data", C.accent2, ds, "Made by our program on EC2", ["Long history: 120 days for each user", "3 attacks: stuffing, phishing, targeted"]]].forEach(([a, c, d, sub, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.7, 5.9, 4.4);
  txt(s, a, { x: x + 0.4, y: 1.95, w: 5.1, h: 0.45, fontSize: 22, bold: true, color: c }); txt(s, sub, { x: x + 0.4, y: 2.45, w: 5.1, h: 0.35, fontSize: 14, color: C.accent5 });
  [[n(d.rows), "logins"], [n(d.users), "users"], [n(d.ato_logins), "by thieves"]].forEach(([v, l], k) => {
    const q = x + 0.4 + [0, 2.15, 3.8][k];
    txt(s, v, { x: q, y: 3.0, w: 2.0, h: 0.6, fontSize: 28, bold: true, color: C.text2, valign: "middle" }); txt(s, l, { x: q, y: 3.6, w: 1.6, h: 0.35, fontSize: 14 });
  });
  txt(s, bullets(items, 8), { x: x + 0.4, y: 4.4, w: 5.1, h: 1.4 });
});
txt(s, "Both are stored in S3. Split by time: train on the oldest logins, test on the newest.", { x: 0.6, y: 6.4, w: 11.4, h: 0.4, fontSize: 14, color: C.accent5 });

// 10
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
const h = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text2 } } });
const grid = { fontSize: 14, color: C.text1, valign: "middle", border: { type: "solid", pt: 0.75, color: C.accent6 } };
const POL = [["Simple rules (baseline)", "base", "Simple"], ["Model only", "model", "Model"], ["Rules only", "rules", "Rules"], ["Model + rules (ours)", "both", "Both"]];
const pubSet = { base: VB, model: VMO, rules: VRO, both: VP }, genSet = { base: B, model: MO, rules: RO, both: P };
const firstShare = pub.uncertainty.first_login.baseline.legit / pub.uncertainty.all.baseline.legit;
s = add("Four ways to guard a login: what each catches and costs", `STUDENT 3. We compare four guards on both datasets. The simple rules, our model alone, the hard rules alone, and the model with the rules, which is what runs live. The model is set to ask for a code about as often as the simple rules do. On the public data the model with rules caught ${VP.TP} of ${nPub} thieves and the simple rules caught ${VB.TP}. The simple rules challenge ${pc(VB.false_challenge_rate)} of real logins, our guard ${pc(VP.false_challenge_rate)}. Many people log in for the first time there, ${pc(firstShare, 0)} of the real logins, so there is no history and both guards must ask. On our own data we caught ${P.TP} of ${nGen} against ${B.TP}, and we challenged ${pc(P.false_challenge_rate, 2)} of real logins against ${pc(B.false_challenge_rate, 2)}. The model alone caught ${MO.TP}, the hard rules alone ${RO.TP}. We show everything, also where it is not better.`);
barChart(s, { x: 0.5, y: 1.55, w: 6.8, h: 4.6, title: "Thief logins caught (%), higher is better", groups: ["Public data", "Our generated data"], series: POL.map(([name, k]) => ({ name, values: [r1(pubSet[k].detection_rate), r1(genSet[k].detection_rate)] })), colors: [C.accent2, C.accent6, C.accent5, C.accent1], max: 110, fmt: (v) => v.toFixed(1) });
txt(s, "Real logins challenged, lower is better", { x: 7.6, y: 1.65, w: 5.2, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), h("Simple"), h("Model"), h("Rules"), h("Both")], ["Public", ...POL.map(([, k]) => pc(pubSet[k].false_challenge_rate))], ["Ours", ...POL.map(([, k]) => pc(genSet[k].false_challenge_rate, 2))]], { ...grid, fontSize: 13, x: 7.6, y: 2.15, w: 5.1, colW: [0.9, 1.05, 1.05, 1.05, 1.05], rowH: 0.55 });
txt(s, bullets([`Public data: ours ${VP.TP}, simple ${VB.TP} of ${nPub} thieves (${fmtP(pub.uncertainty.mcnemar_exact_p)}).`, `Our data: ours ${P.TP}, simple ${B.TP} of ${nGen} thieves.`, `Ours asks ${more(P.FP, B.FP)} as many real users on our data, ${more(VP.FP, VB.FP)} on public data.`], 8), { x: 7.6, y: 4.1, w: 5.1, h: 2.0, fontSize: 15 });
txt(s, `One reason on public data: ${Math.round(100 * firstShare)} in 100 real logins is a first login, so there is no history to compare.`, { x: 0.6, y: 6.35, w: 11.4, h: 0.4, italic: true, color: C.accent1 });

// 11
const RULES = [["New country", "rule_new_country"], ["New device", "rule_new_device"], ["Impossible travel", "rule_impossible_travel"], ["New user", "rule_new_user"], ["Lockout", "locked"]];
const quiet = RULES.filter(([, k]) => [m].every((d) => d.rule_stats[k].takeovers + d.rule_stats[k].legit === 0)).map(([a]) => a);
const rs = m.rule_stats, vrs = pub.rule_stats;
if (quiet.join() !== "New user,Lockout") throw new Error("the rules slide says new user and lockout never fire in the generated test data: " + JSON.stringify({ quiet }));
s = add("Each rule has a price: new country is cheap, travel is not", `STUDENT 3. We counted what each rule alone catches and how many real users it disturbs. On our data the new country rule flagged ${rs.rule_new_country.takeovers} thief logins and disturbed ${rs.rule_new_country.legit} real logins. That is a good deal. The new device rule flagged ${rs.rule_new_device.takeovers} thief logins and disturbed ${rs.rule_new_device.legit} real logins; it is the one that helps against targeted attackers who copy the victim's country. The impossible travel rule flagged ${rs.rule_impossible_travel.takeovers} thief logins but disturbed ${rs.rule_impossible_travel.legit} real logins, because a position from the network is noisy. That is expensive. On our data the new user rule and the lockout never fire: no thief logs in as a first login and nobody types five wrong passwords. On the public data they do fire, but mostly on real users: the new user rule flagged ${vrs.rule_new_user.takeovers} thief logins and ${n(vrs.rule_new_user.legit)} real first logins, and the lockout stopped ${vrs.locked.legit} real logins and ${vrs.locked.takeovers} thief logins. So we show their value with tests and in the live demo. On the public data the new country rule flagged ${vrs.rule_new_country.takeovers} and disturbed ${n(vrs.rule_new_country.legit)}.`);
barChart(s, { x: 0.5, y: 1.55, w: 6.8, h: 4.6, title: "Our data: what each rule flags", groups: RULES.map(([a]) => a), series: [["Thief logins flagged", "takeovers"], ["Real logins challenged", "legit"]].map(([name, k]) => ({ name, values: RULES.map(([, key]) => rs[key][k]) })), colors: [C.accent1, C.accent2], max: Math.ceil(1.15 * Math.max(...RULES.map(([, k]) => Math.max(rs[k].takeovers, rs[k].legit)))), fmt: (v) => String(Math.round(v)) });
txt(s, "Public data: what each rule flags", { x: 7.6, y: 1.65, w: 5.2, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), h("Thieves"), h("Real")], ...RULES.map(([a, k]) => [a, n(vrs[k].takeovers), n(vrs[k].legit)])], { ...grid, x: 7.6, y: 2.15, w: 5.1, colW: [2.5, 1.3, 1.3], rowH: 0.42 });
txt(s, bullets([`New country: ${rs.rule_new_country.takeovers} thieves for ${rs.rule_new_country.legit} real logins (our data).`, `New device: ${rs.rule_new_device.takeovers} thieves for ${rs.rule_new_device.legit} real logins.`, `Impossible travel: ${rs.rule_impossible_travel.takeovers} thieves for ${rs.rule_impossible_travel.legit} real logins.`, `New user and lockout: silent on our data; on public data mostly real users (${n(vrs.rule_new_user.legit)} first logins, ${vrs.locked.legit} lockouts).`], 8), { x: 7.6, y: 4.85, w: 5.1, h: 1.9, fontSize: 13 });
txt(s, "Logins flagged by each rule alone. The rules can overlap, so the rows do not add up.", { x: 0.6, y: 6.35, w: 6.8, h: 0.4, fontSize: 13, color: C.accent5 });

// 12
const SEEDP = [["Simple", "baseline"], ["Model", "modelonly"], ["Rules", "rulesonly"], ["Both", "proposed"]];
const pm = (a, d = 1) => `${(100 * a.mean).toFixed(d)} ± ${(100 * a.std).toFixed(d)}`;
s = add(sig.mcnemar_exact_p < 0.05 ? `Over ${nRuns} runs, model + rules catch more takeovers` : `Over ${nRuns} runs, the gain is not significant`, `STUDENT 3. This slide is only about our generated data. One run can be luck, so we made ${nRuns} different datasets. On average the model with rules caught ${pc(seeds.proposed_detection.mean)} of thieves against ${pc(seeds.baseline_detection.mean)} for the simple rules, and challenged ${pc(seeds.proposed_fcr.mean, 2)} of real logins against ${pc(seeds.baseline_fcr.mean, 2)}. For the same thieves, over all runs, only our guard caught ${sig.only_proposed_caught} and only the simple rules caught ${sig.only_baseline_caught}. The McNemar test gives ${fmtP(sig.mcnemar_exact_p)}, so the gain is ${sigWord(sig.mcnemar_exact_p)} when we pool all runs. In the main run alone it is ${sigWord(m.uncertainty.mcnemar_exact_p)}, ${fmtP(m.uncertainty.mcnemar_exact_p)}. For targeted attacks, where the thief copies the victim's country and device, all guards catch about half or less. There were only ${at.targeted.n} of these in the test, so this number is uncertain.`);
barChart(s, { x: 0.5, y: 1.55, w: 6.6, h: 5.1, title: "Our data: caught by attack type (%)", groups: [`Phishing (${at.phishing.n})`, `Stuffing (${at.stuffing.n})`, `Targeted (${at.targeted.n})`], series: [["Simple rules", "baseline"], ["Model only", "proposed_model_only"], ["Rules only", "rules_only"], ["Model + rules", "proposed"]].map(([name, k]) => ({ name, values: ["phishing", "stuffing", "targeted"].map((a) => r1(at[a][k])) })), colors: [C.accent2, C.accent6, C.accent5, C.accent1], max: 115, fmt: (v) => String(Math.round(v)) });
txt(s, `Our data: average of ${nRuns} runs (%)`, { x: 7.4, y: 1.65, w: 5.3, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), ...SEEDP.map(([a]) => h(a))],
  ["Thieves caught", ...SEEDP.map(([, k]) => pm(seeds[k + "_detection"]))],
  ["Real challenged", ...SEEDP.map(([, k]) => pm(seeds[k + "_fcr"], 2))]], { ...grid, fontSize: 11, x: 7.4, y: 2.15, w: 5.3, colW: [1.3, 1.0, 1.0, 1.0, 1.0], rowH: 0.6 });
txt(s, bullets([`All runs, same thieves: only ours caught ${sig.only_proposed_caught}, only simple rules ${sig.only_baseline_caught} (${fmtP(sig.mcnemar_exact_p)}).`, `Main run alone: ${m.uncertainty.takeovers_only_proposed_caught} against ${m.uncertainty.takeovers_only_baseline_caught}, ${sigWord(m.uncertainty.mcnemar_exact_p)} (${fmtP(m.uncertainty.mcnemar_exact_p)}).`, "Copycats use the victim's country and device, so they leave few clues."], 8), { x: 7.4, y: 4.0, w: 5.3, h: 2.6, fontSize: 15 });

// 13
if (!(P.TP > B.TP && P.FP > B.FP)) throw new Error("slides 13 and 17 say: more takeovers caught, at the price of more MFA prompts. Rewrite them for these results.");
s = add("What the numbers mean: more caught, at a price", `STUDENT 3. To be honest about the results. First, the model with the rules catches more thieves than the simple rules. Pooled over ${nRuns} runs this is ${sigWord(sig.mcnemar_exact_p)}, and in the main run alone it is ${sigWord(m.uncertainty.mcnemar_exact_p)}. Second, the price: our guard asks real users for a code ${more(P.FP, B.FP)} as often on our data, ${pc(P.false_challenge_rate, 2)} of logins against ${pc(B.false_challenge_rate, 2)}. Third, the hard rules on top of the model add ${sgn(P.TP - MO.TP)} caught thieves and ${sgn(P.FP - MO.FP)} challenged real logins. The rules give guarantees and readable reasons, and the model gives the score. Fourth, the new user rule and the lockout never fire in our generated data, and on the public data they fire mostly on real users, so the data cannot show their security value. We checked them with tests and we show them in the live demo. On the public data there are only ${nPub} thieves, so we cannot say much there.`);
[["More thieves caught", C.accent1, [`Our data, ${nRuns} runs pooled: ${sig.only_proposed_caught} thieves only ours caught, ${sig.only_baseline_caught} only the simple rules`, `Pooled: ${sigWord(sig.mcnemar_exact_p)} (${fmtP(sig.mcnemar_exact_p)}). Main run alone: ${sigWord(m.uncertainty.mcnemar_exact_p)} (${fmtP(m.uncertainty.mcnemar_exact_p)})`]],
 ["More prompts for real users", C.accent2, [`${more(P.FP, B.FP)} as many MFA prompts on our data: ${pc(P.false_challenge_rate, 2)} against ${pc(B.false_challenge_rate, 2)} of real logins`, `Public data: ${pc(VP.false_challenge_rate)} against ${pc(VB.false_challenge_rate)}`]],
 ["What the rules add", C.accent5, [`Added to the model (our data): thieves caught ${sgn(P.TP - MO.TP)}, real logins challenged ${sgn(P.FP - MO.FP)}`, "Guaranteed behaviour and a readable reason for every answer"]],
 ["What the data cannot show", C.accent4, ["New user and lockout: silent on our data, mostly real users on public data", `Only ${nPub} thieves in the public test`, "Checked by tests and in the live demo instead"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + (i % 2) * 6.2, y = 1.65 + Math.floor(i / 2) * 2.7; card(s, x, y, 5.9, 2.5);
  txt(s, a, { x: x + 0.35, y: y + 0.2, w: 5.2, h: 0.4, fontSize: 20, bold: true, color: c });
  txt(s, bullets(items, 6), { x: x + 0.35, y: y + 0.75, w: 5.25, h: 1.65, fontSize: 14 });
});

// 14
const tl = scale.timeline, up = tl.find((r) => r.in_service === 4).second / 60;
const serversAt = (min) => tl.filter((r) => r.second <= min * 60 + 10).pop().in_service;
const mins = [0, 1, 2, 3, 4, 5, 6, 7, 8];
s = add("Under load, AWS added two servers by itself", `STUDENT 2. We sent logins without stopping for ${scale.minutes} minutes, about ${(scale.total.ok / scale.minutes / 1000).toFixed(1)} thousand every minute. We started with two servers. After ${up.toFixed(1)} minutes four servers were working. Nobody clicked anything: Auto Scaling did it. There were zero errors. It takes about five minutes because AWS first waits to be sure that the load is really high. The system costs about 11 US cents per hour, and we delete it after the project.`);
const load = lat.reduce((a, r) => a + r.requests, 0), bad = lat.reduce((a, r) => a + r.errors, 0);
if (scale.total.errors || bad) throw new Error("the slide says 0 errors");
[[n(scale.total.ok), "logins answered in 8 minutes, 0 errors"], [(lat[0].p50_ms / 1000).toFixed(2) + " s", "typical answer time, over the internet"], ["$0.11", "per hour with two web servers (estimate)"]].forEach(([a, b], i) => {
  const y = 1.75 + i * 1.65; card(s, 0.6, y, 4.6, 1.4);
  txt(s, a, { x: 0.9, y: y + 0.12, w: 4.1, h: 0.7, fontSize: 34, bold: true, color: C.accent1, valign: "middle" }); txt(s, b, { x: 0.9, y: y + 0.88, w: 4.1, h: 0.35, fontSize: 14 });
});
barChart(s, { x: 5.6, y: 1.6, w: 7.2, h: 4.9, title: "Web servers working, by minute of the test", groups: mins.map(String), series: [{ name: "Web servers", values: mins.map(serversAt) }], colors: ["0F7C80"], max: 5, fmt: (v) => String(Math.round(v)), legend: false });

// 15
sec("Demo and conclusion");
s = add("Live demo, part 1: four logins, three kinds of answer", "STUDENT 1. Before the demo we ran the reset command, so the demo users are back to their trained habits. Open the demo page. Click each scenario in this order, then click Sign in. Habitual login is ALLOW. Same user, new network is STEP UP: it is the same device and country, but an unknown network, for example a cafe, and no hard rule fires; the model's score alone is above the step up line, so point to the red bars for IP and network. Travelling user is STEP UP because the country is new. Account takeover is BLOCK. Read the answer and point to the red bars and the reasons: they show which clues were suspicious. Also show which server answered. Do not click User passed MFA before or during the demo: the system learns from it, and the travelling user then gets ALLOW. If that happens, run the reset command again. The travelling user is asked for proof because the country is new; say: it asks for proof, it does not block. If the internet fails, show the saved screenshots.");
[["Habitual login", "Usual device, network and place", "ALLOW", C.accent3], ["Same user, new network", "Same device and country; unknown network (model alone, no hard rule)", "STEP UP", C.accent2], ["Travelling user", "Known device, new country (rule: new country)", "STEP UP", C.accent2], ["Account takeover", "New network, country, browser and system", "BLOCK", C.accent4]].forEach(([a, b, c, k], i) => {
  const y = 1.75 + i * 1.2; card(s, 0.6, y, 12.1, 1.0); dot(s, 0.85, y + 0.2, String(i + 1), C.text2);
  txt(s, a, { x: 1.75, y, w: 3.6, h: 1.0, fontSize: 18, bold: true, color: C.text2, valign: "middle" }); txt(s, b, { x: 5.4, y, w: 4.2, h: 1.0, valign: "middle" });
  s.addText(c, { shape: S.roundRect, rectRadius: 0.1, x: 9.8, y: y + 0.2, w: 2.65, h: 0.6, fill: { color: k }, color: C.background1, bold: true, fontSize: 14, align: "center", valign: "middle", margin: 0 });
});

// 16
s = add("Live demo, part 2: a real account on the login site", `STUDENT 1. Now the login site, on https. Sign up with a new name and an e-mail address that we verified in SES. The first login of a new account always asks for a code, and the reasons panel says new user. The code arrives by e-mail, so I open the inbox of the address we signed up with, and the e-mail from Amazon SES is there in a few seconds, maybe in spam. The page never shows it. Enter it, then log in again: now the habits are known and the answer is ALLOW. Now open the site in another browser, for example Firefox if we used Chrome, or on a phone, and log in: the answer is STEP UP with the reason new device. Do not enter that code either. Back in the first browser, we fake a far away position. In the browser developer tools, open Sensors and set a location far away. Log in: the answer is STEP UP with the reason impossible travel. Do not enter the code, because then the system would learn the new position. At the end type five wrong passwords: the account is locked for ${lk.lock_s / 60} minutes and the page shows a countdown. Show the CloudFront distribution in the AWS console. If the page says it could not e-mail the code because the address is not verified in Amazon SES (sandbox), sign up with a verified address, or verify it first with the ses-verify command.`);
[["Sign up, then first login", "A new account has no history (reason: new user)", "STEP UP", C.accent2], ["Enter the e-mailed code, log in again", "Open the inbox: the code is not on the page. Habits are known now", "ALLOW", C.accent3], ["Log in from another browser", "Firefox instead of Chrome, or a phone (reason: new device)", "STEP UP", C.accent2], ["Fake a far-away position", "Browser sensor override (reason: impossible travel)", "STEP UP", C.accent2], ["Five wrong passwords", `The account is locked for ${lk.lock_s / 60} minutes, with a countdown`, "BLOCK", C.accent4]].forEach(([a, b, c, k], i) => {
  const y = 1.6 + i * 1.03; card(s, 0.6, y, 12.1, 0.9); dot(s, 0.85, y + 0.15, String(i + 1), C.text2);
  txt(s, a, { x: 1.75, y, w: 3.6, h: 0.9, fontSize: 17, bold: true, color: C.text2, valign: "middle" }); txt(s, b, { x: 5.4, y, w: 4.2, h: 0.9, valign: "middle", fontSize: 14 });
  s.addText(c, { shape: S.roundRect, rectRadius: 0.1, x: 9.8, y: y + 0.15, w: 2.65, h: 0.6, fill: { color: k }, color: C.background1, bold: true, fontSize: 14, align: "center", valign: "middle", margin: 0 });
});

// 17
s = add("What we learned, and what is still missing", `ALL STUDENTS. We built a working system on AWS that grows by itself. Model and rules together catch more thieves than simple rules on our own data: ${P.TP} of ${nGen} against ${B.TP}, and the gain is ${sigWord(sig.mcnemar_exact_p)} when we pool ${nRuns} runs. It costs more phone codes for real users. On the public data the numbers are ${VP.TP} against ${VB.TP} of ${nPub}, too few thieves to be sure. What our guard adds is a score we can adjust, a block answer, hard rules, a lockout and a reason for every decision. Thank you. Any questions?`);
[["What we achieved", C.accent1, ["A working login guard, live on AWS, with a https login site", "It grew from 2 to 4 servers under load", `More thieves caught than simple rules (${sigWord(sig.mcnemar_exact_p)} over ${nRuns} runs), with more MFA prompts`, "Our guard can block and lock, and it shows its reasons"]],
 ["Limits and next steps", C.accent2, [`Only ${nPub} thieves in the public test`, "New user and lockout are not exercised by the data", "The demo users are made up, and SES is in the sandbox (verified addresses only)", "Add our own domain name, SES production access and SMS or app codes"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.75, 5.9, 4.6);
  txt(s, a, { x: x + 0.4, y: 2.05, w: 5.1, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, bullets(items, 12), { x: x + 0.4, y: 2.8, w: 5.1, h: 3.3, fontSize: 17 });
});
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
  fs.writeFileSync(file, await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
}
const out = process.env.SLIDES_OUT || path.join(__dirname, "CS489_Phase2_Slides.pptx");
pres.writeFile({ fileName: out }).then(async () => {
  if (process.env.APPLY_THEME) await require(process.env.APPLY_THEME).applyTheme(out, THEME);
  else await applyTheme(out);
  console.log("wrote", out);
});
