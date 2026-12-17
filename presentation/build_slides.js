// Builds presentation/CS489_Phase2_Slides.pptx from results/*.json (needs: npm install pptxgenjs jszip)
const fs = require("fs"), path = require("path");
const pptxgen = require("pptxgenjs");
const ROOT = path.join(__dirname, "..");
const j = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), "utf8"));
const m = j("results/metrics.json"), ds = j("results/dataset_summary.json"), seeds = j("results/seed_summary.json").aggregate;
const team = j("team.json");
const who = (i) => team[i - 1].name;
// "STUDENT 3 and 4" in the notes becomes the first names
const named = (t) => t.replace(/STUDENT (\d)(?: and (\d))?/g, (_, a, b) => [a, b].filter(Boolean).map((i) => who(i).toUpperCase()).join(" and "));
const lat = j("results/api_latency.json").levels, scale = j("results/autoscaling.json"), sig = j("results/significance.json").all_seeds;
const pub = j("results/real_data/metrics.json"), pds = j("results/real_data/dataset_summary.json"), file = j("results/real_data/real_data_summary.json").full;
const B = m.main["Baseline (static rules)"], P = m.main["Proposed (learned risk model)"], L = m.main["Proposed, low-friction (max-F1)"];
const VB = pub.main["Baseline (static rules)"], VP = pub.main["Proposed (learned risk model)"], nPub = pub.test_counts.ato, nGen = m.test_counts.ato;
const at = m.by_attack, blk = m.ablation["Proposed (learned risk model)"];
const cloud = m.environment.cloud;
if (cloud.platform !== "AWS EC2" || pub.environment.cloud.platform !== "AWS EC2") throw new Error("results/ is not from the AWS run");
const pc = (x, d = 1) => (100 * x).toFixed(d) + "%";
const r1 = (x, d = 1) => +(100 * x).toFixed(d);
const n = (x) => x.toLocaleString("en-US");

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
s = add("Every login gets a risk score and one of three answers", "STUDENT 3. After the password is correct, our system compares the login with how this user normally behaves. It gives a risk score. Low risk: allow. Medium risk: ask for extra proof, for example a phone code. That is called step up. Very high risk: block.");
card(s, 0.6, 2.5, 3.3, 2.6); txt(s, "Login", { x: 0.95, y: 2.75, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.text2 });
txt(s, ["Network (IP)", "Country", "Device and browser", "Time of day"].map((t, i, a) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < a.length - 1, paraSpaceAfter: 4 } })), { x: 0.95, y: 3.25, w: 2.8, h: 1.6 });
s.addShape(S.rightArrow, { x: 4.1, y: 3.6, w: 0.6, h: 0.4, fill: { color: C.accent6 }, line: { color: C.accent6, width: 0 } });
card(s, 4.9, 2.5, 3.3, 2.6, C.text2); txt(s, "Risk score", { x: 5.25, y: 2.75, w: 2.7, h: 0.4, fontSize: 20, bold: true, color: C.background1 });
txt(s, "How unusual is this login for this user?", { x: 5.25, y: 3.25, w: 2.7, h: 1.2, color: C.background1 });
s.addShape(S.rightArrow, { x: 8.4, y: 3.6, w: 0.6, h: 0.4, fill: { color: C.accent6 }, line: { color: C.accent6, width: 0 } });
[["ALLOW", "Looks normal", C.accent3], ["STEP UP", "Ask for extra proof", C.accent2], ["BLOCK", "Looks like a thief", C.accent4]].forEach(([h, t, c], i) => {
  const y = 1.95 + i * 1.3;
  s.addText([{ text: h, options: { bold: true, fontSize: 20, breakLine: true } }, { text: t, options: { fontSize: 14 } }], { shape: S.roundRect, rectRadius: 0.1, x: 9.2, y, w: 3.5, h: 1.1, fill: { color: c }, color: C.background1, align: "center", valign: "middle", margin: 4 });
});

