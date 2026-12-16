"""Fill the CS489 Phase 2 template with the project content and the measured results.

All numbers are read from results/ (metrics.json, dataset_summary.json,
pipeline_log.json, seed_summary.json, lambda_latency.json), so re-running the
pipeline on AWS and then this script regenerates a report that matches the
cloud run exactly. If the results were NOT produced on AWS, a red warning is
written at the top of the report.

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
from docx.shared import Inches, Pt, RGBColor
from docx.text.paragraph import Paragraph

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "CS489_Phase2_Report_Template.docx")
REPO_URL = "https://github.com/malakfoudh/Cloud-Computing"
# us-east-1 on-demand list prices (USD), checked against the AWS pricing pages; verify
# with the AWS Pricing Calculator before submission.
PRICE = {"t3.large": 0.0832, "m7i-flex.large": 0.09576, "t3.medium": 0.0416, "t3.xlarge": 0.1664, "lambda_gb_s": 0.0000166667,
         "lambda_req": 0.20 / 1e6, "apigw_req": 1.00 / 1e6, "ddb_wru": 0.625 / 1e6,
         "ddb_rru": 0.125 / 1e6, "s3_gb_month": 0.023,
         "s3_put": 0.005 / 1e3, "s3_get": 0.0004 / 1e3}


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


def set_table_width(table, inches):
    tblPr = table._tbl.tblPr
    w = tblPr.find(qn("w:tblW"))
    if w is None:
        w = OxmlElement("w:tblW")
        tblPr.append(w)
    w.set(qn("w:w"), str(int(inches * 1440)))
    w.set(qn("w:type"), "dxa")
    for gc in table._tbl.tblGrid.gridCol_lst:
        gc.set(qn("w:w"), str(int(inches * 1440 / len(table._tbl.tblGrid.gridCol_lst))))
    for row in table.rows:
        for c in row.cells:
            tcPr = c._tc.get_or_add_tcPr()
            tw = tcPr.find(qn("w:tcW"))
            if tw is None:
                tw = OxmlElement("w:tcW")
                tcPr.append(tw)
            tw.set(qn("w:w"), str(int(inches * 1440 / len(row.cells))))
            tw.set(qn("w:type"), "dxa")


def find_par(doc, startswith):
    for p in doc.paragraphs:
        if p.text.strip().startswith(startswith):
            return p
    raise KeyError(startswith)


def warn_par(after, text):
    p = para_after(after)
    r = p.add_run(text)
    r.bold = True
    r.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    r.font.size = Pt(9)
    return p


# --------------------------------------------------------------------------- content
def load(results):
    def j(name, default=None):
        path = os.path.join(results, name)
        return json.load(open(path)) if os.path.exists(path) else default
    return {"m": j("metrics.json"), "ds": j("dataset_summary.json"), "log": j("pipeline_log.json", {}),
            "seeds": j("seed_summary.json"), "lat": j("lambda_latency.json"),
            "out": json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
            if os.path.exists(os.path.join(ROOT, "deploy", "outputs.json")) else None}


def build(results, out_path):
    R = load(results)
    m, ds, seeds, lat, outs = R["m"], R["ds"], R["seeds"], R["lat"], R["out"]
    env = m["environment"]
    cloud = env["cloud"]
    on_aws = cloud.get("platform") == "AWS EC2"
    _out = os.path.join(ROOT, "deploy", "outputs.json")
    acct_type = json.load(open(_out)).get("account_type") if os.path.exists(_out) else None
    personal = acct_type == "personal"
    s3_mode = bool(outs) and outs.get("backend") == "s3"  # AWS Academy Sandbox: no DynamoDB / API Gateway
    ttl = bool(outs) and outs.get("lifecycle")
    volume = "gp2" if acct_type == "academy" else "gp3"
    itype = cloud.get("instance_type", "t3.large")
    region = cloud.get("region", "us-east-1")
    bucket = outs["bucket"] if outs else "rba-zt-<account-id>-us-east-1"
    B = m["main"]["Baseline (static rules)"]
    BS = m["main"]["Baseline, strict device rule"]
    P = m["main"]["Proposed (learned risk model)"]
    LF = m["main"]["Proposed, low-friction (max-F1)"]
    ISO = m["operating_points"]["iso_detection"]
    A = m["ablation"]
    th = m["thresholds"]["deployed"]
    eng, tim = m["engine"], m["timing"]
    steps = {s["step"]: s["seconds"] for s in R["log"].get("steps", [])}
    total_s = R["log"].get("total_seconds", tim["total_s"])
    hourly = PRICE.get(itype, PRICE["t3.large"])
    job_cost = hourly * total_s / 3600
    n_test_legit, n_test_ato = m["test_counts"]["legit"], m["test_counts"]["ato"]
    blk = A["Proposed (learned risk model)"]
    fc_red_lf = 1 - LF["false_challenge_rate"] / B["false_challenge_rate"]
    at = m["by_attack"]
    w = dict(zip(m["model"]["inputs"], m["model"]["weights"]))
    wu = dict(zip(m["model_unconstrained"]["inputs"], m["model_unconstrained"]["weights"]))
    where = (f"an Amazon EC2 {itype} instance in {region}" if on_aws
             else "a local development machine (NOT yet the AWS run)")
    worker = "the EC2 worker" if on_aws else "the local dry-run machine"
    lat_l = {r["concurrency"]: r for r in lat["levels"]} if lat else {}
    agg = seeds["aggregate"] if seeds else None

    doc = Document(TEMPLATE)
    P_ = lambda s: find_par(doc, s)  # noqa: E731
    T = doc.tables

    # ---- authors (team.json; missing values keep the template placeholder) ----
    team = json.load(open(os.path.join(ROOT, "team.json")))
    for cell, st in zip(T[0].rows[0].cells, team):
        for par in cell.paragraphs:
            for mark, val in (("[Student Name", st["name"]), ("[ID:", st["id"] and f"ID: {st['id']}"),
                              ("[email", st["email"])):
                if val and par.text.startswith(mark):
                    par.runs[0].text = val
                    par.runs[0].font.color.rgb = None  # filled in: no longer guidance blue

    # drop unused author columns and share the width between the others
    cells = T[0].rows[0].cells
    grid = T[0]._tbl.tblGrid.findall(qn("w:gridCol"))
    width = sum(int(g.get(qn("w:w"))) for g in grid) // len(team)
    for cell, g in list(zip(cells, grid))[len(team):]:
        cell._tc.getparent().remove(cell._tc)
        T[0]._tbl.tblGrid.remove(g)
    for cell, g in zip(T[0].rows[0].cells, grid):
        g.set(qn("w:w"), str(width))
        cell.width = width * 635  # twips to EMU

    # ---- title ----
    set_text(P_("[Project Title"), "Risk-Adaptive Authentication for Zero-Trust Cloud Access Using User Behaviour Analytics on AWS")
    guide = P_("Delete all blue italic guidance")
    if not on_aws:
        warn_par(guide, "PRELIMINARY DRAFT – the results below were produced by a local dry run, not on AWS. "
                        "Run deploy/launch_ec2_job.py and rebuild this report before submission.")
    remove_par(guide)

    # ---- abstract & index terms ----
    lat_txt = (f" The serverless decision API answered in a median of {lat_l[1]['p50_ms']:.0f} ms end to end "
               f"({lat_l[1]['lambda_server_p50_ms']:.0f} ms of it inside Lambda, including storage access)." if lat else "")
    set_text(P_("Abstract"), (
        "Zero-trust security verifies every access request instead of trusting users inside a network, but "
        "challenging every login with multi-factor authentication (MFA) creates friction that users resist. "
        "This paper presents a cloud-based risk-adaptive authentication prototype that computes a risk score for "
        "each login from its time, device, network location and the user's past behaviour, and asks for MFA only "
        "when the risk is high. The system runs on Amazon Web Services (AWS): Amazon Simple Storage Service (S3) "
        "holds the datasets and model artefacts, an Amazon Elastic Compute Cloud (EC2) worker performs "
        "preprocessing, training and experiments, and a serverless decision API built with " +
        ("AWS Lambda, with its live state in S3," if s3_mode else
         "Amazon API Gateway, AWS Lambda and Amazon DynamoDB") + " scores logins in real time. A static rule baseline (challenge on a new "
        "country or a new device) is compared with a proposed monotone learned risk model that combines "
        "user-behaviour log-likelihood ratios with zero-trust context signals such as impossible travel and "
        f"IP fan-out. On a stream of {ds['rows']:,} login attempts from {ds['users']:,} users with three kinds of "
        f"account takeover, the proposed approach raised takeover detection from {pct(B['detection_rate'])}% to "
        f"{pct(P['detection_rate'])}% and compromised-account detection from {pct(B['account_detection'])}% to "
        f"{pct(P['account_detection'])}% at a similar challenge rate, blocked {pct(blk['block_rate_ato'], 0)}% "
        f"of takeovers outright, and, in its low-friction setting, cut false challenges of legitimate users by "
        f"{pct(fc_red_lf, 0)}% while raising the F1-score from {B['f1']:.2f} to {LF['f1']:.2f}.{lat_txt}"), keep=2)
    set_text(P_("Index Terms"), "account takeover, AWS Lambda, cloud security, risk-based authentication, "
                                "user behaviour analytics, zero trust.", keep=2)

    # ---- I. Introduction ----
    p = set_text(P_("[Introduce the problem"), (
        "Stolen and reused passwords remain the most common way into cloud accounts. Zero-trust architectures "
        "respond by evaluating every request on its own merits rather than trusting a network location [4], [5]. "
        "The simplest zero-trust login policy, MFA on every sign-in, is secure but costly in user friction, while "
        "static rules such as \"challenge on a new country\" are easy to understand but either miss attackers who "
        "look local or challenge legitimate users who travel or change devices. Risk-based authentication (RBA) "
        "addresses this by estimating how likely a login is to come from the real account owner and requiring "
        "extra verification only for risky logins [1]–[3]."))
    p = para_after(p, (
        "The problem is a natural fit for the cloud. Login telemetry grows continuously and must be stored "
        "durably; profiles must be read and updated quickly from anywhere; traffic is "
        "bursty, for example during credential-stuffing waves; and the decision service must be highly available "
        "without paying for idle servers. Managed storage and serverless "
        "compute give these properties with little operational effort."))
    para_after(p, (
        "In Phase 1 we proposed scoring every login from time, device, location and past behaviour and requiring "
        "stronger verification only when risk is high, evaluated on detecting compromised accounts with few false "
        "challenges. In Phase 2 we implemented the full pipeline and a working real-time prototype on AWS."))
    bullets = [p_ for p_ in doc.paragraphs if p_.style.name == "List Paragraph"][:4]
    set_text(bullets[0], "A working cloud-based prototype of a risk-adaptive authentication service (score, then "
                         "allow, step up to MFA or block) deployed on AWS with " +
                         ("S3, EC2 and Lambda." if s3_mode else "S3, EC2, Lambda, API Gateway and DynamoDB."))
    set_text(bullets[1], f"A preprocessed login dataset of {ds['rows']:,} events stored in Amazon S3 and processed on EC2.")
    set_text(bullets[2], "A static-rule baseline and a proposed learned, monotone user-behaviour risk model, compared "
                         "experimentally with thresholds chosen on a validation split only.")
    set_text(bullets[3], (f"Preliminary results showing higher takeover detection at a similar challenge budget "
                          f"({pct(P['detection_rate'])}% vs. {pct(B['detection_rate'])}%) and a tunable low-friction "
                          f"mode with {pct(fc_red_lf, 0)}% fewer false challenges."))
    set_text(P_("[End with a one-sentence outline"), (
        "Section II reviews related work, Section III describes the dataset, Section IV the cloud architecture, "
        "Section V the methods, Section VI the experimental setup, Section VII the results, and Sections VIII and "
        "IX the limitations and conclusions."))

    # ---- II. Related Work ----
    p = set_text(P_("[Briefly review 3–6"), (
        "Freeman et al. [1] introduced a statistical RBA model that compares the probability of a login's IP "
        "address and user agent across all users with its probability for the claimed user, and showed on "
        "LinkedIn data that it separates attackers from owners far better than rules. It uses only login history "
        "and was evaluated offline. Our UBA component follows this likelihood-ratio idea, adds zero-trust context "
        "signals, and runs it as an online cloud service."))
    p = para_after(p, (
        "Wiefling et al. [2] studied RBA as deployed by major online services and found that the features and "
        "thresholds are undisclosed and differ widely, which makes such systems hard to reproduce or audit. In a "
        "later study on a large real single-sign-on service [3] they showed that IP- and user-agent-based RBA can "
        "strongly reduce account takeovers with few extra challenges, and published a login dataset [7] whose "
        "schema our data follows. Neither work provides a deployable cloud implementation."))
    p = para_after(p, (
        "NIST SP 800-207 [4] defines zero-trust architecture: a policy engine decides each access request from "
        "identity, device and context signals. Google's BeyondCorp [5] put this into practice for employees with "
        "managed devices. Both define architectures rather than a scoring algorithm, and BeyondCorp relies on a "
        "device inventory that consumer or bring-your-own-device logins do not have. Our system implements the "
        "policy-engine role for logins with behaviour-based signals only."))
    para_after(p, (
        "Amazon Cognito offers adaptive authentication that labels sign-ins as low, medium or high risk and can "
        "require MFA [6]. Its model is a black box that cannot be inspected, tuned against labelled incidents or "
        "used outside Cognito user pools. Our engine exposes every signal and its contribution, lets the operator "
        "choose the challenge budget, and can sit behind any identity provider."))

    # ---- III. Dataset ----
    set_text(P_("[Name the dataset"), (
        "Public login data with labelled account takeovers is scarce because login logs are highly sensitive. The "
        "largest public set, the RBA dataset of Wiefling et al. [7], has no geolocation coordinates and very few "
        "takeover labels. We therefore built a reproducible generator (rba/generate_data.py) that produces login "
        "telemetry with the same schema, plus coordinates. Legitimate behaviour includes realistic benign "
        "anomalies: travel (25% of users), new and shared devices, VPN use, dynamic IP changes, browser "
        "auto-updates and password typos. Three attack campaigns are injected: credential stuffing from bot and "
        "proxy IP addresses, phishing-based takeovers from another country, and targeted local takeovers that "
        "imitate the victim's country, network type and device. Our preprocessing also maps the Kaggle RBA dataset "
        "so it can be used in the final phase. Table I summarises the data."))
    fill_table(T[1], [
        ["Name and source", "Synthetic RBA login telemetry (own generator, seed 42; schema of [7])"],
        ["Size", f"{ds['rows']:,} login attempts, {ds['users']:,} users, 120 days"],
        ["Features / attributes", "11: IP, ASN, country, city, lat/lon, device type, OS, browser, hour of day, success"],
        ["Classes / labels", f"legitimate vs. account takeover ({ds['ato_logins']} takeover logins, "
                             f"{ds['compromised_accounts']} accounts); attack type"],
        ["Train / validation / test split", "60 / 20 / 20 % by time (warm-up, validation, test)"],
        ["Cloud storage location", f"s3://{bucket}/raw/ and /processed/"],
    ])

    p = set_text(P_("[Describe each preprocessing step"), (
        "Preprocessing (rba/preprocess.py) runs on the EC2 worker and reads the raw file directly from S3. The "
        "steps are: (1) map the schema (synthetic or Kaggle columns); (2) drop rows without a user or timestamp; "
        "(3) normalise strings and replace missing categorical values with \"unknown\"; (4) reduce browser and OS "
        "versions to the major version; (5) remove duplicate events "
        f"({ds['duplicates_removed']} removed); (6) derive epoch time and a four-hour time-of-day bin; (7) sort "
        "chronologically and split by time into warm-up (60%), validation (20%) and test (20%) periods. A "
        "temporal split prevents future behaviour from leaking into user profiles. No encoding or normalisation "
        "is needed for the categorical features because the model works with frequency counts. Class imbalance "
        f"(takeovers are {100 * ds['ato_logins'] / ds['successful_logins']:.2f}% of successful logins) is handled "
        "with class weights during training rather than by resampling, so that measured false-challenge rates "
        "stay realistic."))
    set_text(P_("[Explain how the raw and processed data"), (
        f"All artefacts live in one private bucket, s3://{bucket}, organised by prefix: raw/ (generated telemetry, "
        "gzip CSV), processed/ (clean event stream and dataset_summary.json), results/<run-id>/ (metrics, scored "
        "logins, figures, job log), model/ (risk-model configuration, population statistics and user profiles "
        "consumed by Lambda) and code/ (the code bundle pulled by EC2). Public access is blocked at bucket level, "
        "objects are encrypted with SSE-S3, and only the EC2 instance role and the Lambda role can read them."))

    # ---- IV. Architecture ----
    set_text(P_("[Describe the end-to-end flow"), (
        "Fig. 1 shows the two paths of the system. In the batch path, the code bundle and raw data are stored in "
        "S3 (1); an EC2 worker started by deploy/launch_ec2_job.py preprocesses the data, replays the login "
        "stream, trains the risk model, runs all experiments and writes processed data, results and model "
        "artefacts back to S3 (2), then terminates itself. In the real-time path, a client (the login service or "
        "our web demo) sends the context of a login that passed the password check " +
        ("over HTTPS to the Function URL of " if s3_mode else "to API Gateway, which invokes ") +
        "the Lambda risk engine. Lambda loads the model and population statistics from S3 at cold start (3), reads "
        f"the user's behaviour profile from {'S3' if s3_mode else 'DynamoDB'}, updates the per-IP sliding window, computes the risk score "
        "and returns ALLOW, STEP_UP or BLOCK. Every decision is written to " +
        ("an audit prefix in S3" if s3_mode else "a DynamoDB audit table") + " and to "
        "CloudWatch Logs. Profiles learned in batch are bulk-loaded into " +
        ("the live state prefix in S3" if s3_mode else "DynamoDB") + " (4) and are then updated online "
        "after every allowed or MFA-verified login. " +
        ("The AWS Academy Sandbox used for this run does not allow creating DynamoDB tables, so the live state is "
         "kept as one small JSON object per user and per decision in S3. The handler supports both stores, and "
         "DynamoDB remains the better choice in production because of its lower latency and atomic updates."
         if s3_mode else "IAM roles give each component only the access it needs.")))
    picture_in_cell(T[2].rows[0].cells[0], os.path.join(ROOT, "docs", "architecture.png"), 6.8)
    set_table_width(T[2], 7.0)
    fig1_cap = P_("Fig. 1.")
    set_text(fig1_cap, "Cloud architecture of the proposed risk-adaptive authentication system on AWS, showing the "
                       "services used and the batch (top) and real-time (bottom) data flows.", keep=1)
    # make Fig. 1 span both columns: end the 2-column section before it, a 1-column section after it
    before = Paragraph(T[2]._tbl.getprevious(), fig1_cap._parent)
    section_break_after(before, 2)
    section_break_after(fig1_cap, 1)

    live_rows = ([
        ["Lambda Function URL", "HTTPS decision API", "4 routes, CORS, public (prototype)"],
        ["Amazon S3 (state/)", "Profiles, IP windows, audit log",
         "JSON objects, SSE-S3" + (", lifecycle expiry" if ttl else "")],
    ] if s3_mode else [
        ["Amazon API Gateway", "HTTPS decision API", "HTTP API, 4 routes, CORS, $default stage"],
        ["Amazon DynamoDB", "Profiles, IP windows, audit log", "3 tables, on-demand, TTL, encrypted"],
    ])
    fill_table(T[3], [
        ["Amazon S3", "Raw / processed data, results, model, code", f"{region}, Standard, SSE-S3, public access blocked"],
        ["Amazon EC2", "Preprocessing, training, experiments", f"{itype}, 2 vCPU, {4 if itype == 't3.medium' else 8} GiB, AL2023, 16 GB {volume} (encrypted), IMDSv2"],
        ["AWS Lambda", "Real-time risk engine", "Python 3.12, 512 MB, 10 s timeout"],
        *live_rows,
        ["Amazon CloudWatch", "Decision logs and metrics", "Lambda log group, default retention"],
        ["AWS IAM", "Access control", "Least-privilege Lambda and EC2 roles" if personal else "LabRole / LabInstanceProfile"],
    ])

    set_text(P_("[Describe IAM roles/users"), (
        "The Lambda function and the EC2 worker run under IAM roles, never with user keys. " + (
        "deploy/aws_setup.py creates two least-privilege roles: the Lambda role can only write logs, read "
        "s3://bucket/model/* and get, put and update items in the three tables; the EC2 role can only list, read and "
        "write the project bucket. Developer credentials belong to an IAM user, are kept in " if personal else
        "In AWS Academy the provided LabRole and LabInstanceProfile are used because the lab does not allow creating "
        "roles; in a normal account deploy/aws_setup.py creates least-privilege roles instead. Developer credentials "
        "are temporary STS credentials kept in ") +
        "~/.aws/credentials and are never stored in code or in the repository (.gitignore). S3 blocks all public "
        "access and uses SSE-S3; " + ("the EC2 volume is" if s3_mode else "DynamoDB tables and the EC2 volume are") +
        " encrypted at rest; EC2 requires IMDSv2 tokens; the API is served only over HTTPS. " +
        (("S3 lifecycle rules delete the IP windows after one day and the audit records after 30 days, "
          "limiting how long personal data is kept. " if ttl else "") if s3_mode else
         "The audit table and the IP windows expire automatically through DynamoDB TTL, limiting how long personal "
         "data is kept. ") + "The prototype API has no authorizer; in production "
        "it would be callable only by the login service through an IAM or JWT authorizer inside the identity "
        "provider's sign-in flow."))

    lat_reqs = sum(r["requests"] for r in lat["levels"]) if lat else 1200
    if s3_mode:  # per login: 1 GET, up to 3 PUTs, 1 LIST; about 0.2 s of Lambda at 0.5 GB
        lam_cost = lat_reqs * (PRICE["lambda_req"] + 0.2 * 0.5 * PRICE["lambda_gb_s"]
                               + 4 * PRICE["s3_put"] + PRICE["s3_get"])
        load_cost = ds["users"] * PRICE["s3_put"]
    else:
        lam_cost = lat_reqs * (PRICE["lambda_req"] + PRICE["apigw_req"] + 0.03 * 0.5 * PRICE["lambda_gb_s"]
                               + 3 * PRICE["ddb_wru"] + PRICE["ddb_rru"])
        load_cost = ds["users"] * PRICE["ddb_wru"]
    set_text(P_("[Report the cloud resources consumed"), (
        f"The complete EC2 job ran for {total_s / 60:.1f} min on a {itype} instance priced at "
        f"${hourly:.4f} per hour, which is ${job_cost:.4f} per run. Storage is about 60 MB in S3 "
        f"(${0.06 * PRICE['s3_gb_month']:.4f} per month). The {lat_reqs:,} requests of the load test cost about "
        f"${lam_cost:.4f} in {'Lambda and S3' if s3_mode else 'Lambda, API Gateway and DynamoDB'} request charges. "
        f"Loading {ds['users']:,} profiles costs {ds['users']:,} {'S3' if s3_mode else 'DynamoDB'} writes (${load_cost:.4f}). "
        "Even with repeated runs during development the estimated total stays well below one US "
        "dollar" + ". These are estimates from measured usage and us-east-1 on-demand list prices, not billed amounts" +
        ("" if personal else "; the AWS Academy Sandbox showed us no budget or billing figures") + "."))

    # ---- V. Methodology ----
    set_text(P_("[Describe the baseline solution"), (
        "The baseline is the static policy many services use: challenge with MFA if the login comes from a "
        "country never seen for the account, or from a device (browser family plus operating system) never seen "
        "for the account; the first login of an account is always challenged. It has no parameters to tune, it "
        "is easy to explain, and it reflects how \"new sign-in\" checks are commonly implemented, so it is a fair "
        "reference. A stricter variant that treats every browser version as a new device is also reported."))
    p = set_text(P_("[Describe your proposed improvement"), (
        "The proposed engine replaces the yes/no rules with a graded risk score that combines three parts. "
        "First, for each feature k in {IP, ASN, country, browser, OS, device type, hour bin}, a user-behaviour "
        "analytics (UBA) term compares how common the observed value v is in the whole population with how common "
        "it is for user u, following [1], with Bayesian smoothing so that unseen values receive a finite "
        "penalty that grows with the length of the user's history:"))
    eq = P_("[Equation, e.g.")
    set_text(eq, "r_k = log[ p̂(v) / p̂(v | u) ],  p̂(v | u) = (c_u(v) + α·p̂(v)) / (n_u + α)\t(1)")
    e2 = para_after(eq, "", like=eq)
    e2.add_run("speed = d_haversine(ℓ_last, ℓ) / Δt,   fan-out = |accounts(IP, 1 h)|\t(2)")
    t1 = para_after(eq, (
        "where c_u(v) is how often user u used value v, n_u is the user's number of verified logins and α = 1. "
        "Positive r_k means the value is unusual for this user, negative means it is habitual. Second, zero-trust "
        "context signals are computed on every request: travel speed since the last verified login, the number "
        "of distinct accounts tried from the same IP in the last hour (credential stuffing), recent failed "
        "passwords on the account and the time since the last login:"), like=p)
    t2 = para_after(e2, (
        "Third, a logistic regression combines the 13 standardised inputs f_j into one risk logit. All weights are "
        "constrained to be non-negative (a monotone model): a more anomalous signal can never lower the risk, so "
        "an attacker cannot gain a lower score by looking more unusual:"), like=p)
    e3 = para_after(t2, "", like=eq)
    e3.add_run("z = b + Σ_j β_j (f_j − μ_j) / σ_j,  β_j ≥ 0\t(3)")
    t3 = para_after(e3, (
        "The model is fitted on the warm-up period only, with class-balanced weights and L2 regularisation. The "
        "decision has three tiers, with thresholds τ_s (step-up) and τ_b (block) chosen on the validation period:"),
        like=p)
    e4 = para_after(t3, "", like=eq)
    e4.add_run("ALLOW if z < τ_s;  STEP_UP (MFA) if τ_s ≤ z < τ_b;  BLOCK if z ≥ τ_b\t(4)")
    para_after(e4, (
        "τ_b is set so that at most 0.05% of legitimate validation logins would be blocked. τ_s is set to the "
        "baseline's validation challenge rate, which compares both methods at the same user-friction budget. A "
        "second, low-friction τ_s that maximises validation F1 is also reported. Profiles learn only from logins "
        "that are allowed or pass MFA, so an attacker who is challenged cannot poison the victim's profile."),
        like=p)

    lib = env["libs"]
    set_text(P_("[Programming language, libraries"), (
        f"The prototype is written in Python {env['python']} with NumPy {lib['numpy']}, pandas {lib['pandas']}, "
        f"scikit-learn {lib['scikit-learn']}, SciPy (constrained L-BFGS-B fit), Matplotlib and boto3. The scoring "
        "core (rba/scoring.py) is pure Python without dependencies and is shipped unchanged inside the Lambda "
        "package, so the scores measured in the experiments are exactly the scores served online. Main modules: "
        "generate_data, preprocess, engine (chronological replay: score first, learn after verification), "
        "experiments, plots and pipeline. The cloud side is in lambda_fn/handler.py and deploy/ (resource "
        "provisioning with boto3, the EC2 job launcher, profile loader, load test and teardown); demo/index.html "
        f"is the live demo page. Code repository: {REPO_URL}."))

    # ---- VI. Experimental setup ----
    seed_txt = (f" To check robustness, the full experiment was repeated with {len(seeds['seeds'])} different data "
                f"seeds ({', '.join(map(str, seeds['seeds']))})." if seeds else "")
    set_text(P_("[Describe the execution environment"), (
        f"All experiments ran on {where} ({env.get('cpus', '?')} vCPU, Python {env['python']}"
        + (f", instance {cloud['instance_id']}" if on_aws else "") + "), reading inputs from and writing outputs "
        "to S3. The live API was measured from a client outside AWS over the public internet. Each successful "
        "password login is a test case: positives are takeover logins, negatives are legitimate logins. Metrics are "
        "the detection rate (share of takeover logins challenged or blocked), the false-challenge rate (share of "
        "legitimate logins challenged, which measures user friction), precision, F1, ROC AUC, and "
        "compromised-account detection (share of compromised accounts with at least one challenged takeover "
        "login). These measure the project goal directly: catch compromised accounts with few false challenges. "
        f"Hyperparameters: α = 1, per-term clipping [−3, 6], L2 = 1, 1-hour context windows, 900 km/h travel limit. "
        f"The test period has {n_test_legit:,} legitimate and {n_test_ato} takeover logins. Random seed 42 is used "
        f"for data, model and sampling, so runs are reproducible.{seed_txt}"))

    # ---- VII. Results ----
    set_text(P_("[Report genuine results"), (
        f"Table III compares the methods on the test period. At a similar challenge rate "
        f"({pct(P['false_challenge_rate'], 2)}% vs. {pct(B['false_challenge_rate'], 2)}%), the proposed model "
        f"detects {pct(P['detection_rate'])}% of takeover logins against {pct(B['detection_rate'])}% for the "
        f"baseline, and {pct(P['account_detection'])}% of compromised accounts against "
        f"{pct(B['account_detection'])}%. With the low-friction threshold it challenges only "
        f"{pct(LF['false_challenge_rate'], 2)}% of legitimate logins ({pct(fc_red_lf, 0)}% fewer than the "
        f"baseline) and reaches the highest F1 ({LF['f1']:.2f}), at the cost of lower detection "
        f"({pct(LF['detection_rate'])}%). The stricter device rule challenges {pct(BS['false_challenge_rate'], 1)}% "
        "of legitimate logins, mostly after browser updates, without detecting more. Time is the total scoring time "
        f"for all logins on {worker} (plus training for the proposed model); cost is that time at the "
        f"{itype} price."))
    b_time = eng["baseline_time_s"]
    p_time = eng["score_time_s"] + tim["train_s"]
    rows3 = [
        ["Baseline (static rules)", pct(B["detection_rate"]), pct(B["false_challenge_rate"], 2), f"{B['f1']:.3f}",
         f"{b_time:.2f}", f"{hourly * b_time / 3600:.6f}"],
        ["Proposed (same budget)", pct(P["detection_rate"]), pct(P["false_challenge_rate"], 2), f"{P['f1']:.3f}",
         f"{p_time:.2f}", f"{hourly * p_time / 3600:.6f}"],
        ["Proposed (low-friction)", pct(LF["detection_rate"]), pct(LF["false_challenge_rate"], 2),
         f"{LF['f1']:.3f}", f"{p_time:.2f}", f"{hourly * p_time / 3600:.6f}"],
        ["Improvement (same budget)", f"{100 * (P['detection_rate'] - B['detection_rate']):+.1f} pp",
         f"{100 * (P['false_challenge_rate'] - B['false_challenge_rate']):+.2f} pp",
         f"{P['f1'] - B['f1']:+.3f}", f"{100 * (p_time / b_time - 1):+.0f} %", "≈ 0"],
    ]
    # the template table has 5 columns; add a 6th by cloning the last cell of every row
    for tr in T[4]._tbl.tr_lst:
        if len(tr.tc_lst) < 6:
            tr.append(deepcopy(tr.tc_lst[-1]))
    grid = T[4]._tbl.tblGrid
    if len(grid.gridCol_lst) < 6:
        grid.append(deepcopy(grid.gridCol_lst[-1]))
    fill_table(T[4], rows3, header=["Approach", "Detect. (%)", "False ch. (%)", "F1", "Time (s)", "Cost ($)"])
    set_table_width(T[4], 3.4)

    picture_in_cell(T[5].rows[0].cells[0], os.path.join(results, "figures", "fig_comparison.png"), 3.25)
    fig2 = P_("Fig. 2.")
    set_text(fig2, "Detection rate (left) and false-challenge rate (right) on the test period, in percent of "
                   "takeover and legitimate logins respectively. Higher detection and lower false challenges are better.",
             keep=1)
    # extra figures and ablation table after Fig. 2
    pic = picture_par(fig2, os.path.join(results, "figures", "fig_roc.png"))
    cap3 = caption_after(pic, fig2, "Fig. 3.", "Detection rate versus false-challenge rate on the test period "
                         "(ROC curves, x-axis truncated at 3%). Dots mark the baseline and the deployed operating point.")
    abl_intro = para_after(cap3, (
        f"Fig. 3 and Table IV show where the gain comes from. The unsupervised UBA score alone already reaches an "
        f"AUC of {A['UBA only (unsupervised)']['auc']:.3f}; adding context signals improves it slightly; learning "
        f"the weights raises low-false-challenge detection further. An unconstrained regression reaches "
        f"AUC {A['Learned model, unconstrained']['auc']:.3f}, but it learned negative weights for failed passwords "
        f"({wu['failed_attempts']:.2f}) and impossible travel ({wu['impossible_travel']:.2f}). In our functional "
        "test of the Lambda engine it allowed an obvious takeover (new country, headless browser, impossible "
        "travel, three failed passwords). The monotone model blocks this login and loses almost no accuracy, "
        "so it is the one we deploy."), like=find_par(doc, "Table III compares"))
    tl = para_after(abl_intro, "TABLE IV", like=P_("TABLE III"))
    tl2 = para_after(tl, "Ablation of the Proposed Risk Score (Test Period)", like=P_("Comparison of Baseline"))
    t_abl = table_after(tl2, T[4], ["Variant", "AUC", "Detect. (%)", "False ch. (%)", "F1"], [
        [k.replace(" (unsupervised)", "").replace("Proposed (learned risk model)", "Learned, monotone (ours)"),
         f"{v['auc']:.4f}", pct(v["detection_rate"]), pct(v["false_challenge_rate"], 2), f"{v['f1']:.3f}"]
        for k, v in A.items()])
    set_table_width(t_abl, 3.4)
    note = para_after(tl2)          # lands between caption and table ...
    t_abl._tbl.addnext(note._p)     # ... so move it below the table (spacer line)
    note_txt = para_after(note, (
        "Variants in Table IV use the max-F1 validation threshold. "
        f"With its block tier, the deployed model blocks {pct(blk['block_rate_ato'], 0)}% of takeover logins outright "
        f"while blocking only {pct(blk['block_rate_legit'], 2)}% of legitimate ones; the baseline can only challenge."),
        like=find_par(doc, "Table III compares"))
    pic4 = picture_par(note_txt, os.path.join(results, "figures", "fig_by_attack.png"))
    caption_after(pic4, fig2, "Fig. 4.", "Detection rate per attack type on the test period (n = takeover logins "
                  "of each type), baseline vs. proposed at the same challenge budget.")

    # ---- B. Cloud performance ----
    scal = m.get("scaling", [])
    perf = (f"On {worker} the end-to-end job took {total_s:.0f} s: data generation "
            f"{steps.get('generate', 0):.0f} s, preprocessing from S3 {steps.get('preprocess', 0):.0f} s and the "
            f"main experiment {steps.get('experiments', 0):.0f} s. The streaming engine processed "
            f"{tim['events_per_s']:,.0f} login events per second on one core; scoring one login takes "
            f"{eng['mean_score_latency_us']:.1f} µs for the proposed model and "
            f"{eng['mean_baseline_latency_us']:.1f} µs for the rules, so model cost is negligible compared with "
            f"network and database latency. Model training took {tim['train_s']:.2f} s.")
    if scal:
        perf += (f" Fig. 5 shows that batch time grows linearly with the data: {scal[0]['events']:,} events took "
                 f"{scal[0]['seconds']:.1f} s and {scal[-1]['events']:,} events {scal[-1]['seconds']:.1f} s, at a "
                 "constant throughput, so larger datasets can be processed by sharding users across workers.")
    if lat:
        lv = lat["levels"]
        perf += (f" The live API (Fig. 6) answered {sum(r['requests'] for r in lv):,} replayed test logins with "
                 f"{sum(r['errors'] for r in lv)} errors. The median end-to-end latency was {lv[0]['p50_ms']:.0f} ms "
                 f"with one client and {lv[-1]['p50_ms']:.0f} ms (p95 {lv[-1]['p95_ms']:.0f} ms) with "
                 f"{lv[-1]['concurrency']} concurrent clients, where throughput reached {lv[-1]['throughput_rps']:.0f} "
                 "requests per second. Lambda scaled out automatically with no configuration. The time inside Lambda, "
                 f"including {'S3' if s3_mode else 'DynamoDB'} reads and writes, was {lv[0]['lambda_server_p50_ms']:.0f} ms "
                 "at the median; the rest is mostly the network path from the client, which opens a new TLS "
                 "connection for every request.")
    else:
        perf += " [TODO: run deploy/load_test.py against the deployed API and rebuild the report to add the live-API latency results here.]"
    p = set_text(P_("[Report cloud-specific measurements"), perf)
    if scal:
        pic5 = picture_par(p, os.path.join(results, "figures", "fig_scaling.png"))
        p = caption_after(pic5, fig2, "Fig. 5.", "Batch processing time on the EC2 worker for growing subsets of "
                          "users (x-axis: thousands of login events; labels: throughput).")
    if lat and os.path.exists(os.path.join(results, "figures", "fig_lambda_latency.png")):
        pic6 = picture_par(p, os.path.join(results, "figures", "fig_lambda_latency.png"))
        caption_after(pic6, fig2, "Fig. 6.", "End-to-end latency of POST /login-risk (" +
                      ("Lambda and S3" if s3_mode else "API Gateway, Lambda and DynamoDB") + ") versus the number of concurrent clients (p50 and p95, ms).")

    # ---- C. Discussion ----
    fcc = m["false_challenge_causes"]
    disc = (
        "The proposed model is better at catching takeovers because it weighs evidence instead of applying hard "
        "rules. A stolen password used from a new network with the victim's usual browser can pass the baseline, "
        "because nothing is \"new\" at country or device level, but the model sees an unusual IP address and ASN "
        "together with an unusual hour or a long-dormant account. The learned weights confirm this: the IP and "
        f"ASN terms ({w['ip']:.2f}, {w['asn']:.2f}) and the browser term ({w['browser']:.2f}) dominate"
        + (". The country weight is zero once IP and ASN are known, because a new country almost always comes "
           "with a new network. " if w["country"] == 0 else f", while country adds {w['country']:.2f}. ")
        +
        f"The two methods challenge different legitimate users: {fcc['baseline']['count'] - fcc['baseline']['new_country']} "
        f"of the baseline's {fcc['baseline']['count']} false challenges are caused by a new device in a known "
        f"country, while the proposed model's {fcc['proposed']['count']} are spread over network changes and travel "
        f"({fcc['proposed']['new_country']} from a new country); asking a user on an unknown network for MFA is the "
        "behaviour zero trust intends, whereas re-challenging a known user after a phone upgrade is not. "
        f"Targeted local attacks remain the hardest case ({pct(at['targeted']['proposed'], 0)}% vs. "
        f"{pct(at['targeted']['baseline'], 0)}% detected, n = {at['targeted']['n']}): an attacker who copies the "
        "victim's country, ISP type and device leaves little behavioural signal. "
        "The main trade-off is the step-up threshold. A security-first setting matches the baseline's friction and "
        "detects more, while a usability-first setting removes most false challenges but misses about "
        f"{pct(1 - LF['detection_rate'], 0)}% of takeovers. The baseline cannot offer this choice, and it cannot block. ")
    if agg:
        disc += (f"Across {len(seeds['seeds'])} data seeds the advantage holds: detection "
                 f"{pct(agg['proposed_detection']['mean'])} ± {pct(agg['proposed_detection']['std'])}% vs. "
                 f"{pct(agg['baseline_detection']['mean'])} ± {pct(agg['baseline_detection']['std'])}%, account "
                 f"detection {pct(agg['proposed_account_detection']['mean'])}% vs. "
                 f"{pct(agg['baseline_account_detection']['mean'])}%, at false-challenge rates of "
                 f"{pct(agg['proposed_fcr']['mean'], 2)}% vs. {pct(agg['baseline_fcr']['mean'], 2)}%. ")
    disc += (f"At exactly the baseline's detection level the proposed model's false-challenge rate on this test "
             f"split was {pct(ISO['false_challenge_rate'], 2)}% vs. {pct(B['false_challenge_rate'], 2)}%, so in "
             "this preliminary evaluation the gain is in detection and flexibility rather than in fewer challenges "
             "at equal detection. The cloud cost per decision is negligible; latency is dominated by "
             "network and storage access rather than by the model.")
    set_text(P_("[Interpret the results"), disc)

    # ---- VIII. Limitations ----
    set_text(P_("[State the current limitations"), (
        "The results are preliminary. (i) The data is synthetic. Although its schema and benign anomalies follow "
        "published measurements, real attackers and users may behave differently, so the final phase will "
        "evaluate on the public RBA dataset [7], which the preprocessing already supports. (ii) The test period "
        f"contains only {n_test_ato} takeover logins and {at['targeted']['n']} targeted ones, so per-attack rates "
        "have wide confidence intervals. (iii) The offline replay assumes that a legitimate user always passes "
        "MFA and an attacker never does. (iv) Population statistics in Lambda are a batch snapshot and are not "
        "updated online. (v) The API has no authorizer and is not yet integrated with an identity provider. " +
        ("" if personal else "(vi) AWS Academy limits session length, IAM and services, which shaped the design. ") +
        "Future work: evaluation on "
        "real data, integration as an Amazon Cognito custom-authentication challenge, streaming ingestion with "
        "Amazon Kinesis, scheduled retraining, per-user adaptive thresholds and device-binding signals."))
    # ---- IX. Conclusion ----
    set_text(P_("[Summarise the problem"), (
        "We built and deployed on AWS a risk-adaptive authentication service for zero-trust access that scores "
        "every login from behaviour and context and asks for MFA only when risk is high. Batch processing runs on "
        "EC2 with data in S3, and real-time decisions are served by " +
        ("Lambda with state in S3" if s3_mode else "API Gateway, Lambda and DynamoDB") + " with the "
        "same scoring code. Against a static-rule baseline the monotone learned model detected "
        f"{pct(P['detection_rate'])}% instead of {pct(B['detection_rate'])}% of takeover logins at a similar "
        f"challenge rate, blocked {pct(blk['block_rate_ato'], 0)}% of takeovers outright, and in its "
        f"low-friction mode reduced false challenges by {pct(fc_red_lf, 0)}%."))

    # ---- team / table numbering ----
    team_label = [p_ for p_ in doc.paragraphs if p_.text.strip() == "TABLE IV"][-1]
    set_text(team_label, "TABLE V")
    fill_table(T[6], [[st["name"], st["id"], st["role"]] for st in team])

    # ---- references ----
    refs = [
        "D. Freeman, S. Jain, M. Dürmuth, B. Biggio, and G. Giacinto, “Who are you? A statistical approach to "
        "measuring user authenticity,” in *Proc. Network and Distributed System Security Symp. (NDSS)*, San "
        "Diego, CA, USA, 2016.",
        "S. Wiefling, L. Lo Iacono, and M. Dürmuth, “Is this really you? An empirical study on risk-based "
        "authentication applied in the wild,” in *Proc. IFIP Int. Conf. ICT Systems Security and Privacy "
        "Protection (SEC)*, Lisbon, Portugal, 2019, pp. 134–148.",
        "S. Wiefling, P. R. Jørgensen, S. Thunem, and L. Lo Iacono, “Pump up password security! Evaluating and "
        "enhancing risk-based authentication on a real-world large-scale online service,” *ACM Trans. Privacy "
        "and Security*, vol. 26, no. 1, 2023.",
        "S. Rose, O. Borchert, S. Mitchell, and S. Connelly, “Zero trust architecture,” NIST, Gaithersburg, "
        "MD, USA, Special Publication 800-207, Aug. 2020.",
        "R. Ward and B. Beyer, “BeyondCorp: A new approach to enterprise security,” *;login:*, vol. 39, "
        "no. 6, pp. 6–11, Dec. 2014.",
        "Amazon Web Services, “Advanced security with threat protection (adaptive authentication),” "
        "*Amazon Cognito Developer Guide*, 2026. [Online]. Available: https://docs.aws.amazon.com/cognito/. "
        "Accessed: Dec. 11, 2026.",
        "S. Wiefling, P. R. Jørgensen, S. Thunem, and L. Lo Iacono, *Login Data Set for Risk-Based Authentication*, "
        "Kaggle, 2022. [Online]. Available: https://www.kaggle.com/datasets/dasgroup/rba-dataset",
        "Amazon Web Services, “What is AWS Lambda?” *AWS Lambda Developer Guide*, 2026. [Online]. "
        "Available: https://docs.aws.amazon.com/lambda/. Accessed: Dec. 11, 2026.",
    ]
    ref_pars = [p_ for p_ in doc.paragraphs if re.match(r"^\[\d\]\t", p_.text)]
    last = ref_pars[-1]
    for i, ref in enumerate(refs):
        if i < len(ref_pars):
            p_ = ref_pars[i]
        else:
            p_ = para_after(last, like=ref_pars[0])
            last = p_
        clear_runs(p_)
        p_.add_run(f"[{i + 1}]\t")
        add_runs(p_, ref)
        for r in p_.runs:
            r.font.color.rgb = None

    # ---- appendix (items stay unticked: attach the evidence, then tick) ----
    app = {
        "Link to code": f"Code repository with README explaining how to run the project: {REPO_URL}",
        "Cloud storage path": f"Dataset paths: s3://{bucket}/raw/logins.csv.gz and s3://{bucket}/processed/events.csv.gz",
        "Screenshots of the cloud console": "Screenshots below: EC2 instance (rba-experiment-runner), S3 bucket, live demo decision",
        "Execution logs": "Execution logs: results/ec2_job.log and results/pipeline_log.json in the repository "
                          "(copied from S3)",
        "Configuration details": f"Configuration: {region}, {itype}, Lambda Python 3.12 / 512 MB, seed 42, "
                                 f"Python {env['python']}, numpy {lib['numpy']}, pandas {lib['pandas']}, "
                                 f"scikit-learn {lib['scikit-learn']}",
        "Billing or usage": "Usage and cost: the AWS Academy Sandbox showed no budget or billing figures, so there is no billing "
                            "screenshot; Section IV-D estimates the cost from measured usage and list prices",
    }
    set_text(next(p for p in doc.paragraphs if p.text.startswith("Tick each item")),
             "Evidence for the cloud run of 16 December 2026:")
    for key, txt in app.items():
        p_ = next(p for p in doc.paragraphs if key in p.text)
        set_text(p_, txt, keep=1)
        if key != "Billing or usage":  # no billing screenshot exists, so it stays unticked
            p_.runs[0].text = p_.runs[0].text.replace("\u2610", "\u2611")
    like = next(p for p in doc.paragraphs if p.text.startswith("Fig. 2"))
    for n, (name, cap) in enumerate((
            ("ec2_running.png", "EC2 console during the run: rba-experiment-runner (t3.medium). The other two instances belong to the lab."),
            ("s3_bucket.png", "S3 console: the project bucket, created on 16 December 2026."),
            ("demo_block.png", "Live demo: the Lambda API blocks an account takeover.")), 1):
        pic = picture_par(p_, os.path.join(ROOT, "docs", "evidence", name))
        p_ = caption_after(pic, like, f"Fig. A{n}.", cap)

    # ---- any guidance styling left in edited runs: make plain ----
    for p_ in doc.paragraphs:
        for r in p_.runs:
            if r.font.color is not None and r.font.color.type is not None and str(r.font.color.rgb) == "1F4E79" \
                    and not r.text.startswith("["):
                r.font.color.rgb = None
                r.italic = None

    doc.save(out_path)
    return out_path, on_aws


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.path.join(ROOT, "results"))
    ap.add_argument("--out", default=os.path.join(ROOT, "report", "CS489_Phase2_Report.docx"))
    a = ap.parse_args()
    path, on_aws = build(a.results, a.out)
    print("wrote", path, "(AWS results)" if on_aws else "(LOCAL DRY-RUN results - rebuild after the EC2 run)")


if __name__ == "__main__":
    main()
