"""Fill the CS489 Phase 2 template with the project content and the measured results.

Every number is read from results/ (generated data, live API, Auto Scaling) and
results/real_data/ (public RBA dataset), so running the jobs on AWS and then this
script gives a report that matches the cloud runs.

Usage: python report/build_report.py [--results results] [--out report/CS489_Phase2_Report.docx]
"""
import argparse
import json
import os
import re
from copy import deepcopy

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from docx.text.paragraph import Paragraph

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "CS489_Phase2_Report_Template.docx")
REPO_URL = "https://github.com/malakfoudh/Cloud-Computing"
# eu-north-1 on-demand list prices (USD), read from the public AWS price list on 17 Dec 2026
PRICE = {"m7i-flex.large": 0.10175, "t3.micro": 0.0108, "alb_hour": 0.02394, "nat_hour": 0.046, "nat_gb": 0.046,
         "ipv4_hour": 0.005, "ddb_wru": 0.67 / 1e6, "ddb_rru": 0.1345 / 1e6}


# --------------------------------------------------------------------------- helpers
def pct(x, d=1):
    return f"{100 * x:.{d}f}"


def clear_runs(p, keep=0):
    for r in p.runs[keep:]:
        r._r.getparent().remove(r._r)


def add_runs(p, text):
    """Append text; *italic* segments are italicised."""
    for i, seg in enumerate(re.split(r"\*([^*]+)\*", text)):
        if seg:
            r = p.add_run(seg)
            r.italic = True if i % 2 else None
    return p


def set_text(p, text, keep=0):
    clear_runs(p, keep)
    return add_runs(p, text)


def para_after(p, text="", like=None):
    """Insert a paragraph after p, copying the paragraph properties of `like` (default p)."""
    src = (like or p)._p
    new = deepcopy(src)
    for child in list(new):
        if child.tag != qn("w:pPr"):
            new.remove(child)
    ppr = new.find(qn("w:pPr"))
    if ppr is not None:
        sect = ppr.find(qn("w:sectPr"))
        if sect is not None:
            ppr.remove(sect)
    p._p.addnext(new)
    np_ = Paragraph(new, p._parent)
    if text:
        add_runs(np_, text)
    return np_


def remove_par(p):
    p._p.getparent().remove(p._p)


def cell_text(cell, text, bold=False):
    p = cell.paragraphs[0]
    clear_runs(p)
    for extra in cell.paragraphs[1:]:
        remove_par(extra)
    r = p.add_run(text)
    r.italic = None
    if bold:
        r.bold = True


def fill_table(table, rows, header=None):
    """Write rows (list of lists) into the table, cloning the last row as needed."""
    start = 0
    if header:
        for c, h in zip(table.rows[0].cells, header):
            cell_text(c, h, bold=True)
        start = 1
    body = table.rows[start:]
    template_tr = body[-1]._tr
    while len(table.rows) - start < len(rows):
        table._tbl.append(deepcopy(template_tr))
    while len(table.rows) - start > len(rows):
        table._tbl.remove(table.rows[-1]._tr)
    for r, vals in zip(table.rows[start:], rows):
        for c, v in zip(r.cells, vals):
            cell_text(c, str(v))


def picture_in_cell(cell, path, width):
    p = cell.paragraphs[0]
    clear_runs(p)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(path, width=Inches(width))


def picture_par(after, path, width=3.3):
    p = para_after(after)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(path, width=Inches(width))
    return p


def caption_after(p, caption_like, label, text):
    c = para_after(p, like=caption_like)
    c.add_run(label + " ")
    add_runs(c, text)
    for x in c.runs:
        x.font.size = Pt(8)  # as in the template captions
    return c


def section_break_after(p, cols):
    """End the current section at paragraph p (continuous break) with `cols` columns."""
    ppr = p._p.get_or_add_pPr()
    body_sect = p.part.document.element.body.find(qn("w:sectPr"))
    sect = deepcopy(body_sect)
    for t in sect.findall(qn("w:type")):
        sect.remove(t)
    typ = OxmlElement("w:type")
    typ.set(qn("w:val"), "continuous")
    sect.insert(0, typ)
    colse = sect.find(qn("w:cols"))
    if colse is None:
        colse = OxmlElement("w:cols")
        sect.append(colse)
    colse.set(qn("w:num"), str(cols))
    colse.set(qn("w:space"), "360")
    ppr.append(sect)


def table_after(p, like_table, header, rows):
    """Clone an existing template table after paragraph p and fill it."""
    new = deepcopy(like_table._tbl)
    p._p.addnext(new)
    from docx.table import Table
    t = Table(new, p._parent)
    ncols = len(header)
    # trim / keep columns
    for tr in t._tbl.tr_lst:
        tcs = tr.tc_lst
        for tc in tcs[ncols:]:
            tr.remove(tc)
    grid = t._tbl.tblGrid
    for gc in grid.gridCol_lst[ncols:]:
        grid.remove(gc)
    fill_table(t, rows, header)
    return t


def set_table_width(table, inches, share=None):
    """Set the table width; `share` gives relative column widths (default: equal)."""
    n = len(table._tbl.tblGrid.gridCol_lst)
    share = share or [1] * n
    cols = [int(inches * 1440 * x / sum(share)) for x in share]
    tblPr = table._tbl.tblPr
    w = tblPr.find(qn("w:tblW"))
    if w is None:
        w = OxmlElement("w:tblW")
        tblPr.append(w)
    w.set(qn("w:w"), str(int(inches * 1440)))
    w.set(qn("w:type"), "dxa")
    for gc, cw in zip(table._tbl.tblGrid.gridCol_lst, cols):
        gc.set(qn("w:w"), str(cw))
    for row in table.rows:
        for c, cw in zip(row.cells, cols):
            tcPr = c._tc.get_or_add_tcPr()
            tw = tcPr.find(qn("w:tcW"))
            if tw is None:
                tw = OxmlElement("w:tcW")
                tcPr.append(tw)
            tw.set(qn("w:w"), str(cw))
            tw.set(qn("w:type"), "dxa")


def find_par(doc, startswith):
    for p in doc.paragraphs:
        if p.text.strip().startswith(startswith):
            return p
    raise KeyError(startswith)


# --------------------------------------------------------------------------- content
BASE, PROP, LOW = "Baseline (static rules)", "Proposed (learned risk model)", "Proposed, low-friction (max-F1)"
UNC = "Learned model, unconstrained"