// 4
s = add("Simple rules against a guard that weighs all clues", "STUDENT 3. The baseline is a simple rule: is the country new, or is the device new? Our approach looks at all clues together. Behaviour clues ask how unusual something is for this user. Context clues look at the situation, like how fast the user would have travelled, or many accounts on one IP. A machine learning model, logistic regression, learned how important each clue is. It found that some clues, like impossible travel and wrong passwords before, did not help on our data, so their weight became zero. The strongest clues are a new network and a new provider. We force the weights to be positive, so a suspicious clue can never lower the risk.");
card(s, 0.6, 1.8, 4.6, 4.6); txt(s, "Baseline: simple guard", { x: 0.95, y: 2.1, w: 4, h: 0.4, fontSize: 20, bold: true, color: C.accent2 });
txt(s, ["New country?", "New device?", "First login?"].map((t, i) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < 2, paraSpaceAfter: 8 } })), { x: 0.95, y: 2.75, w: 3.9, h: 1.5, fontSize: 18 });
txt(s, "Any yes: ask for extra proof. It can never block.", { x: 0.95, y: 4.9, w: 3.9, h: 1.0 });
card(s, 5.6, 1.8, 7.1, 4.6); txt(s, "Proposed: smart guard", { x: 5.95, y: 2.1, w: 6.4, h: 0.4, fontSize: 20, bold: true, color: C.accent1 });
const col = (h, items, x) => { txt(s, h, { x, y: 2.75, w: 3.0, h: 0.35, bold: true }); txt(s, items.map((t, i) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: i < items.length - 1, paraSpaceAfter: 5 } })), { x, y: 3.2, w: 3.0, h: 1.6 }); };
col("Unusual for this user?", ["Network and ISP", "Country", "Browser and device", "Time of day"], 5.95);
col("Suspicious situation?", ["Travel speed since last login", "Many accounts on one IP", "Long time since last login"], 9.3);
txt(s, "Logistic regression learns how much each clue counts and gives one score. A suspicious clue can never lower the risk.", { x: 5.95, y: 5.1, w: 6.4, h: 0.9 });

// 5
sec("Cloud system");
s = add("The whole system runs on AWS", "STUDENT 2. Orange numbers are a live login. The user reaches the load balancer. It sends the login to one of our web servers. The server reads the user's habits from DynamoDB, calculates the risk and answers. Blue letters are the training work. A bigger EC2 computer gets the data, trains and tests, saves everything in S3 and turns itself off. When a new model is saved, a Lambda function copies the user habits into DynamoDB. One CloudFormation file builds the system.");
s.addImage({ path: path.join(ROOT, "docs/architecture.png"), x: 0.5, y: 1.45, w: 6.6, h: 5.65, altText: "Architecture diagram: VPC with two zones, load balancer, Auto Scaling web servers, EC2 batch worker, S3, Lambda, DynamoDB and CloudWatch" });
[["EC2 web servers", "Two small t3.micro computers answer logins"], ["EC2 batch worker", `One ${cloud.instance_type} trains and tests, then turns off`], ["S3", "Stores data, results and the model"], ["DynamoDB and Lambda", "User habits, updated when the model changes"], ["CloudWatch", "Dashboard, logs and alarms by e-mail"]].forEach(([h, t], i) => {
  const y = 1.6 + i * 1.05;
  txt(s, [{ text: h, options: { bold: true, fontSize: 18, color: C.accent1, breakLine: true } }, { text: t, options: { fontSize: 14 } }], { x: 7.6, y, w: 5.1, h: 0.85 });
});