def load(results):
    def j(name):
        with open(os.path.join(results, name)) as f:
            return json.load(f)
    return {"gen": j("metrics.json"), "gen_ds": j("dataset_summary.json"), "gen_log": j("pipeline_log.json"),
            "seeds": j("seed_summary.json"), "api": j("lambda_latency.json"), "scale": j("autoscaling.json"), "sig": j("significance.json"),
            "pub": j("real_data/metrics.json"), "pub_ds": j("real_data/dataset_summary.json"),
            "pub_log": j("real_data/pipeline_log.json"), "file": j("real_data/real_data_summary.json")}


def build(results, out_path):
    R = load(results)
    G, GD, V, VD, F, seeds = R["gen"], R["gen_ds"], R["pub"], R["pub_ds"], R["file"], R["seeds"]
    cloud, env = V["environment"]["cloud"], V["environment"]
    assert all(m["environment"]["cloud"].get("platform") == "AWS EC2" for m in (G, V)), "results are not from AWS"
    region, itype = cloud["region"], cloud["instance_type"]
    account = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    bucket = account["bucket"]
    gb, gp, gl = (G["main"][k] for k in (BASE, PROP, LOW))
    vb, vp, vl = (V["main"][k] for k in (BASE, PROP, LOW))
    U = V["uncertainty"]
    gA, vA = G["ablation"], V["ablation"]
    gw, vw, guw = (dict(zip(x["inputs"], x["weights"])) for x in (G["model"], V["model"], G["model_unconstrained"]))
    agg, lib = seeds["aggregate"], env["libs"]
    n_g, n_v = G["test_counts"], V["test_counts"]
    hour = PRICE[itype]
    lv = R["api"]["levels"]
    sc = R["scale"]
    s42, s5 = R["sig"]["runs"]["seed-42"], R["sig"]["all_seeds"]
    up = next(r["second"] for r in sc["timeline"] if r["in_service"] == 4)
    ci = lambda who: "{:.0f}–{:.0f}%".format(*[100 * x for x in U["all"][who]["detection_ci95"]])  # noqa: E731
    roc = V["roc"][PROP]
    near = max((t for f, t in zip(roc["fpr"], roc["tpr"]) if f <= 0.0612))

    doc = Document(TEMPLATE)
    P_ = lambda s: find_par(doc, s)  # noqa: E731
    T = doc.tables

    # ---- authors (team.json) ----
    team = json.load(open(os.path.join(ROOT, "team.json")))
    for cell, st in zip(T[0].rows[0].cells, team):
        for par in cell.paragraphs:
            for mark, val in (("[Student Name", st["name"]), ("[ID:", f"ID: {st['id']}"), ("[email", st["email"])):
                if par.text.startswith(mark):
                    par.runs[0].text = val
                    par.runs[0].font.color.rgb = None  # filled in: no longer guidance blue
    cells = T[0].rows[0].cells  # drop unused author columns
    grid = T[0]._tbl.tblGrid.findall(qn("w:gridCol"))
    width = sum(int(g.get(qn("w:w"))) for g in grid) // len(team)
    for cell, g in list(zip(cells, grid))[len(team):]:
        cell._tc.getparent().remove(cell._tc)
        T[0]._tbl.tblGrid.remove(g)
    for cell, g in zip(T[0].rows[0].cells, grid):
        g.set(qn("w:w"), str(width))
        cell.width = width * 635  # twips to EMU

    set_text(P_("[Project Title"), "Risk-Adaptive Authentication for Zero-Trust Cloud Access Using User Behaviour Analytics on AWS")
    remove_par(P_("Delete all blue italic guidance"))

    # ---- abstract ----
    set_text(P_("Abstract"), (
        "Zero-trust security verifies every access request, but asking for multi-factor authentication (MFA) at "
        "every login annoys users. This paper presents a cloud prototype that gives each login a risk score from "
        "its time, device, network and the user's past behaviour, and asks for MFA only when the risk is high. It "
        "runs on Amazon Web Services inside our own virtual network: a batch server prepares data, trains and tests, and "
        "a load-balanced, automatically scaled group of servers answers logins in real time. A static "
        "rule baseline is compared with a learned risk model on two datasets: a sample of a public dataset "
        f"synthesized from real logins ({VD['rows']:,} logins) and our own generated data ({GD['rows']:,} logins). On the "
        f"public data the two methods are tied: {vp['TP']} against {vb['TP']} of {n_v['ato']} takeovers caught, with "
        f"{pct(vp['false_challenge_rate'])}% against {pct(vb['false_challenge_rate'])}% false challenges. On the generated data, where "
        f"users have long histories, the proposed model caught {pct(gp['detection_rate'])}% against {pct(gb['detection_rate'])}% at "
        f"{pct(gp['false_challenge_rate'], 2)}% against {pct(gb['false_challenge_rate'], 2)}% false challenges. Under load the service grew from two "
        f"to four servers and answered {sc['total']['ok']:,} logins with {sc['total']['errors'] or 'no'} errors. Risk scoring "
        "gave a small gain over simple rules on generated data and no measurable gain on public data."), keep=2)
    set_text(P_("Index Terms"), "account takeover, auto scaling, AWS, risk-based authentication, "
                                "user behaviour analytics, zero trust.", keep=2)

    # ---- I. Introduction ----
    p = set_text(P_("[Introduce the problem"), (
        "Stolen and reused passwords are a common way into cloud accounts. Zero-trust architectures respond by "
        "judging every request on its own merits instead of trusting a network location [4]. The "
        "simplest zero-trust login policy, MFA on every sign-in, is secure but costly in user effort. Static rules "
        "such as \"challenge on a new country\" are easy to explain but miss attackers who look local and challenge "
        "honest users who travel or change devices. Risk-based authentication (RBA) estimates how likely a login is "
        "to come from the real owner and asks for extra proof only when needed [1]–[3]."))
    p = para_after(p, (
        "The cloud fits this problem well. Login records grow all the time and need durable storage, traffic comes "
        "in bursts, for example during password-guessing waves, and a login service must keep working when one "
        "server or one data centre fails."))
    para_after(p, (
        "Our objectives are to (1) score every login from time, device, network and past behaviour, (2) compare this "
        "fairly with static rules, and (3) run it on AWS as a secure, scalable and monitored service. The improvement "
        "we propose over the baseline is a graded, explainable score with three outcomes (allow, MFA, block) "
        "instead of a yes/no rule. Phase 1 approved this idea; Phase 2 implements and tests it."))
    bl = [x for x in doc.paragraphs if x.style.name == "List Paragraph"][:4]
    set_text(bl[0], "A working prototype of a risk-adaptive authentication service on AWS, created from one "
                    "CloudFormation template (VPC, EC2, load balancer, Auto Scaling, S3, DynamoDB, Lambda, IAM, CloudWatch).")
    set_text(bl[1], f"Two datasets stored in Amazon S3 and processed on EC2: a sample of the public RBA dataset [7] "
                    f"({VD['rows']:,} logins) and generated data ({GD['rows']:,} logins).")
    set_text(bl[2], "A static-rule baseline and a proposed monotone risk model, compared with all settings "
                    "chosen before the test period.")
    set_text(bl[3], "An evaluation with confidence intervals: the model is better than simple rules on generated data with long "
                    "user histories, but not measurably better on public data, where most users log in only a few times.")
    set_text(P_("[End with a one-sentence outline"), (
        "Section II reviews related work, Section III describes the data, Section IV the cloud architecture, "
        "Section V the methods, Section VI the experimental setup, Section VII the results, and Sections VIII and "
        "IX the limitations and conclusions."))

    # ---- II. Related Work ----
    p = set_text(P_("[Briefly review 3–6"), (
        "Freeman et al. [1] introduced the statistical RBA model that compares how common a login's IP address and "
        "browser are for all users with how common they are for this user. It was tested offline. Our "
        "behaviour score follows this idea and adds context signals and an online cloud service."))
    p = para_after(p, (
        "Wiefling et al. [2] studied RBA at large online services and found that features and thresholds are not "
        "disclosed. In [3] they evaluated RBA on a large Norwegian sign-on service and published the dataset [7] "
        "that we use. Makowski and Pöhn [8] repeated such black-box tests in 2023 and again found "
        "undocumented behaviour that differs between providers. These studies explain RBA but do not give a cloud deployment."))
    p = para_after(p, (
        "Unsel et al. [9] added the Freeman model to OpenStack as an open-source plugin. Their goal is a reference "
        "implementation inside one identity product; we build a separate service on AWS and measure its "
        "scaling as well as its detection."))
    p = para_after(p, (
        "Two 2026 papers are close to ours. Sasikumar and Nagarajan [10] combine several classifiers with fuzzy logic and report "
        "98.7% F1. Ombiro [11], a preprint, uses a 1.1% sample of the same public dataset and shows that no scorer is "
        "best against every attacker, and that keeping the number of challenges fixed does not by itself give security. We "
        "therefore report detection and false challenges together, with confidence intervals."))
    para_after(p, (
        "NIST SP 800-207 [4] defines the policy engine that decides each request, the role our service plays. "
        "BeyondCorp [5] relies on an inventory of managed devices, which consumer logins do not have. Amazon Cognito [6] offers "
        "adaptive authentication, but its model cannot be inspected; ours shows every signal."))

    # ---- III. Dataset ----
    full = F["full"]
    p = set_text(P_("[Name the dataset"), (
        "*Public data.* The RBA dataset of Wiefling et al. [7] (licence CC BY 4.0) has one row per login "
        "attempt at an online service in Norway. It is not a raw log: to protect people, its authors "
        "synthesized it from the real logins and kept the statistical relations between features. We counted "
        f"{full['logins']:,} attempts of {full['users']:,} users, but only {full['takeover_logins']} are labelled as account "
        f"takeovers. Half of the users have at most {full['successful_logins_per_user']['0.5']:.0f} successful logins. We keep every user with a "
        f"takeover and {F['random_users']:,} other users drawn at random (seed {F['seed']}), with all their logins."))
    para_after(p, (
        "*Generated data.* Our generator (rba/generate_data.py) adds what the public set lacks: "
        f"coordinates, attack types and long histories ({GD['users']:,} users, 120 days). Honest users travel, change devices, use VPNs "
        "and mistype passwords. Three attacks are injected: credential stuffing, phishing from another "
        "country, and targeted attacks that copy the victim's country and device. Table I summarises both sets."))
    fill_table(T[1], [
        ["Public: source", "RBA dataset [7], synthesized by its authors from real logins; our sample"],
        ["Public: size", f"{VD['rows']:,} logins, {VD['users']:,} users, {VD['ato_logins']} takeovers, Feb–Nov 2020"],
        ["Public: train / val. / test", "Feb–May / Jun–Jul / Aug–Nov 2020 ({warmup} / {val} / {test} takeovers)".format(**VD["split_ato"])],
        ["Generated: size", f"{GD['rows']:,} logins, {GD['users']:,} users, {GD['ato_logins']:,} takeovers, 120 days"],
        ["Generated: train / val. / test", "60 / 20 / 20% by time ({warmup} / {val} / {test} takeovers)".format(**GD["split_ato"])],
        ["Features", "IP, ASN, country, city, device type, OS, browser, hour, success; lat/lon (generated only)"],
        ["Labels", "legitimate or account takeover"],
        ["Cloud storage", f"s3://{bucket}/raw/ and /processed/"],
    ], header=["Property", "Value"])
    set_table_width(T[1], 3.4, [1.15, 2.25])
    set_text(P_("[Describe each preprocessing step"), (
        "Preprocessing (rba/preprocess.py) runs on the EC2 worker and reads the raw files directly from S3: (1) map "
        "both sources to one schema; (2) drop rows without user or time; (3) clean strings and mark missing values "
        "as \"unknown\"; (4) shorten browser and OS versions to the major version; (5) remove duplicates "
        f"({VD['duplicates_removed']} public, {GD['duplicates_removed']} generated); (6) derive a four-hour time-of-day bin; (7) sort by time and split by "
        "time, so the future never leaks into a profile. In the public data no takeover is labelled after November "
        f"2020, so the {VD['after_label_period_removed']:,} sampled logins after that month are left out. We fixed this split from the label "
        "counts alone, before running any method. The rare takeover class is handled with class weights, not by "
        "resampling, so false-challenge rates stay realistic."))
    set_text(P_("[Explain how the raw and processed data"), (
        f"One private bucket, s3://{bucket}, holds everything: raw/ (the original public zip file, the sample and the generated "
        "data), processed/, results/<run-id>/ (metrics, scored logins, figures, logs), model/ and code/. The EC2 "
        "jobs read and write S3 directly. All four Block Public Access settings are on, files are encrypted, and a bucket "
        "policy refuses connections without HTTPS. Versioning is on so that an overwritten model or result "
        "can be restored. A lifecycle rule moves raw/ to the cheaper Infrequent Access class after 30 days because raw data "
        "is read rarely."))

    # ---- IV. Architecture ----
    p = set_text(P_("[Describe the end-to-end flow"), (
        "Fig. 1 shows what is deployed. *Real-time path:* (1) a user opens the demo page or a login service sends a "
        "login; (2) the internet gateway passes it to the Application Load Balancer in the two public subnets; (3) the load balancer "
        "picks a healthy web server in one of two private subnets; (4) the server reads the user's profile "
        "from DynamoDB, computes the score, answers ALLOW, STEP_UP or BLOCK, and stores the decision."))
    para_after(p, (
        "*Batch path:* (A) the EC2 worker downloads the public dataset from Zenodo through the NAT gateway; (B) it reads "
        "code and data from S3 and writes processed data, results and, for the generated data, the live model back; (C) a new profiles file in S3 starts a "
        "Lambda function, which (D) copies the profiles into DynamoDB; (E) web servers load the model from S3 when "
        "they start. One CloudFormation template "
        "(infra/template.yaml) creates everything except the batch worker and the cost alert, which our scripts create."))
    picture_in_cell(T[2].rows[0].cells[0], os.path.join(ROOT, "docs", "architecture.png"), 6.3)
    set_table_width(T[2], 7.0)
    fig1 = P_("Fig. 1.")
    set_text(fig1, "Deployed AWS architecture with Region, Availability Zones, subnets and services. Orange numbers: real-time "
                   "login path. Blue letters: batch path.", keep=1)
    before = Paragraph(T[2]._tbl.getprevious(), fig1._parent)  # Fig. 1 spans both columns
    section_break_after(before, 2)
    section_break_after(fig1, 1)
    fill_table(T[3], [
        ["Amazon VPC", "Private network", "10.20.0.0/16, 2 public + 2 private subnets in 2 zones, internet gateway, 1 NAT, S3 and DynamoDB endpoints"],
        ["Amazon EC2 (batch)", "Preprocessing, training, tests", f"{itype}, 2 vCPU, 8 GiB, 16 GB gp3, key pair rba-key"],
        ["Amazon EC2 (web)", "Demo page and risk engine", "t3.micro, 2 vCPU, 1 GiB, 8 GB gp3, launch template rba-web"],
        ["Load balancer, Auto Scaling", "Spread and scale traffic", f"Application LB; 2 to 4 servers, target 300 requests/min per server"],
        ["Amazon S3", "Data, results, model, code", "Versioning, encryption, public access blocked"],
        ["Amazon DynamoDB", "Profiles, IP activity, decisions", "3 tables, on-demand, encrypted"],
        ["AWS Lambda", "Publishes a new model", "Python 3.12, 1024 MB, own role and log group"],
        ["Amazon CloudWatch", "Monitoring", "Dashboard, 3 log groups, 3 alarms with e-mail"],
        ["AWS IAM", "Access control", "3 roles, 3 member users"],
    ], header=["Service", "Purpose", "Configuration"])
    set_table_width(T[3], 3.4, [1, 1, 1.5])
    p = para_after(Paragraph(T[3]._tbl.getnext(), fig1._parent) if T[3]._tbl.getnext().tag == qn("w:p") else fig1, "",
                   like=P_("[Describe IAM roles/users"))
    add_runs(p, (
        f"*Why these servers.* The replay of logins uses one CPU core and keeps data and profiles in memory, so "
        f"{itype} (8 GiB) is enough and is allowed on the AWS Free plan; a larger machine would not be faster. The risk engine is light: during the load test the "
        "average CPU of the web servers (five-minute values) stayed below 15%, so t3.micro is sufficient. Both use Amazon Linux 2023 "
        f"(AMI {cloud['image_id']}) and are set up by a user-data script that installs Python, gets the code "
        "from S3 and starts the job or service. The batch worker terminates itself when it finishes, so it never sits idle."))

    sec = set_text(P_("[Describe IAM roles/users"), (
        "*Roles.* No access key exists in the code or repository. Each part has its own role with only the rights it "
        "needs: the batch role can read the code and can read and write only the project's data folders; the web role can read code/ and model/ "
        "and use the three tables; the Lambda role can read one file and write one table. The "
        "two EC2 roles also allow Session Manager, so no SSH is needed. Each "
        "member has an IAM user with read-only rights. Our type of account (an AWS project on the Free plan) does not allow "
        "IAM groups or console passwords, so policies are attached to the users directly and these users cannot sign in to the console."))
    para_after(sec, (
        "*Network.* Only the load balancer accepts traffic from the internet, on port 80. Web servers accept "
        "port 8080 from the load balancer only, and nobody can connect to the batch worker. No security group opens SSH. "
        "Public subnets route to the internet gateway. Private subnets have no public addresses and reach the internet only outwards "
        "through the NAT gateway; S3 and DynamoDB traffic uses gateway endpoints instead. We use one NAT gateway to save cost; "
        "production should use one per zone. Disks, bucket and tables are encrypted, and servers require IMDSv2. Visitors use "
        "plain HTTP because a certificate needs a domain name we do not own, so the demo must not receive real passwords."))

    secs = R["gen_log"]["total_seconds"] + F["seconds"] + R["pub_log"]["total_seconds"]
    fixed = PRICE["alb_hour"] + PRICE["nat_hour"] + 3 * PRICE["ipv4_hour"]
    day = 24 * (fixed + 2 * PRICE["t3.micro"])
    set_text(P_("[Report the cloud resources consumed"), (
        f"The three EC2 jobs (generated data, dataset download, public data) computed for {secs / 60:.0f} minutes in total on {itype} at "
        f"${hour:.5f} per hour, about ${hour * secs / 3600:.2f}. The always-on parts cost more: load balancer "
        f"${PRICE['alb_hour']:.3f}, NAT gateway ${PRICE['nat_hour']:.3f}, three public addresses ${3 * PRICE['ipv4_hour']:.3f} and two t3.micro "
        f"servers ${2 * PRICE['t3.micro']:.3f} per hour, together about ${fixed + 2 * PRICE['t3.micro']:.2f} per hour or ${day:.2f} per day. Downloading the "
        f"1.1 GB dataset through the NAT gateway cost about ${1.1 * PRICE['nat_gb']:.2f}. These are estimates from measured use and {region} list prices, "
        "before small charges for storage, requests and logs; they are not billed amounts. The account has $180 of AWS credit, a budget alert "
        "at $2.50 and $5, and the stack is deleted after grading with one command."))

    # ---- V. Methodology ----
    set_text(P_("[Describe the baseline solution"), (
        "The baseline is a common static policy: ask for MFA if the login comes from a country, or a device "
        "(browser family plus operating system), never seen for the account. The first login of an account is "
        "always challenged. It needs no training and is easy to explain, so it is a fair reference."))
    p = set_text(P_("[Describe your proposed improvement"), (
        "The proposed engine replaces yes/no rules with a graded risk score in three parts. First, for each feature k "
        "in {IP, ASN, country, browser, OS, device type, hour bin}, a behaviour term compares how common the value v "
        "is in the whole population with how common it is for user u, following [1], with smoothing for unseen values:"))
    eq = P_("[Equation, e.g.")
    set_text(eq, "r_k = log[ p̂(v) / p̂(v | u) ],  p̂(v | u) = (c_u(v) + α·p̂(v)) / (n_u + α)\t(1)")
    e2 = para_after(eq, "", like=eq)
    e2.add_run("speed = d_haversine(ℓ_last, ℓ) / Δt,   fan-out = |accounts(IP, 1 h)|\t(2)")
    para_after(eq, (
        "where c_u(v) is how often user u used value v, n_u is the number of the user's verified logins and α = 1. "
        "Positive r_k means unusual for this user, negative means usual. Second, context signals are computed for "
        "every request: travel speed since the last login, number of accounts tried from the same IP in the last hour, "
        "recent failed passwords, and time since the last login:"), like=p)
    t2 = para_after(e2, (
        "Third, a logistic regression combines the 13 standardised inputs f_j into one score. All weights must be "
        "zero or positive (a monotone model), so a more unusual signal can never lower the risk:"), like=p)
    e3 = para_after(t2, "", like=eq)
    e3.add_run("z = b + Σ_j β_j (f_j − μ_j) / σ_j,  β_j ≥ 0\t(3)")
    t3 = para_after(e3, (
        "The model is fitted on the training period only, with class weights and L2 regularisation. Two "
        "thresholds, τ_s and τ_b, are chosen on the validation period:"), like=p)
    e4 = para_after(t3, "", like=eq)
    e4.add_run("ALLOW if z < τ_s;  STEP_UP (MFA) if τ_s ≤ z < τ_b;  BLOCK if z ≥ τ_b\t(4)")
    para_after(e4, (
        "τ_b blocks at most 0.05% of legitimate validation logins. τ_s is set to the baseline's challenge rate on "
        "validation, so both methods get the same budget of challenges. A second, low-friction τ_s that maximises "
        "validation F1 is also reported. Profiles learn only from allowed or MFA-verified logins, so a "
        "challenged attacker cannot train the victim's profile."), like=p)
    set_text(P_("[Programming language, libraries"), (
        f"The prototype uses Python {env['python']}, NumPy {lib['numpy']}, pandas {lib['pandas']}, scikit-learn "
        f"{lib['scikit-learn']}, SciPy, Matplotlib and boto3. The scoring file (rba/scoring.py) is plain Python and is the same file in "
        "the experiments and on the web servers, so offline and live scores match. Main modules: fetch_real, "
        "generate_data, preprocess, engine (replays logins in time order: score first, learn after), experiments, plots "
        "and pipeline; webapp/server.py is the live service; infra/ holds the CloudFormation template, the "
        f"script that creates and deletes the stack, and the scaling test. Code: {REPO_URL}."))

    # ---- VI. Experimental setup ----
    set_text(P_("[Describe the execution environment"), (
        f"All experiments ran on 17 December 2026 on EC2 {itype} instances in {region} (public data: {cloud['instance_id']}; generated "
        f"data: {G['environment']['cloud']['instance_id']}), reading from and writing to S3. Every login with a correct password is a test case. Metrics "
        "are the detection rate (share of takeovers challenged or blocked), the false-challenge rate (share of "
        "legitimate logins challenged, which measures user effort), F1 and the area under the ROC curve (AUC). For the small number of "
        "public takeovers we add 95% Wilson intervals and an exact McNemar test. Settings: α = 1, "
        "terms clipped to [−3, 6], L2 = 1, one-hour windows, 900 km/h travel limit; they were set on the generated data and not "
        f"changed for the public data. The test periods hold {n_v['legit']:,} legitimate logins and {n_v['ato']} takeovers (public) and {n_g['legit']:,} and "
        f"{n_g['ato']} (generated). The seed is 42; the generated experiment is repeated with {len(seeds['seeds'])} seeds. A second run of the generated experiment "
        "in another AWS account (t3.medium, us-east-1) gave identical detection results."))

    # ---- VII. Results ----
    body_like = set_text(P_("[Report genuine results"), (
        f"Table III and Fig. 2 compare the methods. *Public data:* the proposed model caught {vp['TP']} of {n_v['ato']} takeovers "
        f"(95% interval {ci('proposed')}) and the baseline {vb['TP']} ({ci('baseline')}), while the model challenged slightly more legitimate logins "
        f"({pct(vp['false_challenge_rate'])}% against {pct(vb['false_challenge_rate'])}%). One extra catch is not a "
        f"significant difference (McNemar p = {U['mcnemar_exact_p']:.2f}): the methods are tied. The low-friction setting is not usable here; it "
        f"caught only {vl['TP']}. *Generated data:* the model caught {gp['TP']} of {n_g['ato']} takeovers against {gb['TP']}, with "
        f"{pct(gp['false_challenge_rate'], 2)}% against {pct(gb['false_challenge_rate'], 2)}% false challenges. In this single run the gain could be chance "
        f"(p = {s42['mcnemar_exact_p']:.2f}), but over all five seeds the model alone caught {s5['only_proposed_caught']} takeovers and the baseline alone {s5['only_baseline_caught']} "
        "(p < 0.001; several takeovers can hit the same user, so this p-value is optimistic). Time is the total scoring time, plus training for "
        "the model; cost is that time at the EC2 price."))

    def row(name, m, v, proposed):
        t = m["engine"]["score_time_s"] + m["timing"]["train_s"] if proposed else m["engine"]["baseline_time_s"]
        return [name, pct(v["detection_rate"]), pct(v["false_challenge_rate"], 2), f"{v['f1']:.3f}", f"{t:.2f}", f"{1e4 * hour * t / 3600:.1f}"]

    def diff(name, b, p):
        return [name, f"{100 * (p['detection_rate'] - b['detection_rate']):+.1f}",
                f"{100 * (p['false_challenge_rate'] - b['false_challenge_rate']):+.2f}", f"{p['f1'] - b['f1']:+.3f}".replace("-0.000", "0.000").replace("+0.000", "0.000"), "", ""]
    for tr in T[4]._tbl.tr_lst:  # the template table has 5 columns; add a 6th
        if len(tr.tc_lst) < 6:
            tr.append(deepcopy(tr.tc_lst[-1]))
    g = T[4]._tbl.tblGrid
    if len(g.gridCol_lst) < 6:
        g.append(deepcopy(g.gridCol_lst[-1]))
    fill_table(T[4], [
        row("Public: baseline", V, vb, False), row("Public: proposed", V, vp, True),
        row("Public: low-friction", V, vl, True), diff("Public: difference (points)", vb, vp),
        row("Generated: baseline", G, gb, False), row("Generated: proposed", G, gp, True),
        row("Generated: low-friction", G, gl, True), diff("Generated: difference (points)", gb, gp)],
        header=["Approach", "Detect. (%)", "False ch. (%)", "F1", "Time (s)", "Cost (10⁻⁴ $)"])
    set_table_width(T[4], 3.4, [1.5, 0.85, 0.8, 0.8, 0.7, 0.85])
    for c in (c for row in T[4].rows for c in row.cells):
        for x in c.paragraphs[0].runs:
            x.font.size = Pt(8)

    figs = os.path.join(results, "figures")
    picture_in_cell(T[5].rows[0].cells[0], os.path.join(figs, "fig_two_datasets.png"), 3.2)
    fig2 = P_("Fig. 2.")
    set_text(fig2, "Share of takeovers caught (with 95% intervals; higher is better) and of legitimate logins challenged (lower is "
                   "better; note the different scales), for both datasets.", keep=1)
    pic = picture_par(fig2, os.path.join(results, "real_data", "figures", "fig_roc.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 3.", "Public data: detection rate against false-challenge rate (ROC curves). "
                        "Dots mark the baseline and our operating point.")
    txt = para_after(cap, (
        f"Table IV shows the parts of the score. The learned model ranks logins slightly better than the behaviour terms "
        f"alone on both datasets. Without the sign rule the AUC is higher on the public data ({vA[UNC]['auc']:.3f} against {vA[PROP]['auc']:.3f}), but "
        f"that model learns, for example, that more failed passwords mean less risk (weight {guw['failed_attempts']:.2f} on the generated data). An attacker could "
        "use this, so we keep the monotone model and accept the lower AUC."), like=body_like)
    tl = para_after(txt, "TABLE IV", like=P_("TABLE III"))
    tl2 = para_after(tl, "Parts of the Proposed Score (Test Period)", like=P_("Comparison of Baseline"))
    names = {"UBA only (unsupervised)": "Behaviour terms only", "UBA + context (unsupervised)": "Behaviour + context",
             UNC: "Learned, no sign rule", PROP: "Learned, monotone (ours)"}
    t_abl = table_after(tl2, T[4], ["Variant", "AUC, public", "AUC, generated"],
                        [[names[k], f"{vA[k]['auc']:.3f}", f"{gA[k]['auc']:.3f}"] for k in gA])
    set_table_width(t_abl, 3.4, [1.8, 0.9, 1.1])
    for x in tl.runs + tl2.runs:
        x.font.size = Pt(8)
    for x in tl2.runs:
        x.font.small_caps = True
    note = para_after(tl2)
    t_abl._tbl.addnext(note._p)
    at = G["by_attack"]
    txt2 = para_after(note, (
        f"Fig. 4 splits the generated takeovers by attack type. Targeted attacks, which copy the victim's country and device, are the hardest: "
        f"the model caught {pct(at['targeted']['proposed'], 0)}% and the baseline {pct(at['targeted']['baseline'], 0)}% of {at['targeted']['n']}. The model's block tier stopped "
        f"{pct(gA[PROP]['block_rate_ato'], 0)}% of the generated takeovers outright, but only {pct(vA[PROP]['block_rate_ato'], 0)}% of the public ones."), like=body_like)
    pic = picture_par(txt2, os.path.join(figs, "fig_by_attack.png"), 3.1)
    caption_after(pic, fig2, "Fig. 4.", "Generated data: share of takeovers caught per attack type (n = takeovers in the test period).")

    # ---- B. Cloud performance ----
    s0, s1 = G["scaling"][0], G["scaling"][-1]
    last = lv[-1]
    p = set_text(P_("[Report cloud-specific measurements"), (
        f"*Batch.* The worker downloaded the public file, checked it, counted it twice and cut the sample in {F['seconds'] / 60:.0f} minutes. The public experiment "
        f"then took {R['pub_log']['total_seconds']:.0f} s and the generated one, with five seeds, {R['gen_log']['total_seconds']:.0f} s. Scoring one login takes "
        f"{V['engine']['mean_score_latency_us']:.0f} µs, against {V['engine']['mean_baseline_latency_us']:.0f} µs for the rules. Fig. 5 shows that time grows about linearly: "
        f"{s0['events']:,} logins took {s0['seconds']:.1f} s and {s1['events']:,} took {s1['seconds']:.1f} s."))
    pic = picture_par(p, os.path.join(figs, "fig_scaling.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 5.", "Batch time on the EC2 worker for growing numbers of logins (labels: logins per second).")
    p = para_after(cap, (
        f"*Live service.* We sent {sum(r['requests'] for r in lv):,} test logins from outside AWS, with {sum(r['errors'] for r in lv) or 'no'} errors. The median answer took "
        f"{lv[0]['p50_ms']:.0f} ms with one client and {last['p50_ms']:.0f} ms with {last['concurrency']} clients (Fig. 6); about {last['lambda_server_p50_ms']:.0f} ms of that is "
        "spent in the server, the rest is mostly the internet path."), like=body_like)
    pic = picture_par(p, os.path.join(figs, "fig_api_latency.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 6.", "Response time of the live service for 1 to 20 clients at the same time (median and 95th percentile).")
    p = para_after(cap, (
        f"*Scaling.* We then sent logins without pause for {sc['minutes']:.0f} minutes with {sc['clients']} clients, about {sc['total']['ok'] / sc['minutes'] / 1000:.1f} thousand per minute. The Auto Scaling "
        f"group started with two servers, reacted to the alarm on requests per server, and had four in service after {up / 60:.1f} minutes "
        f"(Fig. 7). All {sc['total']['ok']:,} logins were answered, with {sc['total']['errors'] or 'no'} errors. After the load stopped the group returned to two "
        "servers by itself. The delay comes from the alarm, which needs several minutes of high load, so a short burst must be handled by the running servers."), like=body_like)
    pic = picture_par(p, os.path.join(figs, "fig_autoscaling.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 7.", "Auto Scaling test: logins per minute (top) and number of web servers (bottom).")
    para_after(cap, (
        "*Monitoring.* The dashboard shows decisions, servers, requests, response time and CPU. During the test the alarm for "
        "many blocked logins (10 or more per minute) went off and returned to normal afterwards, as intended."), like=body_like)

    # ---- C. Discussion ----
    kn, fl = U["known_user"], U["first_login"]
    p = set_text(P_("[Interpret the results"), (
        "*Why the two datasets differ.* Behaviour analytics needs behaviour to learn from, but history is not the only reason. In the generated data a user has on average "
        f"{GD['rows'] / GD['users']:.0f} logins, so an unusual network stands out. In the public data half of the users have at most two successful logins in "
        f"a year. {100 * fl['baseline']['legit'] / n_v['legit']:.0f}% of the legitimate test logins are the first one of their account in the data, and both methods challenge all of them. "
        f"Even for users with a history the methods stay close ({kn['proposed']['caught']} against {kn['baseline']['caught']} of {kn['baseline']['takeovers']} takeovers, "
        f"{pct(kn['proposed']['fcr'], 0)}% against {pct(kn['baseline']['fcr'], 0)}% false challenges)."))
    p = para_after(p, (
        f"*What the model uses.* On both datasets the IP address (weight {vw['ip']:.2f} public, {gw['ip']:.2f} generated) and the network "
        f"({vw['asn']:.2f}, {gw['asn']:.2f}) matter most. Browser and OS help only on the generated data; on the public data their weights are "
        "zero. This suggests that our generator makes attackers' devices easier to recognise than they are in practice, so the public result should "
        "be trusted more."))
    p = para_after(p, (
        f"*What the score adds.* A rule has one fixed working point; a score can be moved. Read from the test curve in Fig. 3, the model would catch about "
        f"{100 * near:.0f}% of the public takeovers while challenging only about 6% of legitimate logins. We did not choose this point in advance, so it is a hint for "
        "future work and not a result. The score also adds a block tier and shows its reasons."))
    para_after(p, (
        f"*Trade-offs.* Across {len(seeds['seeds'])} generated datasets the model caught {pct(agg['proposed_detection']['mean'])} ± {pct(agg['proposed_detection']['std'])}% against "
        f"{pct(agg['baseline_detection']['mean'])} ± {pct(agg['baseline_detection']['std'])}%, and in one of them the baseline was better. The model usually costs a few more false challenges. "
        "Its computing cost is negligible in both cases; the network parts of the architecture cost far more than the scoring."))

    # ---- VIII. Limitations ----
    set_text(P_("[State the current limitations"), (
        "(i) Neither dataset is a raw log of real logins: the public one is synthesized from real logins by its authors, the other is "
        f"ours. (ii) The public test period has only {n_v['ato']} takeovers, so the intervals are wide. (iii) We use a sample of users, so signals that "
        "count accounts per IP are weaker than in the full data. (iv) The live demo uses the model and made-up users of the generated data. (v) We "
        "assume that an honest user always passes MFA and an attacker never does. (vi) The service uses HTTP, has no caller "
        "authentication, and has one NAT gateway, so one zone failure would cut outgoing internet access. (vii) The account type does not allow console "
        "sign-in for the member users. Future work: choose a lower challenge budget in advance and test it on new data, treat first logins "
        "separately, add HTTPS with a domain, and connect the service to an identity provider."))
    set_text(P_("[Summarise the problem"), (
        "We built a risk-adaptive authentication service on AWS that scores every login from behaviour and context and asks for MFA only when "
        "needed. It runs in its own network across two Availability Zones, is created from one template, and "
        f"scaled from two to four servers while answering {sc['total']['ok']:,} logins with {sc['total']['errors'] or 'no'} errors. On generated data with long user histories it caught "
        f"{pct(gp['detection_rate'])}% of takeovers against {pct(gb['detection_rate'])}% for static rules, with slightly more false challenges. On public data, where most users "
        f"log in only a few times, the methods are tied ({vp['TP']} against {vb['TP']} of {n_v['ato']}). Simple rules are therefore a strong "
        "reference. What the score adds is a challenge level that can be tuned, a block tier and a reason for each decision."))

    # ---- team ----
    set_text([x for x in doc.paragraphs if x.text.strip() == "TABLE IV"][-1], "TABLE V")
    fill_table(T[6], [[st["name"], st["id"], st["role"]] for st in team], header=["Member", "ID", "Main Responsibilities"])
    set_table_width(T[6], 3.4, [1, 0.6, 1.9])

    # ---- references ----
    refs = [
        "D. Freeman, S. Jain, M. Dürmuth, B. Biggio, and G. Giacinto, “Who are you? A statistical approach to measuring user "
        "authenticity,” in *Proc. Network and Distributed System Security Symp. (NDSS)*, San Diego, CA, USA, 2016.",
        "S. Wiefling, L. Lo Iacono, and M. Dürmuth, “Is this really you? An empirical study on risk-based authentication applied in "
        "the wild,” in *Proc. IFIP Int. Conf. ICT Systems Security and Privacy Protection (SEC)*, Lisbon, Portugal, 2019, pp. 134–148.",
        "S. Wiefling, P. R. Jørgensen, S. Thunem, and L. Lo Iacono, “Pump up password security! Evaluating and enhancing risk-based "
        "authentication on a real-world large-scale online service,” *ACM Trans. Privacy and Security*, vol. 26, no. 1, 2023.",
        "S. Rose, O. Borchert, S. Mitchell, and S. Connelly, “Zero trust architecture,” NIST, Gaithersburg, MD, USA, Special "
        "Publication 800-207, Aug. 2020.",
        "R. Ward and B. Beyer, “BeyondCorp: A new approach to enterprise security,” *;login:*, vol. 39, no. 6, pp. 6–11, Dec. 2014.",
        "Amazon Web Services, “Advanced security with threat protection (adaptive authentication),” *Amazon Cognito Developer Guide*, "
        "2026. [Online]. Available: https://docs.aws.amazon.com/cognito/. Accessed: Dec. 11, 2026.",
        "S. Wiefling, P. R. Jørgensen, S. Thunem, and L. Lo Iacono, *Login Data Set for Risk-Based Authentication*, Zenodo, 2022, "
        "doi: 10.5281/zenodo.6782156.",
        "J.-P. Makowski and D. Pöhn, “Evaluation of real-world risk-based authentication at online services revisited: Complexity "
        "wins,” in *Proc. Int. Conf. Availability, Reliability and Security (ARES)*, 2023, doi: 10.1145/3600160.3605024.",
        "V. Unsel, S. Wiefling, N. Gruschka, and L. Lo Iacono, “Risk-based authentication for OpenStack: A fully functional "
        "implementation and guiding example,” in *Proc. ACM Conf. Data and Application Security and Privacy (CODASPY)*, Charlotte, NC, "
        "USA, 2023, pp. 237–243, doi: 10.1145/3577923.3583634.",
        "K. Sasikumar and S. Nagarajan, “A hybrid machine learning and explainable AI framework for optimizing risk-based "
        "authentication,” *PLOS ONE*, vol. 21, no. 5, 2026.",
        "Z. Ombiro, “Friction control for risk-based authentication: The price of the guarantee in poisoned events,” "
        "arXiv:2612.09077, Dec. 2026 (preprint).",
    ]
    ref_pars = [x for x in doc.paragraphs if re.match(r"^\[\d\]\t", x.text)]
    last_ref = ref_pars[-1]
    for i, ref in enumerate(refs):
        if i < len(ref_pars):
            x = ref_pars[i]
        else:
            x = last_ref = para_after(last_ref, like=ref_pars[0])
        clear_runs(x)
        x.add_run(f"[{i + 1}]\t")
        add_runs(x, ref)
        for r in x.runs:
            r.font.color.rgb = None

    # ---- appendix ----
    ev = os.path.join(ROOT, "docs", "evidence")
    shots = [(n, c) for n, c in EVIDENCE if os.path.exists(os.path.join(ev, n))]
    app = {
        "Link to code": f"Code repository with README: {REPO_URL}",
        "Cloud storage path": f"s3://{bucket}/raw/ (rba-dataset.zip, rba-sample.csv.gz, logins.csv.gz) and /processed/",
        "Screenshots of the cloud console": "Screenshots of the AWS console: figures below",
        "Execution logs": "Execution logs: results/ec2_job.log and results/real_data/ec2_job.log, copied from S3",
        "Configuration details": f"Configuration: {region}, {itype} and t3.micro, AMI {cloud['image_id']}, seed 42, Python {env['python']}, "
                                 f"numpy {lib['numpy']}, pandas {lib['pandas']}, scikit-learn {lib['scikit-learn']}",
        "Billing or usage": "Billing or usage screenshot",
    }
    set_text(next(x for x in doc.paragraphs if x.text.startswith("Tick each item")), "Evidence for the cloud runs of 17 December 2026:")
    have_bill = any(n == "billing.png" for n, _ in shots)
    for key, text in app.items():
        x = next(y for y in doc.paragraphs if key in y.text)
        if key == "Billing or usage" and not have_bill:
            text += ": not attached yet; Section IV-D gives an estimate from measured use and list prices"
        set_text(x, text, keep=1)
        if key != "Billing or usage" or have_bill:
            x.runs[0].text = x.runs[0].text.replace("☐", "☑")
    for n, (name, text) in enumerate(shots, 1):
        pic = picture_par(x, os.path.join(ev, name))
        x = caption_after(pic, fig2, f"Fig. A{n}.", text)

    for x in doc.paragraphs:  # captions keep the template's 8 pt
        if re.match(r"^Fig\. A?\d+\. ", x.text) and not x.text.startswith("Fig. 4 "):
            for q in x.runs:
                q.font.size = Pt(8)
    for x in doc.paragraphs:  # guidance styling left in edited runs: make plain
        for r in x.runs:
            if r.font.color is not None and r.font.color.type is not None and str(r.font.color.rgb) == "1F4E79" \
                    and not r.text.startswith("["):
                r.font.color.rgb = None
                r.italic = None
    doc.save(out_path)
    return out_path


# screenshots in docs/evidence/, shown in the appendix when the file exists
EVIDENCE = [
    ("ec2_instances.png", "EC2 console: four web servers (t3.micro) in two zones after scaling, and the finished batch worker (m7i-flex.large)."),
    ("autoscaling_activity.png", "Auto Scaling group rba-web: the request alarm changed the number of servers from 2 to 4."),
    ("launch_template.png", "Launch template of the web servers: AMI, instance type t3.micro, key pair and security group."),
    ("load_balancer.png", "Application Load Balancer and its healthy targets."),
    ("vpc_map.png", "VPC resource map: two public and two private subnets in two Availability Zones, with their route tables."),
    ("s3_bucket.png", "S3 bucket with the code, model, processed, raw, results and seeds folders."),
    ("iam_users.png", "IAM users, one per team member."),
    ("dashboard_top.png", "CloudWatch dashboard during the scaling test: decisions, servers, requests and response time."),
    ("dashboard_bottom.png", "CloudWatch dashboard: CPU and the latest decisions from the application log."),
    ("alarm_history.png", "CloudWatch alarm \"many blocked logins\": it went off during the test and recovered."),
    ("cloudformation.png", "CloudFormation stack rba, deployed successfully (UPDATE_COMPLETE)."),
    ("lambda.png", "Lambda function rba-profile-loader, started by S3 when a new model is uploaded."),
    ("demo_block.png", "Live demo on EC2 behind the load balancer: an account takeover is blocked."),
    ("billing.png", "AWS credits on 17 December 2026: $180 available. The used amount still shows $0 because AWS updates this page about once a day."),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.path.join(ROOT, "results"))
    ap.add_argument("--out", default=os.path.join(ROOT, "report", "CS489_Phase2_Report.docx"))
    a = ap.parse_args()
    print("wrote", build(a.results, a.out))


if __name__ == "__main__":
    main()