// 6
s = add("Only the load balancer is open to the internet", "STUDENT 2. Our network has two zones, like two buildings. If one building has a problem, web servers in the other one still work. The web servers are in private subnets, so nobody on the internet can reach them directly. Each part has its own role with only the rights it needs, and there are no keys in our code. Honest limits: our account type does not allow console passwords for the three member users, and the demo uses http because we have no domain name.");
[["Network", C.accent1, ["Own VPC in Stockholm, in 2 zones", "Web servers in private subnets", "Only port 80 of the load balancer is open", "No SSH port is open"]],
 ["Access", C.accent2, ["3 roles, each with only the rights it needs", "No keys in the code", "One read-only user per member", "Servers use temporary credentials"]],
 ["Data", C.accent3, ["S3 bucket is private", "Disks, S3 and tables are encrypted", "Old versions of files are kept", "Old login records delete themselves"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 4.1; card(s, x, 1.75, 3.8, 4.1);
  txt(s, a, { x: x + 0.3, y: 2.0, w: 3.2, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, items.map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < items.length - 1, paraSpaceAfter: 10 } })), { x: x + 0.3, y: 2.65, w: 3.25, h: 3.0 });
});
txt(s, "Still missing: https, because it needs a domain name we do not own.", { x: 0.6, y: 6.2, w: 11.4, h: 0.4, color: C.accent5 });

// 7
s = add("We tested on two datasets", `STUDENT 1. The first dataset is public. Researchers made it from real logins of an online service in Norway and changed it to protect people. The full file has ${(file.logins / 1e6).toFixed(0)} million logins but only ${file.takeover_logins} are marked as thieves. We used all the users with a thief and 100 thousand random users. The second dataset we generated ourselves, because the public one has few thieves and most users log in only a few times. In both, we trained on the oldest part and tested on the newest part.`);
[["Public data", C.accent1, pds, "Made by researchers from real logins", ["Half of the users have 2 successful logins or fewer", `Our sample of a file with ${(file.logins / 1e6).toFixed(0)} million logins`]],
 ["Our generated data", C.accent2, ds, "Made by our program on EC2", ["Long history: 120 days for each user", "3 attacks: stuffing, phishing, targeted"]]].forEach(([a, c, d, sub, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.7, 5.9, 4.4);
  txt(s, a, { x: x + 0.4, y: 1.95, w: 5.1, h: 0.45, fontSize: 22, bold: true, color: c }); txt(s, sub, { x: x + 0.4, y: 2.45, w: 5.1, h: 0.35, fontSize: 14, color: C.accent5 });
  [[n(d.rows), "logins"], [n(d.users), "users"], [n(d.ato_logins), "by thieves"]].forEach(([v, l], k) => {
    const q = x + 0.4 + [0, 2.15, 3.8][k];
    txt(s, v, { x: q, y: 3.0, w: 2.0, h: 0.6, fontSize: 28, bold: true, color: C.text2, valign: "middle" }); txt(s, l, { x: q, y: 3.6, w: 1.6, h: 0.35, fontSize: 14 });
  });
  txt(s, items.map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < items.length - 1, paraSpaceAfter: 8 } })), { x: x + 0.4, y: 4.4, w: 5.1, h: 1.4 });
});
txt(s, "Both are stored in S3. Split by time: train on the oldest logins, test on the newest.", { x: 0.6, y: 6.4, w: 11.4, h: 0.4, fontSize: 14, color: C.accent5 });

// 8
sec("Results");
const axis = { catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", dataLabelFontFace: "+mn-lt", legendFontFace: "+mn-lt", titleFontFace: "+mn-lt", catAxisLabelFontSize: 14, dataLabelFontSize: 14, legendFontSize: 14, titleFontSize: 16, titleColor: C.text2,
  catAxisLabelColor: C.text1, dataLabelColor: C.text1, legendColor: C.text1, valAxisHidden: true, valAxisMinVal: 0, valGridLine: { style: "none" }, catGridLine: { style: "none" }, showLegend: true, legendPos: "b", showTitle: true, showValue: true, dataLabelPosition: "outEnd", barDir: "col", chartColors: [C.accent2, C.accent1] };
const h = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text2 } } });
const grid = { fontSize: 14, color: C.text1, valign: "middle", border: { type: "solid", pt: 0.75, color: C.accent6 } };
s = add("Public data: a tie. Our data: a small gain", `STUDENT 3. On the public data we caught ${VP.TP} of ${nPub} thieves and the simple guard caught ${VB.TP}. One more is not a real difference, so it is a tie. Both guards disturb about 4 in 10 real logins there. One reason is that many people log in for the first time, so there is no history, and both guards must ask. On our own data we caught ${P.TP} of ${nGen} against ${B.TP}, and we disturbed slightly more real users. The baseline F1 is also a little higher there, ${B.f1.toFixed(2)} against ${P.f1.toFixed(2)}. We show both results because that is honest.`);
s.addChart(pres.charts.BAR, [["Simple guard", VB, B], ["Our guard", VP, P]].map(([name, v, g]) => ({ name, labels: ["Public data", "Our generated data"], values: [r1(v.detection_rate), r1(g.detection_rate)] })), { ...axis, x: 0.5, y: 1.6, w: 6.6, h: 4.4, title: "Thief logins caught (%), higher is better", valAxisMaxVal: 110, dataLabelFormatCode: "0.0", altText: "Share of takeovers caught on both datasets, baseline against proposed" });
txt(s, "Real users disturbed, lower is better", { x: 7.5, y: 1.75, w: 5.2, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), h("Simple"), h("Ours")], ["Public data", pc(VB.false_challenge_rate), pc(VP.false_challenge_rate)], ["Our data", pc(B.false_challenge_rate, 2), pc(P.false_challenge_rate, 2)]], { ...grid, x: 7.5, y: 2.3, w: 5.2, colW: [2.2, 1.5, 1.5], rowH: 0.6 });
txt(s, [`Public data: ${VP.TP} against ${VB.TP} of ${nPub} thieves. Too close to call.`, `Our data: ${P.TP} against ${B.TP} of ${nGen} thieves.`].map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < 1, paraSpaceAfter: 8 } })), { x: 7.5, y: 4.5, w: 5.2, h: 1.4 });
txt(s, "One reason on public data: 1 in 5 real logins is a first login, so there is no history to compare.", { x: 0.6, y: 6.2, w: 11.4, h: 0.4, italic: true, color: C.accent1 });

// 9
s = add("Five runs favour our guard, but copycats stay hard", `STUDENT 3. This slide is only about our generated data. One run can be luck, so we made five different datasets. On average we caught ${pc(seeds.proposed_detection.mean)} against ${pc(seeds.baseline_detection.mean)}. In one of the five runs the simple guard was better. For targeted attacks, where the thief copies the victim's country and device, both guards catch only half. There were only ${at.targeted.n} of these in the test, so this number is uncertain.`);
s.addChart(pres.charts.BAR, ["baseline", "proposed"].map((k, i) => ({ name: ["Simple guard", "Our guard"][i], labels: [`Phishing (${at.phishing.n})`, `Stuffing (${at.stuffing.n})`, `Targeted (${at.targeted.n})`], values: ["phishing", "stuffing", "targeted"].map((a) => r1(at[a][k])) })), { ...axis, x: 0.5, y: 1.6, w: 6.4, h: 4.9, title: "Our data: caught by attack type (%)", valAxisMaxVal: 115, dataLabelFormatCode: "0", altText: "Generated data: detection rate by attack type" });
const pm = (a, d = 1) => `${(100 * a.mean).toFixed(d)} ± ${(100 * a.std).toFixed(d)}`;
txt(s, "Our data: average of 5 runs (%)", { x: 7.3, y: 1.75, w: 5.4, h: 0.4, bold: true, color: C.text2 });
s.addTable([[h(""), h("Simple"), h("Ours")],
  ["Thief logins caught", pm(seeds.baseline_detection), pm(seeds.proposed_detection)],
  ["Real users disturbed", pm(seeds.baseline_fcr, 2), pm(seeds.proposed_fcr, 2)]], { ...grid, x: 7.3, y: 2.3, w: 5.4, colW: [2.4, 1.5, 1.5], rowH: 0.65 });
txt(s, [`Thieves only our guard caught: ${sig.only_proposed_caught}. Only the simple guard: ${sig.only_baseline_caught}.`, "Copycats use the victim's country and device, so they leave few clues."].map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < 1, paraSpaceAfter: 8 } })), { x: 7.3, y: 4.7, w: 5.4, h: 1.6 });

// 10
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
s.addChart(pres.charts.BAR, [{ name: "Web servers", labels: mins.map(String), values: mins.map(serversAt) }], { ...axis, showLegend: false, chartColors: ["0F7C80"], x: 5.6, y: 1.6, w: 7.2, h: 4.9, title: "Web servers working, by minute of the test", valAxisMaxVal: 5, dataLabelFormatCode: "0", altText: "Number of web servers in service during the load test: 2, then 4" });

// 11
sec("Demo and conclusion");
s = add("Live demo: four logins, three kinds of answer", "STUDENT 1. Open the demo page. Click each scenario, then click Sign in. Read the answer and point to the red bars: they show which clues were suspicious. Also show which server answered. Do not click User passed MFA before or during the demo: the system learns from it, and the travelling user then gets ALLOW. The travelling user is close to the block line, so say: it asks for proof, it does not block. If the internet fails, show the saved screenshots.");
[["Habitual login", "Usual device, network and place", "ALLOW", C.accent3], ["Same user, new network", "For example in a cafe", "STEP UP", C.accent2], ["Travelling user", "Known device, new country", "STEP UP", C.accent2], ["Account takeover", "New network, country, browser and system", "BLOCK", C.accent4]].forEach(([a, b, c, k], i) => {
  const y = 1.75 + i * 1.2; card(s, 0.6, y, 12.1, 1.0); dot(s, 0.85, y + 0.2, String(i + 1), C.text2);
  txt(s, a, { x: 1.75, y, w: 3.6, h: 1.0, fontSize: 18, bold: true, color: C.text2, valign: "middle" }); txt(s, b, { x: 5.4, y, w: 4.2, h: 1.0, valign: "middle" });
  s.addText(c, { shape: S.roundRect, rectRadius: 0.1, x: 9.8, y: y + 0.2, w: 2.65, h: 0.6, fill: { color: k }, color: C.background1, bold: true, fontSize: 14, align: "center", valign: "middle", margin: 0 });
});

// 12
s = add("What we learned, and what is still missing", "ALL STUDENTS. We built a working system on AWS that grows by itself. On our own data our guard catches a few more thieves. On the public data it is a tie, so simple rules are a strong opponent. What our guard adds is a score we can adjust, a block answer, and a reason for every decision. Thank you. Any questions?");
[["What we achieved", C.accent1, ["A working login guard, live on AWS", "It grew from 2 to 4 servers under load", "A small gain on our data, a tie on public data", "Our guard can block, and it shows its reasons"]],
 ["Limits and next steps", C.accent2, [`Only ${nPub} thieves in the public test`, "The demo users are made up", "Ask fewer real users on public data", "Add https and access control"]]].forEach(([a, c, items], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.75, 5.9, 4.6);
  txt(s, a, { x: x + 0.4, y: 2.05, w: 5.1, h: 0.45, fontSize: 22, bold: true, color: c });
  txt(s, items.map((t, k) => ({ text: t, options: { bullet: { indent: 16 }, breakLine: k < items.length - 1, paraSpaceAfter: 12 } })), { x: x + 0.4, y: 2.8, w: 5.1, h: 3.3, fontSize: 18 });
});
const out = path.join(__dirname, "CS489_Phase2_Slides.pptx");
pres.writeFile({ fileName: out }).then(async () => {
  if (process.env.APPLY_THEME) await require(process.env.APPLY_THEME).applyTheme(out, THEME);
  console.log("wrote", out);
});
