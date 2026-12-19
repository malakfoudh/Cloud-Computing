"""Fill the CS489 Phase 2 template with the project content and the measured results.

Every number is read from results/ (generated data, live API, Auto Scaling) and
results/real_data/ (public RBA dataset), so running the jobs on AWS and then this
script gives a report that matches the cloud runs.

Usage: python report/build_report.py [--results results] [--out report/CS489_Phase2_Report.docx]

For testing, point it at another results folder with --results or the RBA_RESULTS environment variable. Files that
are missing there (live-service tests, public-data results, some figures) are taken from the repository's results/;
the check that the results come from AWS is then skipped. The default is the repository's results/.
"""
import argparse
import datetime
import json
import math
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
    return "n/a" if x is None else f"{100 * x:.{d}f}"


def num(x, spec=".3f"):
    return "n/a" if x is None else format(x, spec)


def cnt(x):
    return "n/a" if x is None else f"{x:,}"


def pval(p):
    """McNemar p-value as text."""
    if p is None:
        return "n/a"
    return "< 0.001" if p < 0.001 else f"= {p:.3f}" if p < 0.01 else f"= {p:.2f}"


def roman(n):
    out = ""
    for v, r in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + r, n - v
    return out


def plural(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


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
BASE, STRICT = "Baseline (static rules)", "Baseline, strict device rule"
PROP, LOW = "Proposed (model + rules)", "Proposed, low-friction (model + rules)"
MO, MOLF, RO = "Proposed model only (no rules)", "Proposed model only, low-friction (no rules)", "Rules only"
OLD_PROP, OLD_LOW = "Proposed (learned risk model)", "Proposed, low-friction (max-F1)"  # still keys of `ablation`
MODEL = OLD_PROP  # key of the learned model alone in `ablation`, `roc` and `thresholds`
UNC = "Learned model, unconstrained"
ALT_RESULTS = os.path.join(ROOT, "results")  # fallback for files missing from a test results folder
WARNINGS = []
# The live-service tests (api_latency.json, autoscaling.json) were run before the hard rules and the demo site existed.
# Set to False after re-running infra/scale_test.py and deploy/load_test.py against the new deployment.
LOAD_TEST_BEFORE_RULES = False
# The rule-choice numbers (new IP vs new ASN vs new device) come from results/rule_candidates.json,
# written by: python -m rba.rule_candidates --processed s3://BUCKET/processed/events.csv.gz --results results/


def warn(msg):
    WARNINGS.append(msg)
    print("WARNING:", msg)


def resolve(results, name):
    """Path of a results file: the chosen folder first, then the repository's results/."""
    for base in (results, ALT_RESULTS):
        path = os.path.join(base, name)
        if os.path.exists(path):
            return path
    return os.path.join(results, name)


def empty_metrics():
    keys = ("TP", "FP", "FN", "TN", "detection_rate", "false_challenge_rate", "precision", "f1", "challenge_rate", "auc",
            "block_rate_ato", "block_rate_legit")
    return {k: None for k in keys}


def adapt(m, name):
    """Results written before the hard rules existed use the old keys: map them (loudly) so the build does not fail."""
    main = m["main"]
    if PROP in main:
        return m
    warn(f"{name} has the pre-rules keys; the proposed rows show the model WITHOUT rules and the rules-only row is empty")
    for key, old in ((PROP, OLD_PROP), (LOW, OLD_LOW)):
        main[key] = dict(main[old], **{k: m["ablation"][OLD_PROP].get(k) for k in ("block_rate_ato", "block_rate_legit")})
    main[MO], main[MOLF] = main[PROP], main[LOW]
    main[RO] = empty_metrics()
    m.setdefault("uncertainty_model_only", m["uncertainty"])
    for k in ("rules_ablation", "rule_stats", "lockout", "rules_validation"):
        m.setdefault(k, {})
    m["false_challenge_causes"].setdefault("proposed", {})
    m.setdefault("pre_rules", True)
    for row in m["by_attack"].values():
        row.setdefault("proposed_model_only", row["proposed"])
        row.setdefault("rules_only", None)
    return m


def load(results):
    def j(name):
        with open(resolve(results, name)) as f:
            return json.load(f)
    out = {"gen": adapt(j("metrics.json"), "metrics.json"), "gen_ds": j("dataset_summary.json"), "gen_log": j("pipeline_log.json"),
           "seeds": j("seed_summary.json"), "api": j("api_latency.json"), "scale": j("autoscaling.json"), "sig": j("significance.json"),
           "pub": adapt(j("real_data/metrics.json"), "real_data/metrics.json"), "pub_ds": j("real_data/dataset_summary.json"),
           "pub_log": j("real_data/pipeline_log.json"), "file": j("real_data/real_data_summary.json"),
           "cand": j("rule_candidates.json")}
    return out


def blocked(m, key=PROP):
    """(takeovers blocked, legitimate logins blocked) from the block rates of a main-table row."""
    row, n = m["main"][key], m["test_counts"]
    if row.get("block_rate_ato") is None:
        return None, None
    return round(row["block_rate_ato"] * n["ato"]), round(row["block_rate_legit"] * n["legit"])


def build(results, out_path):
    R = load(results)
    G, GD, V, VD, F, seeds = R["gen"], R["gen_ds"], R["pub"], R["pub_ds"], R["file"], R["seeds"]
    C = R["cand"]; CC = C["candidates"]
    QUICK = {"missed": C["missed_by_first_rule_set"], "targeted": C["missed_targeted"],
             "dev_gain": CC["new_device"]["extra_caught"], "dev_cost": CC["new_device"]["extra_legit_challenged"],
             "dev_fcr": round(100 * CC["new_device"]["fcr"], 2), "asn_gain": CC["new_asn"]["extra_caught"],
             "asn_cost": CC["new_asn"]["extra_legit_challenged"], "ip_fcr": round(100 * CC["new_ip"]["fcr"])}
    cloud, env = V["environment"]["cloud"], V["environment"]
    if os.path.abspath(results) == os.path.abspath(ALT_RESULTS):
        assert all(m["environment"]["cloud"].get("platform") == "AWS EC2" for m in (G, V)), "results are not from AWS"
    else:
        warn(f"results taken from {results}: the 'AWS EC2' check is skipped and missing files come from results/")
    region, itype = cloud["region"], cloud["instance_type"]
    account = json.load(open(os.path.join(ROOT, "deploy", "outputs.json")))
    bucket = account["bucket"]
    gb, gst, gp, gl, gm, gr = (G["main"][k] for k in (BASE, STRICT, PROP, LOW, MO, RO))
    vb, vst, vp, vl, vm, vr = (V["main"][k] for k in (BASE, STRICT, PROP, LOW, MO, RO))
    U, Um = V["uncertainty"], V["uncertainty_model_only"]
    gA, vA = G["ablation"], V["ablation"]
    gw, vw, guw = (dict(zip(x["inputs"], x["weights"])) for x in (G["model"], V["model"], G["model_unconstrained"]))
    agg, lib = seeds["aggregate"], env["libs"]
    n_g, n_v = G["test_counts"], V["test_counts"]
    hour = PRICE[itype]
    lv = R["api"]["levels"]
    sc = R["scale"]
    s42, s5 = R["sig"]["runs"]["seed-42"], R["sig"]["all_seeds"]
    up = next(r["second"] for r in sc["timeline"] if r["in_service"] == 4)
    ci = lambda who, u=U: "{:.0f}–{:.0f}%".format(*[100 * x for x in u["all"][who]["detection_ci95"]])  # noqa: E731
    roc = V["roc"][MODEL]  # model score alone: the sentence is about moving its working point
    near_fpr = 0.0612
    near = max((t for f, t in zip(roc["fpr"], roc["tpr"]) if f <= near_fpr))
    cfg = G["config"]
    sc_cfg, ctx_cfg = cfg["scoring"], cfg["scoring"]["context"]
    vrs = V.get("rule_stats") or {k: {"takeovers": 0, "legit": 0} for k in ("rule_new_user", "locked")}
    lock = G["lockout"]["constants"] if G.get("lockout") else {"failures": 5, "window_s": 3600, "lock_s": 300}
    th = G["thresholds"]["deployed"]
    gc = G["false_challenge_causes"]["proposed"]
    gcb = G["false_challenge_causes"]["baseline"]
    rs, ra = G["rule_stats"], G["rules_ablation"]
    gbl_p, gbl_m, vbl_p = blocked(G), blocked(G, MO), blocked(V)
    n_seeds = len(seeds["seeds"])
    seed_runs = seeds["runs"]
    base_better = sum(1 for r in seed_runs if r["baseline_detection"] > r["proposed_detection"])
    first_pct = 100 * U["first_login"]["baseline"]["legit"] / n_v["legit"]
    # returning users (history > 0) are where a detector can be judged; first logins are challenged by policy
    for name_, m_ in (("metrics.json", G), ("real_data/metrics.json", V)):
        assert "by_history" in m_, f"{name_} has no by_history: run python -m rba.add_by_history"
    keys6 = (BASE, STRICT, PROP, LOW, MO, RO)
    vk = {k: V["by_history"][k]["known_user"] for k in keys6}
    vf = {k: V["by_history"][k]["first_login"] for k in keys6}
    gf = {k: G["by_history"][k]["first_login"] for k in keys6}
    vkb, vkst, vkp, vkl, vkm, vkr = (vk[k] for k in keys6)
    k_ato = vkb["TP"] + vkb["FN"]                          # takeovers on returning users (public)
    f_legit, f_ato = vf[BASE]["TN"] + vf[BASE]["FP"], vf[BASE]["TP"] + vf[BASE]["FN"]  # first logins (public)
    p_known = vkp["mcnemar_exact_p_vs_baseline"]
    Uk = U["known_user"]
    ci_k = lambda who, u=Uk: "{:.0f}–{:.0f}%".format(*[100 * x for x in u[who]["detection_ci95"]])  # noqa: E731
    ci_km = lambda: "{:.0f}–{:.0f}%".format(*[100 * x for x in Um["known_user"]["proposed"]["detection_ci95"]])  # noqa: E731
    gen_has_first = any(v["TP"] + v["FN"] + v["FP"] + v["TN"] for v in gf.values())
    if gen_has_first:
        warn("the generated test split has first logins: the text says it has none and Table III uses all its logins")
    ratio = gp["FP"] / gb["FP"]  # from the counts (946/322 = 2.9), as on the slides; rounded rates would give 3.0
    # ---- the statements the interpretation relies on: warn if the numbers stop supporting them ----
    claims = {
        "model+rules catches more takeovers than the baseline (generated)": gp["TP"] > gb["TP"],
        "model+rules challenges more legitimate logins than the baseline (generated)": gp["FP"] > gb["FP"],
        "impossible travel is the largest cause of false challenges (generated)":
            gc["impossible_travel"] > gc["new_country"] and gc["impossible_travel"] > gc["model_only"],
        "new_country is more efficient than impossible_travel (generated)":
            ra["new_country"]["precision"] > ra["impossible_travel"]["precision"],
        "new_user and lockout never fire (generated test period)":
            rs["rule_new_user"] == {"takeovers": 0, "legit": 0} and rs["locked"] == {"takeovers": 0, "legit": 0},
    }
    claims["every policy challenges every first login (public)"] = all(
        v["TP"] == f_ato and v["FP"] == f_legit for v in vf.values())
    claims["model only is within 5 points of the baseline in false challenges on returning users (public)"] = \
        abs(vkm["false_challenge_rate"] - vkb["false_challenge_rate"]) <= 0.05
    claims["deployed policy challenges more returning users than model only (public)"] = \
        vkp["false_challenge_rate"] > vkm["false_challenge_rate"]
    claims["the rules add more false challenges than the model's gap to the baseline (public, returning users)"] = \
        vkp["false_challenge_rate"] - vkm["false_challenge_rate"] > abs(vkm["false_challenge_rate"] - vkb["false_challenge_rate"])
    if s42["mcnemar_exact_p"] < 0.05:
        gain_txt = f"the gain in detection is significant in the main run (McNemar p {pval(s42['mcnemar_exact_p'])})"
    elif s5["mcnemar_exact_p"] < 0.05:
        gain_txt = f"the gain in detection is significant only when pooled over {n_seeds} seeds (McNemar p {pval(s5['mcnemar_exact_p'])})"
    else:
        gain_txt = "the gain in detection is not significant"
    CLAIMS = {"travel_main_cause": claims["impossible travel is the largest cause of false challenges (generated)"]}
    if V.get("rule_stats"):
        claims["impossible travel never fires on the public data (no coordinates)"] = \
            V["rule_stats"]["rule_impossible_travel"] == {"takeovers": 0, "legit": 0}
    claims["seed-42 row of seed_summary equals the main run"] = abs(seed_runs[0]["proposed_detection"] - gp["detection_rate"]) < 1e-4 \
        and abs(seed_runs[0]["proposed_fcr"] - gp["false_challenge_rate"]) < 1e-4 and seed_runs[0]["seed"] == cfg["seed"]
    # ---- why real returning users were challenged (behaviour changed or not) ----
    for name_, m_ in (("metrics.json", G), ("real_data/metrics.json", V)):
        assert "false_challenge_breakdown" in m_, f"{name_} has no false_challenge_breakdown: run python -m rba.add_fc_breakdown"
    gfb, vfb = G["false_challenge_breakdown"], V["false_challenge_breakdown"]
    UNCH = ["new_network", "new_ip", "new_city", "unusual_hour", "shared_or_failed", "nothing_new"]
    UNCH_TXT = {"new_network": "a new network", "new_ip": "a new IP address on a known network", "new_city": "a new city",
                "unusual_hour": "an unusual hour", "shared_or_failed": "an IP shared with other accounts or recent failed passwords",
                "nothing_new": "nothing new"}
    fbp = lambda fb, k: fb["policies"][k]  # noqa: E731
    dom = {(n_, k): max(UNCH, key=lambda c: fbp(fb, k)["unchanged_categories"][c] or 0)
           for n_, fb in (("pub", vfb), ("gen", gfb)) for k in (MO, PROP)}
    claims["the baseline flags only logins with changed behaviour, by construction (both datasets)"] = all(
        fbp(fb, BASE)["unchanged"] == 0 for fb in (vfb, gfb))
    claims["a new network or a new IP address is the largest unchanged cause (both datasets, model only and deployed)"] = all(
        d in ("new_network", "new_ip") for d in dom.values())
    claims["the new-city row is empty: a new city always comes with a new IP or network (both datasets)"] = all(
        (fbp(fb, k)["unchanged_categories"]["new_city"] or 0) == 0 for fb in (vfb, gfb) for k in (MO, PROP))
    claims["the rules add (almost) no unchanged logins to the model's (at most 10 on each dataset)"] = all(
        0 <= fbp(fb, PROP)["unchanged"] - fbp(fb, MO)["unchanged"] <= 10 for fb in (vfb, gfb))
    claims["the rules add only lockout logins to the model's unchanged ones (both datasets)"] = \
        fbp(vfb, PROP)["unchanged"] - fbp(vfb, MO)["unchanged"] <= V["rule_stats"]["locked"]["legit"] and \
        fbp(gfb, PROP)["unchanged"] - fbp(gfb, MO)["unchanged"] <= G["rule_stats"]["locked"]["legit"]
    claims["the false challenges in the breakdown equal those of Table III's returning users (public)"] = all(
        fbp(vfb, k)["flagged"] == vk[k]["FP"] for k in (BASE, MO, PROP))
    claims["generated model-alone count in the old cause list equals the unchanged count of the breakdown"] = \
        gc["model_only"] == fbp(gfb, PROP)["unchanged"]
    # ---- a tested change we did not adopt (results/experiments/ip_known_asn.json, from rba.summarize_ip_experiment) ----
    IPX = None
    try:
        with open(resolve(results, os.path.join("experiments", "ip_known_asn.json"))) as f_:
            IPX = json.load(f_)
    except FileNotFoundError:
        warn("results/experiments/ip_known_asn.json is missing: the paragraph 'A tested change that we did not adopt' is skipped "
             "(run python -m rba.summarize_ip_experiment)")
    if IPX:
        xg, xp = IPX["datasets"]["generated"], IPX["datasets"]["public"]
        xgv, xpv = xg["validation"], xp["validation"]
        xpt, xgt = xp["test"], xg["test"]
        xfb = xpt["false_challenge_breakdown"]
        xp_b, xp_v = xpt["base"]["deployed"]["returning_users"], xpt["variant"]["deployed"]["returning_users"]
        xg_b, xg_v = xgt["base"]["deployed"]["all_logins"], xgt["variant"]["deployed"]["all_logins"]
        xp_p = xpt["mcnemar_variant_vs_base_deployed"]["returning_takeovers"]["exact_p"]
        claims["the tested IP change was not adopted (decision is REJECT)"] = IPX["decision"] == "REJECT"
        claims["the IP change passed the rule on the public data: validation AUC up and fewer false challenges"] = \
            xpv["pass"] and xpv["auc_change"] > 0 and xpv["fcr_change"] < 0
        claims["the IP change failed the rule on the generated data only through more false challenges (AUC drop within 0.005)"] = \
            (not xgv["pass"]) and xgv["auc_ok"] and xgv["fcr_change"] > 0
        claims["the IP change helped on the public test: more takeovers caught, fewer false challenges, higher AUC (returning users)"] = \
            xp_v["TP"] > xp_b["TP"] and xp_v["FP"] < xp_b["FP"] and xpt["variant"]["auc_learned"] > xpt["base"]["auc_learned"]
        claims["the IP change left the generated test nearly unchanged (same catches, at most 10 more false challenges)"] = \
            xg_v["TP"] == xg_b["TP"] and abs(xg_v["FP"] - xg_b["FP"]) <= 10
        claims["the IP change is not significant on the public test (McNemar p >= 0.05)"] = xp_p >= 0.05
        claims["the saved public results equal the base run of the experiment (new IP, new network, all false challenges, catches)"] = \
            xfb["base"]["new_ip"] == fbp(vfb, PROP)["unchanged_categories"]["new_ip"] and \
            xfb["base"]["new_network"] == fbp(vfb, PROP)["unchanged_categories"]["new_network"] and \
            xfb["base"]["flagged"] == fbp(vfb, PROP)["flagged"] and xp_b["TP"] == vkp["TP"] and xp_b["FP"] == vkp["FP"]
        claims["the IP change turned new-IP false challenges into fewer, and new-network ones into more (public test)"] = \
            xfb["variant"]["new_ip"] < xfb["base"]["new_ip"] and xfb["variant"]["new_network"] > xfb["base"]["new_network"]
    for text, ok in claims.items():
        if not ok:
            warn("interpretation no longer matches the numbers: " + text)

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
        "every login annoys users. This paper presents a cloud prototype that scores each login from its time, device, "
        "network and the user's past behaviour, adds hard rules (new user, new country, new device, impossible travel, account lockout) "
        "and asks for MFA only when the risk is high. It runs on Amazon Web Services in our own virtual network: a batch "
        "server prepares data, trains and tests; an automatically scaled group of servers behind a load balancer answers "
        "logins in real time; and a demo site behind CloudFront lets people sign up and log in over HTTPS. A static rule "
        "baseline is compared with the deployed policy (model plus rules) and with each part alone on two datasets: a sample of a "
        f"public dataset ({VD['rows']:,} logins) and our generated data ({GD['rows']:,} logins). On the generated data the "
        f"deployed policy caught {pct(gp['detection_rate'])}% of takeovers against {pct(gb['detection_rate'])}% for the baseline, "
        f"but challenged {pct(gp['false_challenge_rate'], 2)}% of legitimate logins against {pct(gb['false_challenge_rate'], 2)}%"
        f"{', most of all because of the impossible-travel rule' if CLAIMS['travel_main_cause'] else ''}. {gain_txt[0].upper() + gain_txt[1:]}. On the public data, for returning users, it caught {vkp['TP']} "
        f"against {vkb['TP']} of {k_ato} takeovers with {pct(vkp['false_challenge_rate'])}% against {pct(vkb['false_challenge_rate'])}% false challenges; "
        "the first login of an account is always challenged. "
        f"Under load the service grew from two to four servers and answered {sc['total']['ok']:,} logins with {sc['total']['errors'] or 'no'} errors."), keep=2)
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
                    "CloudFormation template (VPC, EC2, load balancer, Auto Scaling, CloudFront, S3, DynamoDB, Lambda, Cognito, IAM, CloudWatch; sign-in codes are sent with Amazon SES), "
                    "with a sign-up and login demo site.")
    set_text(bl[1], f"Two datasets stored in Amazon S3 and processed on EC2: a sample of the public RBA dataset [7] "
                    f"({VD['rows']:,} logins) and generated data ({GD['rows']:,} logins).")
    set_text(bl[2], "A static-rule baseline and a proposed policy made of a monotone risk model and hard rules, with "
                    "ablations of each part, all settings chosen before the test period.")
    set_text(bl[3], "An honest evaluation with confidence intervals and significance tests: the deployed policy catches more takeovers "
                    "than simple rules on generated data, at the price of more false challenges; on public data (returning users) the difference is "
                    + ("not " if p_known >= 0.05 else "") + "significant.")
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
        "98.7% F1 on the same public dataset [7]. Their metrics are averaged over both classes (macro), the split is random rather than by date, "
        "and the number of takeovers in the test set is not given, so their figures cannot be compared directly with ours, which are for the "
        "takeover class alone on a split by date. Ombiro [11], a preprint, uses a 1.1% sample of the same public dataset and shows that no scorer is "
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
        "country, and targeted attacks from the victim's own country, on a residential or mobile network, at the victim's usual hours, often with a common device. Table I summarises both sets."))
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
        "Fig. 1 shows what is deployed. *Real-time path:* (1) a user opens the demo site over HTTPS, which Amazon CloudFront "
        "terminates; (2) CloudFront forwards the request over HTTP to the Application Load Balancer and adds the viewer's IP "
        "address, network (ASN), country, city and position as headers, plus a secret header X-Origin-Verify; (3) the internet "
        "gateway passes it to the load balancer in the two public subnets; (4) the load balancer picks a healthy web server in one "
        "of two private subnets; (5) the server reads and writes the user's profile in DynamoDB (through the gateway endpoint), "
        "applies the model and the hard rules, answers ALLOW, STEP_UP or BLOCK with the reasons, and stores the decision; on the login site the server also (6) checks the password in Amazon Cognito and (7) sends the step-up code by e-mail with Amazon SES. A login "
        "service of another company can still call POST /login-risk on the load balancer directly. Fig. 2 follows one login through these steps, "
        "showing which AWS service runs each step and which table it reads or writes."))
    p = para_after(p, (
        "*Batch path:* (A) the EC2 worker downloads the public dataset from Zenodo through the NAT gateway; (B) it reads "
        "code and data from S3 and writes processed data, results and, for the generated data, the live model back; (C) a new profiles file in S3 starts a "
        "Lambda function, which (D) copies the profiles into DynamoDB; (E) web servers load the model from S3 when "
        "they start. One CloudFormation template "
        "(infra/template.yaml) creates everything except the batch worker and the cost alert, which our scripts create; the sender e-mail address in SES is also verified outside CloudFormation (stack.py ses-verify)."))
    para_after(p, (
        "*Login demo site.* The page /site (demo/site.html) lets a person sign up (user name, e-mail address, password) and log in. Accounts and passwords live in an "
        "Amazon Cognito user pool (rba-users); only our web servers talk to Cognito, with the admin sign-in call and no client secret, and the browser never does. "
        "Cognito's own MFA is off, because our risk engine decides. A password needs at least 8 characters, of any kind (Cognito policy and server check). The DynamoDB table rba-accounts keeps only the pending step-up code. The browser sends its own "
        "latitude and longitude (only if the user allows it; otherwise the approximate position of the network from CloudFront is "
        "used), browser, operating system and device type. Everything else is taken on the server: the time comes from the server clock "
        "(a time sent by the client is ignored), and IP address, network, country and city come from the CloudFront headers. "
        "When the decision is STEP_UP, the server generates a 6-digit code and sends it by e-mail with Amazon SES (single use, 5 tries, valid 5 minutes, stored only as a hash); "
        "the code is never shown on the page or returned in an answer. If the e-mail cannot be sent, the page says why: no sender is set up, the address is not verified in the SES sandbox, or a temporary failure (HTTP 503). A login runs in this order: the lockout check, the password check in Cognito, then the risk engine. After "
        f"{lock['failures']} wrong passwords within {lock['window_s'] // 3600} hour the account is locked for {lock['lock_s'] // 60} minutes and the page shows "
        "a countdown."))
    picture_in_cell(T[2].rows[0].cells[0], os.path.join(ROOT, "docs", "architecture.png"), 6.3)
    set_table_width(T[2], 7.0)
    fig1 = P_("Fig. 1.")
    fig2_tpl = P_("Fig. 2.")  # template caption reused below for the two-datasets chart (found before the DFD caption exists)
    set_text(fig1, "Deployed AWS architecture with Region, Availability Zones, subnets and services. Orange numbers: real-time "
                   "login path. Blue letters: batch path.", keep=1)
    before = Paragraph(T[2]._tbl.getprevious(), fig1._parent)  # Fig. 1 spans both columns
    section_break_after(before, 2)
    dfd_pic = picture_par(fig1, os.path.join(ROOT, "docs", "diagrams", "login_scoring_dfd.png"), 7.0)
    dfd_cap = caption_after(dfd_pic, fig1, "Fig. 2.",
                            "Data flow of one login on the login site, from the browser to the decision (Gane–Sarson notation). "
                            "Numbered boxes are processes, with the AWS service that runs them in italics; D1–D7 are data stores; "
                            "arrows carry the labelled data. Drawn in draw.io: docs/diagrams/login_scoring_dfd.drawio.")
    section_break_after(dfd_cap, 1)
    fill_table(T[3], [
        ["Amazon CloudFront", "HTTPS for the demo site; viewer location headers", "1 distribution, default certificate, caching off, secret origin header"],
        ["Amazon VPC", "Private network", "10.20.0.0/16, 2 public + 2 private subnets in 2 zones, internet gateway, 1 NAT, S3 and DynamoDB endpoints"],
        ["Amazon EC2 (batch)", "Preprocessing, training, tests", f"{itype}, 2 vCPU, 8 GiB, 16 GB gp3, key pair rba-key"],
        ["Amazon EC2 (web)", "Demo page, login site and risk engine", "t3.micro, 2 vCPU, 1 GiB, 8 GB gp3, launch template rba-web"],
        ["Load balancer, Auto Scaling", "Spread and scale traffic", f"Application LB; 2 to 4 servers, target 300 requests/min per server"],
        ["Amazon S3", "Data, results, model, code", "Versioning, encryption, public access blocked"],
        ["Amazon DynamoDB", "Profiles, step-up codes, IP activity, decisions", "4 tables, on-demand, encrypted"],
        ["Amazon Cognito", "Accounts and passwords of the login site", "1 user pool (rba-users), 1 app client without secret, password of 8 characters or more, own MFA off"],
        ["Amazon SES", "E-mails the step-up code", "Sandbox: one verified sender, verified recipients only"],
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
        "needs: the batch role can read the code and can read and write only the project's data folders; the web role can read code/ and model/, "
        "use the profile, IP and decision tables with only the actions it needs, and call only GetItem, PutItem and UpdateItem on the "
        "step-up table (no scan, no delete), sign in and sign up users in the one Cognito user pool, and send e-mail with SES only from the configured sender address; the Lambda role can read one file and write one table. The "
        "two EC2 roles also allow Session Manager, so no SSH is needed. Each "
        "member has an IAM user with read-only rights. Our type of account (an AWS project on the Free plan) does not allow "
        "IAM groups or console passwords, so policies are attached to the users directly and these users cannot sign in to the console."))
    net = para_after(sec, (
        "*Network.* Only the load balancer accepts traffic from the internet, on port 80. Web servers accept "
        "port 8080 from the load balancer only, and nobody can connect to the batch worker. No security group opens SSH. "
        "Public subnets route to the internet gateway. Private subnets have no public addresses and reach the internet only outwards "
        "through the NAT gateway; S3 and DynamoDB traffic uses gateway endpoints instead. We use one NAT gateway to save cost; "
        "production should use one per zone. Disks, bucket and tables are encrypted, and servers require IMDSv2."))
    para_after(net, (
        "*HTTPS and the origin secret.* Browsers give a page the user's position only if the page is served over HTTPS, and a "
        "certificate for the load balancer needs a domain name we do not own. We therefore put Amazon CloudFront in front of the load "
        "balancer: visitors use HTTPS with the default *.cloudfront.net certificate, and CloudFront adds the viewer's country, city, "
        "network and position as headers. The load balancer itself still listens on port 80 because the original POST /login-risk "
        "API stays reachable for a login server. To stop anybody from forging the location headers, CloudFront adds a secret header "
        "X-Origin-Verify, and the web servers refuse every /site/ API call without it (HTTP 403, constant-time comparison). The "
        "secret is generated by our stack script, is never printed or stored in the repository, and reaches the servers as a "
        "stack parameter. Passwords are kept by Cognito, never by our code, and one-time codes are stored only as salted hashes. The public decision API refuses accounts of the login site (HTTP 403), so nobody can lock them, pass their second factor or skip the e-mailed code through it. The demo is still not for real passwords."), like=sec)

    secs = R["gen_log"]["total_seconds"] + F["seconds"] + R["pub_log"]["total_seconds"]
    fixed = PRICE["alb_hour"] + PRICE["nat_hour"] + 3 * PRICE["ipv4_hour"]
    day = 24 * (fixed + 2 * PRICE["t3.micro"])
    set_text(P_("[Report the cloud resources consumed"), (
        f"The three EC2 jobs (generated data, dataset download, public data) computed for {secs / 60:.0f} minutes in total on {itype} at "
        f"${hour:.5f} per hour, about ${hour * secs / 3600:.2f}. The always-on parts cost more: load balancer "
        f"${PRICE['alb_hour']:.3f}, NAT gateway ${PRICE['nat_hour']:.3f}, three public addresses ${3 * PRICE['ipv4_hour']:.3f} and two t3.micro "
        f"servers ${2 * PRICE['t3.micro']:.3f} per hour, together about ${fixed + 2 * PRICE['t3.micro']:.2f} per hour or ${day:.2f} per day. Downloading the "
        f"{F['file']['bytes'] / 1e9:.1f} GB dataset through the NAT gateway cost about ${F['file']['bytes'] / 1e9 * PRICE['nat_gb']:.2f}. CloudFront "
        f"is billed per request and per GB, which is negligible for the demo traffic, so it is not in these totals. These are estimates from measured use and {region} list prices, "
        "before small charges for storage, requests and logs; they are not billed amounts. The account has $180 of AWS credit, a budget alert "
        "at $2.50 and $5, and the stack is deleted after grading with one command."))

    # ---- V. Methodology ----
    set_text(P_("[Describe the baseline solution"), (
        "The baseline is a common static policy: ask for MFA if the login comes from a country, or a device "
        "(browser family plus operating system), never seen for the account. The first login of an account is "
        "always challenged. It needs no training and is easy to explain, so it is a fair reference. We also report a stricter "
        "variant that treats every new browser version as a new device."))
    p = set_text(P_("[Describe your proposed improvement"), (
        "The proposed policy has two layers: a learned risk model that gives each login a graded score, and a few hard rules and "
        "an account lockout on top that can only raise the decision. The model comes first. For each feature k "
        "in {IP, ASN, country, browser, OS, device type, hour bin}, a behaviour term compares how common the value v "
        f"is in the whole population with how common it is for user u, following [1], with smoothing for unseen values (α = {sc_cfg['alpha']:g}):"))
    eq = P_("[Equation, e.g.")
    set_text(eq, "r_k = log[ p̂(v) / p̂(v | u) ],  p̂(v | u) = (c_u(v) + α·p̂(v)) / (n_u + α)\t(1)")
    e2 = para_after(eq, "", like=eq)
    e2.add_run("speed = d_haversine(ℓ_last, ℓ) / Δt,   fan-out = |accounts(IP, 1 h)|\t(2)")
    para_after(eq, (
        "where c_u(v) is how often user u used value v, n_u is the number of the user's verified logins and α is the smoothing strength. "
        "Positive r_k means unusual for this user, negative means usual. Second, context signals are computed for "
        "every request: travel speed since the last allowed login, number of accounts tried from the same IP in the last hour, "
        "recent failed passwords, and time since the last login:"), like=p)
    t2 = para_after(e2, (
        f"Third, a logistic regression combines the {len(G['model']['inputs'])} standardised inputs f_j into one score. All weights must be "
        "zero or positive (a monotone model), so a more unusual signal can never lower the risk:"), like=p)
    e3 = para_after(t2, "", like=eq)
    e3.add_run("z = b + Σ_j β_j (f_j − μ_j) / σ_j,  β_j ≥ 0\t(3)")
    t3 = para_after(e3, (
        "The model is fitted on the training period only, with class weights and L2 regularisation. Two "
        "thresholds, τ_s and τ_b, are chosen on the validation period:"), like=p)
    e4 = para_after(t3, "", like=eq)
    e4.add_run("ALLOW if z < τ_s;  STEP_UP (MFA) if τ_s ≤ z < τ_b;  BLOCK if z ≥ τ_b\t(4)")
    bf = cfg["block_fcr"]
    block_rule = ("blocks no legitimate validation login at all" if bf == 0 else
                  f"blocks at most {pct(bf, 2)}% of the legitimate validation logins")
    h = para_after(e4, (
        "τ_s is set to the baseline's challenge rate on validation, so the model gets the same budget of challenges as the baseline "
        f"(this is the \"iso-cost\" point, τ_s = {th['step_up']:.2f}). τ_b is the lowest score that {block_rule} "
        f"(τ_b = {th['block']:.2f}). We lowered the block budget on purpose: a hard block cannot be undone by MFA, so we want no honest "
        "user to meet it, and a takeover that scores below τ_b still gets an MFA request, so detection does not change "
        "when τ_b rises; only fewer takeovers are blocked outright. A second, low-friction τ_s that maximises validation F1 "
        f"({G['thresholds']['deployed_low_friction']['step_up']:.2f}) is also reported. Profiles learn only from allowed or MFA-verified logins, so a "
        "challenged attacker cannot train the victim's profile."), like=p)
    h = para_after(h, (
        "*Hard rules.* On top of the model decision, four rules can only raise it, never lower it: (1) a new user, whose profile has no "
        "history, gets at least STEP_UP; (2) a login from a country never seen for the user gets at least STEP_UP; (3) a login from a browser "
        "family or operating system never used on the account (a new device) gets at least STEP_UP, with the same device definition as the "
        "baseline, so a new version of a known browser such as Chrome 127 to Chrome 131 does not count; (4) an impossible "
        f"journey, where the speed since the last allowed login is above {ctx_cfg['impossible_travel_kmh']:.0f} km/h, gets at least STEP_UP. "
        "The same function (apply_rules in rba/scoring.py) is used in the experiments and on the web servers. Every response lists the rules "
        "that fired (reasons), so a decision can be explained."), like=p)
    h = para_after(h, (
        f"*Why a new device and not a new IP address.* After a first version of the rules, {QUICK['missed']} takeovers were still missed, {QUICK['targeted']} of them targeted attacks: a "
        "local attacker in the victim's country, on a similar network and at the victim's usual hours, so only the device differs. "
        f"In a design check on the generated test split (rba/rule_candidates.py, results/rule_candidates.json; 'seen before' replayed from the owner's logins), a rule \"new IP address → MFA\" would have caught all "
        f"{QUICK['missed']} but would have challenged about {QUICK['ip_fcr']}% of legitimate logins, because home and mobile addresses change all the time; \"new network (ASN)\" caught "
        f"{QUICK['asn_gain']} more for {QUICK['asn_cost']} extra prompts; \"new device\" caught {QUICK['dev_gain']} more for {QUICK['dev_cost']} extra prompts "
        f"(about {QUICK['dev_fcr']}% false challenges in total); the exact effect of the deployed rule is in Table V. We chose the new-device rule as the best trade. The baseline already used the same device signal."), like=p)
    h = para_after(h, (
        f"*Lockout and server time.* {lock['failures']} failed passwords within {lock['window_s'] // 3600} hour lock the account for {lock['lock_s'] // 60} minutes; "
        "logins are blocked while it is locked, and the failure counter starts again afterwards. During the lock even the correct password is "
        "refused, so the lockout protects the account but also lets an attacker lock a victim out on purpose (see Section VIII). The time of every decision comes from the server clock, "
        "never from the caller, so a client cannot hide impossible travel or the failure window by sending a different time."), like=p)
    h = para_after(h, (
        "*Ablation design.* To see what each part adds, the experiment reports the deployed policy (model plus rules), the model alone "
        "with the same τ_s and τ_b (no rules), the rules and the lockout alone (no model), and each rule on its own. The thresholds of the model "
        "are never re-tuned for the combination: the rules are added on top of the model that was validated alone, exactly as in the live service."), like=p)
    set_text(P_("[Programming language, libraries"), (
        f"The prototype uses Python {env['python']}, NumPy {lib['numpy']}, pandas {lib['pandas']}, scikit-learn "
        f"{lib['scikit-learn']}, SciPy, Matplotlib and boto3. The scoring file (rba/scoring.py) is plain Python and is the same file in "
        "the experiments and on the web servers, so offline and live scores match. Main modules: fetch_real, "
        "generate_data, preprocess, engine (replays logins in time order: score first, learn after), experiments, plots "
        "and pipeline; webapp/server.py is the live service and webapp/accounts.py the accounts (Cognito) and e-mailed codes (SES) of the demo site; infra/ holds the CloudFormation template, the "
        f"script that creates and deletes the stack, and the scaling test. Code: {REPO_URL}."))

    # ---- VI. Experimental setup ----
    set_text(P_("[Describe the execution environment"), (
        f"All experiments ran on 17 December 2026 on EC2 {itype} instances in {region} (public data: {cloud['instance_id']}; generated "
        f"data: {G['environment']['cloud'].get('instance_id', 'local run')}), reading from and writing to S3. Every login with a correct password is a test case. "
        "The replay applies the model, the hard rules and the lockout in time order, like the live service, using the dataset time as the "
        "server clock. Metrics "
        "are the detection rate (share of takeovers challenged or blocked), the false-challenge rate (share of "
        "legitimate logins challenged, which measures user effort), F1 and the area under the ROC curve (AUC). For the small number of "
        f"public takeovers we add 95% Wilson intervals and an exact McNemar test. Settings: α = {sc_cfg['alpha']:g}, "
        f"terms clipped to [{sc_cfg['term_clip'][0]:g}, {sc_cfg['term_clip'][1]:g}], L2 = {G['model']['l2']:g}, one-hour windows, {ctx_cfg['impossible_travel_kmh']:.0f} km/h travel limit; they were set on the generated data and not "
        f"changed for the public data. The test periods hold {n_v['legit']:,} legitimate logins and {n_v['ato']} takeovers (public) and {n_g['legit']:,} and "
        f"{n_g['ato']} (generated). The seed is {cfg['seed']}; the generated experiment is repeated with {n_seeds} seeds ({', '.join(str(x) for x in seeds['seeds'])}). "
        "The public data has no coordinates, so the impossible-travel rule cannot fire there."))

    # ---- VII. Results ----
    sg = lambda p: "significant" if p < 0.05 else "not significant"  # noqa: E731
    lab_like, cap_like = P_("TABLE III"), P_("Comparison of Baseline")
    body_like = set_text(P_("[Report genuine results"), (
        f"*First logins.* The first login of an account is always challenged, because without history there is nothing to compare it with. In the public test split "
        f"these are {f_legit:,} of {n_v['legit']:,} legitimate logins ({first_pct:.0f}%) and {f_ato} of {n_v['ato']} takeovers, and every policy challenges all of them; "
        f"{'the generated test split has none' if not gen_has_first else 'the generated test split also has some'}. "
        f"We therefore compare the detectors on returning users, the logins of accounts with an earlier login. "
        f"Table III and Fig. 3 compare the policies. *Generated data:* the deployed policy (model plus rules) caught {gp['TP']} of {n_g['ato']} takeovers "
        f"({pct(gp['detection_rate'])}%) against {gb['TP']} for the baseline, but challenged {pct(gp['false_challenge_rate'], 2)}% of legitimate logins against "
        f"{pct(gb['false_challenge_rate'], 2)}%, {ratio:.1f} times as many ({gp['FP']:,} against {gb['FP']:,} logins). In this run the extra catches are "
        f"{sg(s42['mcnemar_exact_p'])} (McNemar p {pval(s42['mcnemar_exact_p'])}); pooled over {n_seeds} seeds the policy alone caught {s5['only_proposed_caught']} takeovers and the "
        f"baseline alone {s5['only_baseline_caught']} (p {pval(s5['mcnemar_exact_p'])}). Several takeovers can hit the same user, so these p-values are optimistic. "
        f"*Public data, returning users:* the deployed policy caught {vkp['TP']} of {k_ato} takeovers (95% interval {ci_k('proposed')}), the baseline {vkb['TP']} ({ci_k('baseline')}) "
        f"and the model alone {vkm['TP']} ({ci_km()}). They challenged {pct(vkp['false_challenge_rate'])}%, {pct(vkb['false_challenge_rate'])}% and {pct(vkm['false_challenge_rate'])}% of "
        f"legitimate logins. The difference in catches between the deployed policy and the baseline is {sg(p_known)} (McNemar p {pval(p_known)}); "
        f"for the model alone against the baseline it is {sg(vkm['mcnemar_exact_p_vs_baseline'])} (p {pval(vkm['mcnemar_exact_p_vs_baseline'])}). "
        f"Over all public logins, first logins included, the deployed policy challenged {pct(vp['false_challenge_rate'])}% and the baseline {pct(vb['false_challenge_rate'])}%, "
        f"because both challenge the same {f_legit:,} first logins. "
        f"The low-friction setting (the τ_s that maximises validation F1) caught {vkl['TP']} of "
        f"{k_ato} public (returning users) and {gl['TP']} of {n_g['ato']} generated takeovers, with {pct(vkl['false_challenge_rate'], 2)}% and {pct(gl['false_challenge_rate'], 2)}% false challenges. "
        "Time is the total scoring time, plus training for the model; cost is that time at the EC2 price."))

    def timing(m):
        return m["engine"]["score_time_s"] + m["timing"]["train_s"]

    def rates(v):
        # from the counts, not the stored 4-decimal rates: 37/43 = 86.05% must print 86.0, not round(0.8605) = 86.1
        if all(v.get(k) is not None for k in ("TP", "FN", "FP", "TN")):
            return v["TP"] / max(v["TP"] + v["FN"], 1), v["FP"] / max(v["FP"] + v["TN"], 1)
        return v["detection_rate"], v["false_challenge_rate"]

    def row(name, m, v, kind):
        t = {"base": m["engine"]["baseline_time_s"], "model": timing(m)}.get(kind)
        tt, cc = ("–", "–") if t is None else (f"{t:.2f}", f"{1e4 * hour * t / 3600:.1f}")
        det, fcr = rates(v)
        return [name, pct(det), pct(fcr, 2), num(v["f1"]), tt, cc]

    def diff(name, b, p):
        (bd, bf), (pd_, pf) = rates(b), rates(p)
        return [name, f"{100 * (pd_ - bd):+.1f}",
                f"{100 * (pf - bf):+.2f}", f"{p['f1'] - b['f1']:+.3f}".replace("-0.000", "0.000").replace("+0.000", "0.000"), "", ""]
    for tr in T[4]._tbl.tr_lst:  # the template table has 5 columns; add a 6th
        if len(tr.tc_lst) < 6:
            tr.append(deepcopy(tr.tc_lst[-1]))
    g = T[4]._tbl.tblGrid
    if len(g.gridCol_lst) < 6:
        g.append(deepcopy(g.gridCol_lst[-1]))

    def block(prefix, m, b, st, p, l, mo, ro):
        return [row(f"{prefix}: baseline", m, b, "base"), row(f"{prefix}: baseline, strict", m, st, "base"),
                row(f"{prefix}: model + rules (deployed)", m, p, "model"), row(f"{prefix}: low-friction", m, l, "model"),
                row(f"{prefix}: model only", m, mo, None), row(f"{prefix}: rules only", m, ro, None),
                diff(f"{prefix}: deployed − baseline (points)", b, p)]
    cap_like.runs[0].text = "Comparison of Baseline and Proposed Approach (Public: Returning Users)"
    fill_table(T[4], block("Public, returning", V, vkb, vkst, vkp, vkl, vkm, vkr) + block("Generated", G, gb, gst, gp, gl, gm, gr),
               header=["Approach", "Detect. (%)", "False ch. (%)", "F1", "Time (s)", "Cost (10⁻⁴ $)"])
    set_table_width(T[4], 3.4, [1.5, 0.85, 0.8, 0.8, 0.7, 0.85])
    for c in (c for row_ in T[4].rows for c in row_.cells):
        for x in c.paragraphs[0].runs:
            x.font.size = Pt(8)

    figs = os.path.join(results, "figures")
    fig_path = lambda name: resolve(results, os.path.join("figures", name))  # noqa: E731
    picture_in_cell(T[5].rows[0].cells[0], fig_path("fig_two_datasets.png"), 3.2)
    fig2 = fig2_tpl
    set_text(fig2, "Share of takeovers caught (with 95% intervals; higher is better) and of legitimate logins challenged (lower is "
                   "better; note the different scales), for the baseline and the deployed policy (model + rules) on both datasets. Public data: all test logins, first logins included.", keep=1)
    assert fig2.runs[0].text.startswith("Fig. 2."), fig2.runs[0].text
    fig2.runs[0].text = fig2.runs[0].text.replace("Fig. 2.", "Fig. 3.", 1)  # Fig. 2 is the login-flow DFD
    pic = picture_par(fig2, resolve(results, os.path.join("real_data", "figures", "fig_roc.png")), 3.1)
    cap = caption_after(pic, fig2, "Fig. 4.", "Public data: detection rate against false-challenge rate (ROC curves). "
                        "Dots mark the baseline and our operating point.")

    tno = [4]  # next table number (Table III is the template's)
    fmt8 = lambda t: [setattr(x.font, "size", Pt(8)) for r_ in t.rows for c in r_.cells for x in c.paragraphs[0].runs]  # noqa: E731

    def numbered_table(after, title, header, rows, widths):
        label = para_after(after, f"TABLE {roman(tno[0])}", like=lab_like)
        tno[0] += 1
        cp = para_after(label, title, like=cap_like)
        t = table_after(cp, T[4], header, rows)
        set_table_width(t, 3.4, widths)
        fmt8(t)
        for x in label.runs + cp.runs:
            x.font.size = Pt(8)
        for x in cp.runs:
            x.font.small_caps = True
        spacer = para_after(cp)
        t._tbl.addnext(spacer._p)
        return spacer, roman(tno[0] - 1)

    # --- counts, intervals, blocks
    def wilson(k, n, z=1.96):
        p_ = k / n
        d = 1 + z * z / n
        c = (p_ + z * z / (2 * n)) / d
        h = z * math.sqrt(p_ * (1 - p_) / n + z * z / (4 * n * n)) / d
        return c - h, c + h

    def nblock(x, n):
        if x is None:
            return "n/a"
        return f"fewer than {math.ceil(5e-5 * n)}" if x == 0 else f"about {x}"

    def counts_row(label, m, key):
        v, n = m["main"][key], m["test_counts"]
        lo, hi = wilson(v["TP"], n["ato"]) if v["TP"] is not None else (None, None)
        ba, bl = blocked(m, key)
        has_block = key not in (BASE, STRICT)
        return [label, f"{cnt(v['TP'])}/{n['ato']} ({pct(lo, 0)}–{pct(hi, 0)}%)", f"{cnt(v['FP'])} ({pct(v['false_challenge_rate'], 2)}%)",
                f"{ba} / {('<' + str(math.ceil(5e-5 * n['legit']))) if bl == 0 else bl}" if has_block and ba is not None else "–"]
    rows_counts = [counts_row(f"{pre}: {nm}", m, key) for pre, m in (("Public", V), ("Generated", G))
                   for nm, key in (("baseline", BASE), ("model + rules", PROP), ("model only", MO), ("rules only", RO))]
    nb = nblock
    txt = para_after(cap, (
        f"Table {roman(tno[0])} gives the counts for all test logins, including first logins, with 95% Wilson intervals, and the number of logins blocked outright. A block is the costliest "
        f"mistake for an honest user, so it is counted on its own. On the generated data the deployed policy blocked {gbl_p[0]} of {n_g['ato']} takeovers "
        f"({pct(gp['block_rate_ato'], 0)}%) and {nb(gbl_p[1], n_g['legit'])} of {n_g['legit']:,} legitimate logins (from the rounded block rate); "
        f"on the public data it blocked {vbl_p[0]} of {n_v['ato']} takeovers and {nb(vbl_p[1], n_v['legit'])} of {n_v['legit']:,} legitimate logins. "
        "Takeovers that score below τ_b are not blocked but still get an MFA request, so the block threshold does not change the detection rate. "
        "The baseline has no block tier."), like=body_like)
    spacer, t_counts = numbered_table(txt, "Counts, Intervals and Blocks (All Test Logins)",
                                      ["Policy", "Takeovers caught", "Legit. challenged", "Blocked: takeovers / legit."], rows_counts, [1.2, 1.0, 0.8, 0.8])

    # --- per rule
    def rrow(label, name):
        out = [label]
        for m in (G, V):
            r = m["rules_ablation"].get(name)
            out += ["n/a", "n/a"] if r is None else [f"{r['TP']} ({pct(r['detection_rate'], 0)}%)", f"{r['FP']:,} ({pct(r['false_challenge_rate'], 2)}%)"]
        return out

    def mrow(label, key):
        out = [label]
        for m in (G, V):
            r = m["main"][key]
            out += [f"{cnt(r['TP'])} ({pct(r['detection_rate'], 0)}%)", f"{cnt(r['FP'])} ({pct(r['false_challenge_rate'], 2)}%)"]
        return out
    rule_names = [("new_user", "New user"), ("new_country", "New country"), ("new_device", "New device"),
                  ("impossible_travel", "Impossible travel"), ("locked", "Lockout")]
    rule_names = [(k, n) for k, n in rule_names if k in ra or k in V["rules_ablation"]]
    rows_rules = [rrow(n, k) for k, n in rule_names] + [rrow("All rules + lockout", "all rules + lockout"),
                                                         mrow("Model only", MO), mrow("Model + rules (deployed)", PROP)]
    others = [k for k in ra if "+" in k and "impossible" not in k and k != "all rules + lockout"]  # every rule but travel
    extra_ip = ra["all rules + lockout"]["TP"] - ra[max(others, key=len)]["TP"] if others else None
    dev = ra.get("new_device")
    dev_txt = "" if dev is None else (
        f" The new-device rule caught {dev['TP']} takeovers for {dev['FP']} false challenges (precision {pct(dev['precision'], 0)}%); "
        f"it is aimed at targeted attackers who copy the victim's country but not the device.")
    gm_vs = (gp["TP"] - gm["TP"], gp["FP"] - gm["FP"])
    cause_dev = f"{gc['new_device']:,} by a new device, " if "new_device" in gc else ""
    txt = para_after(spacer, (
        f"*What the rules do.* Table {roman(tno[0])} runs every rule alone. On the generated data the rules and the lockout without the model caught {gr['TP']} of "
        f"{n_g['ato']} takeovers ({pct(gr['detection_rate'], 0)}%) with {pct(gr['false_challenge_rate'], 2)}% false challenges. The new-country rule is an efficient one: it caught "
        f"{ra['new_country']['TP']} takeovers for {ra['new_country']['FP']} false challenges (precision {pct(ra['new_country']['precision'], 0)}%).{dev_txt} The impossible-travel rule caught "
        f"{ra['impossible_travel']['TP']} for {ra['impossible_travel']['FP']} false challenges (precision {pct(ra['impossible_travel']['precision'], 0)}%) and adds "
        f"{'only ' + str(extra_ip) + ' takeovers' if extra_ip is not None else 'few takeovers'} to the other rules, "
        "because honest users who travel or use a VPN look like impossible travellers while most attackers already come from a new country. "
        f"Next to the model, the rules add {gm_vs[0]} caught takeovers ({gm['TP']} to {gp['TP']}) and {gm_vs[1]} false challenges ({gm['FP']:,} to {gp['FP']:,}). Of the "
        f"{gc['count']:,} false challenges of the deployed policy, {gc['impossible_travel']:,} were caused by impossible travel, {gc['new_country']:,} by a new country, "
        f"{cause_dev}"
        f"and {gc['model_only']:,} by the model alone (a login can have several causes), against {gcb['count']:,} false challenges of the baseline, {gcb['new_country']:,} of them "
        f"from a new country. On the validation period the rules had raised detection from {pct(G['rules_validation']['model_only_detection'])}% to "
        f"{pct(G['rules_validation']['model_plus_rules_detection'])}% and false challenges from {pct(G['rules_validation']['model_only_fcr'], 2)}% to "
        f"{pct(G['rules_validation']['model_plus_rules_fcr'], 2)}%, so the trade was known before testing. "
        f"On the generated data the new-user rule and the lockout never fired (new user: {rs['rule_new_user']['takeovers'] + rs['rule_new_user']['legit']} logins, "
        f"lockout: {rs['locked']['takeovers'] + rs['locked']['legit']} logins): every test user has a history and no generated user makes {lock['failures']} wrong "
        f"passwords in an hour. On the public data both fire: the new-user rule challenged {vrs['rule_new_user']['takeovers']} takeovers and "
        f"{vrs['rule_new_user']['legit']:,} legitimate first logins (the baseline challenges first logins too), and the lockout stopped "
        f"{vrs['locked']['legit']} legitimate and {vrs['locked']['takeovers']} takeover logins. Both rules are also checked by the automated tests in tests/ and by the live demo."),
        like=body_like)
    spacer, t_rules = numbered_table(txt, "Each Rule on Its Own (Test Period)",
                                     ["Rule", "Gen.: caught", "Gen.: false ch.", "Public: caught", "Public: false ch."], rows_rules, [1.1, 0.7, 0.8, 0.7, 0.8])

    # --- why real returning users were challenged
    def fcell(fb, k, v):
        d = 1 if fb is vfb else 2  # generated rates are small: two decimals
        return "n/a" if v is None else f"{v:,} ({pct(v / fb['returning_real_logins'], d)}%)"

    def fc_rows():
        ind = "\u00a0\u00a0"
        spec = [("Behaviour changed", lambda r: r["changed"])]
        spec += [(ind + n_, (lambda r, c=c: r["changed_reasons"][c]))
                 for n_, c in (("new country", "new_country"), ("new device", "new_device"), ("impossible travel", "impossible_travel"))]
        spec += [("Behaviour unchanged", lambda r: r["unchanged"])]
        spec += [(ind + n_, (lambda r, c=c: r["unchanged_categories"][c]))
                 for n_, c in (("new network", "new_network"), ("new IP, known network", "new_ip"), ("new city", "new_city"),
                               ("unusual hour", "unusual_hour"), ("shared IP / failed logins", "shared_or_failed"),
                               ("nothing new", "nothing_new"))]
        spec += [("All false challenges", lambda r: r["flagged"])]
        return [[lbl] + [fcell(fb, k, f(fbp(fb, k))) for fb in (vfb, gfb) for k in (MO, PROP)] for lbl, f in spec]
    v_b, g_b = fbp(vfb, BASE), fbp(gfb, BASE)
    v_m, v_d, g_m, g_d = fbp(vfb, MO), fbp(vfb, PROP), fbp(gfb, MO), fbp(gfb, PROP)
    dname = lambda k, n_: UNCH_TXT[dom[(n_, k)]]  # noqa: E731
    txt = para_after(spacer, (
        f"*Why real users were challenged.* The false-challenge rate stays the main measure; Table {roman(tno[0])} explains it. It takes the legitimate logins of returning users "
        f"({vfb['returning_real_logins']:,} public, {gfb['returning_real_logins']:,} generated) that were challenged and asks if the user's behaviour had changed: a new country, "
        "a new device or impossible travel. Asking for MFA on such a login is reasonable, though it is still extra work for the user. The other challenges are split by what was unusual for that user at that moment, "
        "and each login is counted once, in the first group that fits (top to bottom). One login can have several reasons for a change, so the three rows under 'changed' "
        f"can add up to more than their total. The baseline challenges only logins with a change, by construction ({v_b['flagged']:,} public, {g_b['flagged']:,} generated); "
        f"Table {t_counts} gives the takeovers each policy caught. "
        f"On the public data the deployed policy challenged {v_d['flagged']:,} returning real logins ({pct(v_d['flagged'] / vfb['returning_real_logins'])}%): "
        f"{v_d['changed']:,} with changed behaviour and {v_d['unchanged']:,} without. The model alone challenged {v_m['unchanged']:,} logins without a change, "
        f"mostly for {dname(MO, 'pub')} ({v_m['unchanged_categories'][dom[('pub', MO)]]:,}); the rules add only {v_d['unchanged'] - v_m['unchanged']} such logins, which come from the lockout. "
        f"On the generated data the deployed policy challenged {g_d['flagged']:,} ({pct(g_d['flagged'] / gfb['returning_real_logins'], 2)}%): {g_d['changed']:,} with a change "
        f"({g_d['changed_reasons']['impossible_travel']:,} of them impossible travel) and {g_d['unchanged']:,} without, mostly for {dname(PROP, 'gen')} "
        f"({g_d['unchanged_categories'][dom[('gen', PROP)]]:,}); these are the logins the list above attributes to the model alone. "
        "A new city never decides a challenge, because a login from a new city nearly always also comes from a new IP address or network, which are counted first."), like=body_like)
    spacer, t_why = numbered_table(txt, "Why Real Users Were Challenged (Returning Users, Test Period)",
                                   ["Reason", "Public: model only", "Public: deployed", "Generated: model only", "Generated: deployed"],
                                   fc_rows(), [1.2, 0.55, 0.55, 0.55, 0.55])
    if t_rules != "V":
        warn(f"the Methodology text says the rules table is Table V but it is Table {t_rules}")

    # --- parts of the score
    unc_higher = vA[UNC]["auc"] > vA[MODEL]["auc"]
    mod_better = all(A[MODEL]["auc"] > A["UBA + context (unsupervised)"]["auc"] for A in (vA, gA))
    txt = para_after(spacer, (
        f"Table {roman(tno[0])} shows the parts of the score by their AUC, which does not depend on a threshold. The learned model ranks logins "
        f"{'slightly better' if mod_better else 'about as well'} than the behaviour terms alone. Without the sign rule the AUC is "
        f"{'higher' if unc_higher else 'not higher'} on the public data ({vA[UNC]['auc']:.3f} against {vA[MODEL]['auc']:.3f}), but "
        f"that model learns, for example, that more failed passwords mean {'less' if guw['failed_attempts'] < 0 else 'more'} risk (weight {guw['failed_attempts']:.2f} on the generated data). "
        "An attacker could use this, so we keep the monotone model. Adding the rules lowers the AUC "
        f"({gA[MODEL]['auc']:.3f} to {gp['auc']:.3f} generated, {vA[MODEL]['auc']:.3f} to {vp['auc']:.3f} public) because a login flagged by a rule is ranked above every "
        f"other login, whatever the model says; the AUC is not the measure of the deployed policy, the counts in Tables III to {t_rules} are."), like=body_like)
    names = {"UBA only (unsupervised)": "Behaviour terms only", "UBA + context (unsupervised)": "Behaviour + context",
             UNC: "Learned, no sign rule", MODEL: "Learned, monotone (model only)"}
    rows_parts = [[names[k], num(vA[k]["auc"]), num(gA[k]["auc"])] for k in gA] + [["Model + rules (deployed)", num(vp["auc"]), num(gp["auc"])]]
    spacer, t_parts = numbered_table(txt, "Parts of the Proposed Score (Test Period)", ["Variant", "AUC, public", "AUC, generated"], rows_parts, [1.8, 0.9, 1.1])

    # --- by attack
    at = G["by_attack"]
    atk = lambda k: {"stuffing": "Credential stuffing", "phishing": "Phishing", "targeted": "Targeted"}.get(k, k.capitalize())  # noqa: E731
    rows_at = [[f"{atk(k)} ({v['n']})", pct(v["baseline"], 0), pct(v["proposed"], 0), pct(v["proposed_model_only"], 0), pct(v["rules_only"], 0)]
               for k, v in at.items()]
    txt2 = para_after(spacer, (
        f"Fig. 5 and Table {roman(tno[0])} split the generated takeovers by attack type. Targeted attacks, which come from the victim's own country at the victim's usual hours, are the hardest: "
        f"the deployed policy caught {pct(at['targeted']['proposed'], 0)}%, the model alone {pct(at['targeted']['proposed_model_only'], 0)}%, the rules alone "
        f"{pct(at['targeted']['rules_only'], 0)}% and the baseline {pct(at['targeted']['baseline'], 0)}% of {at['targeted']['n']}. The block tier stopped "
        f"{pct(gp['block_rate_ato'], 0)}% of the generated takeovers outright, but only {pct(vp['block_rate_ato'], 0)}% of the public ones."), like=body_like)
    pic = picture_par(txt2, fig_path("fig_by_attack.png"), 3.1)
    cap4 = caption_after(pic, fig2, "Fig. 5.", "Generated data: share of takeovers caught per attack type (n = takeovers in the test period).")
    spacer, t_attack = numbered_table(cap4, "Takeovers Caught per Attack Type, Generated Data (%)",
                                      ["Attack (n)", "Baseline", "Model + rules", "Model only", "Rules only"], rows_at, [1.3, 0.55, 0.65, 0.55, 0.55])

    # --- seeds
    def fc(d, f):
        return f"{pct(d, 1)} / {pct(f, 2)}"
    rows_seed = []
    for r in seed_runs:
        sr = R["sig"]["runs"][f"seed-{r['seed']}"]
        rows_seed.append([f"{r['seed']} ({r['test_ato']})", fc(r["baseline_detection"], r["baseline_fcr"]), fc(r["proposed_detection"], r["proposed_fcr"]),
                          fc(r["modelonly_detection"], r["modelonly_fcr"]), fc(r["rulesonly_detection"], r["rulesonly_fcr"]),
                          f"{pval(sr['mcnemar_exact_p']).replace('= ', '')} (+{sr['takeovers_only_proposed_caught']}/−{sr['takeovers_only_baseline_caught']})"])
    ms = lambda k: f"{pct(agg[k + '_detection']['mean'], 1)} ± {pct(agg[k + '_detection']['std'], 1)} / {pct(agg[k + '_fcr']['mean'], 2)}"  # noqa: E731
    rows_seed.append(["Mean ± std", ms("baseline"), ms("proposed"), ms("modelonly"), ms("rulesonly"), ""])
    rows_seed.append([f"All {n_seeds} pooled ({s5['takeovers']})", "", "", "", "",
                      f"{pval(s5['mcnemar_exact_p']).replace('= ', '')} (+{s5['only_proposed_caught']}/−{s5['only_baseline_caught']})"])
    wins = sum(1 for r in seed_runs if r["proposed_detection"] > r["baseline_detection"])
    more_fc = sum(1 for r in seed_runs if r["proposed_fcr"] > r["baseline_fcr"])
    txt = para_after(spacer, (
        f"Table {roman(tno[0])} repeats the generated experiment with {n_seeds} seeds. The deployed policy caught more takeovers than the baseline in {wins} of {n_seeds} seeds "
        f"({pct(agg['proposed_detection']['mean'])} ± {pct(agg['proposed_detection']['std'])}% against {pct(agg['baseline_detection']['mean'])} ± {pct(agg['baseline_detection']['std'])}%) and "
        f"challenged more legitimate logins in {more_fc} of {n_seeds} ({pct(agg['proposed_fcr']['mean'], 2)} ± {pct(agg['proposed_fcr']['std'], 2)}% against "
        f"{pct(agg['baseline_fcr']['mean'], 2)} ± {pct(agg['baseline_fcr']['std'], 2)}%). Each cell shows detection / false-challenge rate in %; the last column is the McNemar p-value "
        "with the takeovers caught only by the deployed policy (+) and only by the baseline (−); the last row pools all seeds."), like=body_like)
    spacer, t_seeds = numbered_table(txt, f"{n_seeds} Generated Datasets: Detection / False Challenges (%)",
                                     ["Seed (takeovers)", "Baseline", "Model + rules", "Model only", "Rules only", "McNemar p (+/−)"], rows_seed,
                                     [0.75, 0.55, 0.6, 0.55, 0.55, 0.65])
    team_no = roman(tno[0])

    # ---- B. Cloud performance ----
    scaling = G.get("scaling")
    if not scaling:
        warn("metrics.json has no 'scaling'; using the one of results/metrics.json")
        scaling = json.load(open(os.path.join(ALT_RESULTS, "metrics.json")))["scaling"]
    s0, s1 = scaling[0], scaling[-1]
    last = lv[-1]
    measured = datetime.datetime.fromisoformat(R["api"]["measured"].replace("Z", "+00:00")).strftime("%-d %B %Y at %H:%M UTC")
    p = set_text(P_("[Report cloud-specific measurements"), (
        f"*Batch.* The worker downloaded the public file, checked it, counted it twice and cut the sample in {F['seconds'] / 60:.0f} minutes. The public experiment "
        f"then took {R['pub_log']['total_seconds']:.0f} s and the generated one, with {n_seeds} seeds, {R['gen_log']['total_seconds']:.0f} s. Scoring one login takes "
        f"{V['engine']['mean_score_latency_us']:.0f} µs, against {V['engine']['mean_baseline_latency_us']:.0f} µs for the rules. Fig. 6 shows that time grows about linearly: "
        f"{s0['events']:,} logins took {s0['seconds']:.1f} s and {s1['events']:,} took {s1['seconds']:.1f} s."))
    pic = picture_par(p, fig_path("fig_scaling.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 6.", "Batch time on the EC2 worker for growing numbers of logins (labels: logins per second).")
    p = para_after(cap, (
        f"*Live service.* We sent {sum(r['requests'] for r in lv):,} test logins from outside AWS through CloudFront over HTTPS (the path real users take), with {sum(r['errors'] for r in lv) or 'no'} errors. The median answer took "
        f"{lv[0]['p50_ms']:.0f} ms with one client and {last['p50_ms']:.0f} ms with {last['concurrency']} clients (Fig. 7); about {last['server_p50_ms']:.0f} ms of that is "
        "spent in the server, the rest is the internet path and a new HTTPS connection per request. Sent directly to the load balancer over HTTP from the same "
        "home connection, about one connection in four was dropped and retried after seconds, while CloudFront's own connections to the load balancer were "
        "steady and the load balancer counted no rejected connections, so we report the CloudFront path." + (
            f" These two tests ran on {measured}, before the hard rules, the lockout and the demo site were added to the service, and we did not repeat them; "
            "the rules add only a few comparisons per request, but this is not measured." if LOAD_TEST_BEFORE_RULES else "")), like=body_like)
    pic = picture_par(p, fig_path("fig_api_latency.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 7.", "Response time of the live service for 1 to 20 clients at the same time (median and 95th percentile).")
    p = para_after(cap, (
        f"*Scaling.* We then sent logins without pause for {sc['minutes']:.0f} minutes with {sc['clients']} clients, about {sc['total']['ok'] / sc['minutes'] / 1000:.1f} thousand per minute. The Auto Scaling "
        f"group started with two servers, reacted to the alarm on requests per server, and had four in service after {up / 60:.1f} minutes "
        f"(Fig. 8). All {sc['total']['ok']:,} logins were answered, with {sc['total']['errors'] or 'no'} errors. After the load stopped the group returned to two "
        "servers by itself. The delay comes from the alarm, which needs several minutes of high load, so a short burst must be handled by the running servers."), like=body_like)
    pic = picture_par(p, fig_path("fig_autoscaling.png"), 3.1)
    cap = caption_after(pic, fig2, "Fig. 8.", "Auto Scaling test: logins per minute (top) and number of web servers (bottom).")
    para_after(cap, (
        "*Monitoring.* The dashboard shows decisions, servers, requests, response time and CPU. During the test the alarm for "
        "many blocked logins (10 or more per minute) went off and returned to normal afterwards, as intended."), like=body_like)

    # ---- C. Discussion ----
    p = set_text(P_("[Interpret the results"), (
        "*Why the two datasets differ.* Behaviour analytics needs behaviour to learn from, but history is not the only reason. In the generated data a user has on average "
        f"{GD['rows'] / GD['users']:.0f} logins, so an unusual network stands out. In the public data half of the users have at most {F['full']['successful_logins_per_user']['0.5']:.0f} successful logins in "
        f"a year. {first_pct:.0f}% of the legitimate public test logins are the first one of their account in the data. A first login has no history to be unusual against, so "
        "it is challenged by policy and the Results compare the detectors on returning users only."))
    no_dev_pub = vw["browser"] == 0 and vw["os"] == 0
    p = para_after(p, (
        f"*What the model uses.* On both datasets the IP address (weight {vw['ip']:.2f} public, {gw['ip']:.2f} generated) and the network "
        f"({vw['asn']:.2f}, {gw['asn']:.2f}) matter most. Browser and OS weigh {gw['browser']:.2f} and {gw['os']:.2f} on the generated data and "
        f"{vw['browser']:.2f} and {vw['os']:.2f} on the public data."
        + (" This suggests that our generator makes attackers' devices easier to recognise than they are in practice, so the public result should "
           "be trusted more." if no_dev_pub else "")), like=p)
    p = para_after(p, (
        f"*What the score adds.* A rule has one fixed working point; a score can be moved. Read from the test curve in Fig. 4, the learned score alone (without the rules) would catch about "
        f"{100 * near:.0f}% of the public takeovers while challenging only about {100 * near_fpr:.0f}% of legitimate logins. We did not choose this point in advance, so it is a hint for "
        "future work and not a result. The score also adds a block tier and shows its reasons."), like=p)
    p = para_after(p, (
        f"*Trade-offs.* Across {n_seeds} generated datasets the deployed policy caught {pct(agg['proposed_detection']['mean'])} ± {pct(agg['proposed_detection']['std'])}% against "
        f"{pct(agg['baseline_detection']['mean'])} ± {pct(agg['baseline_detection']['std'])}%, and in {base_better} of them the baseline caught more. It challenged "
        f"{agg['proposed_fcr']['mean'] / agg['baseline_fcr']['mean']:.1f} times as many legitimate logins ({pct(agg['proposed_fcr']['mean'], 2)}% against {pct(agg['baseline_fcr']['mean'], 2)}%). "
        f"The model alone, with the same challenge budget as the baseline, caught {pct(agg['modelonly_detection']['mean'])} ± {pct(agg['modelonly_detection']['std'])}% at "
        f"{pct(agg['modelonly_fcr']['mean'], 2)}%, and the rules alone {pct(agg['rulesonly_detection']['mean'])}% at {pct(agg['rulesonly_fcr']['mean'], 2)}%. "
        "Its computing cost is negligible in all cases; the network parts of the architecture cost far more than the scoring."), like=p)
    p = para_after(p, (
        f"*Honest reading.* On the generated data the deployed policy is not a free improvement. It catches {gp['TP']} takeovers in the main run against {gb['TP']} for the baseline "
        f"({sg(s42['mcnemar_exact_p'])} alone, {sg(s5['mcnemar_exact_p'])} when {n_seeds} seeds are pooled) and pays with {ratio:.1f} times the false challenges "
        f"({pct(gp['false_challenge_rate'], 2)}% against {pct(gb['false_challenge_rate'], 2)}%). "
        + (f"The largest single cause is the impossible-travel rule ({gc['impossible_travel']:,} of {gc['count']:,} false challenges), which adds "
           f"{'only ' + str(extra_ip) if extra_ip is not None else 'few'} catches to the other rules. "
           if CLAIMS['travel_main_cause'] else "")
        + f"The model alone, with the same challenge budget as the baseline, gives {gm['TP']} takeovers at {pct(gm['false_challenge_rate'], 2)}% false challenges, "
          f"against the baseline's {gb['TP']} at {pct(gb['false_challenge_rate'], 2)}%. The rules are there for guarantees that a replay cannot show: a new account is always "
          "challenged and a password-guessing attack is stopped by the lockout; on the generated data these two never fire, on the public data they fire but mostly on legitimate logins. "
          f"On the returning users of the public data the deployed policy and the baseline are {'not ' if p_known >= 0.05 else ''}"
          f"significantly different ({vkp['TP']} against {vkb['TP']} of {k_ato}, McNemar p {pval(p_known)}); "
          f"the model alone challenged {pct(vkm['false_challenge_rate'])}% of their legitimate logins against {pct(vkb['false_challenge_rate'])}% for the baseline, "
          f"and the deployed policy {pct(vkp['false_challenge_rate'])}%"
          + (". The deployed policy challenges every login the baseline challenges (a new device or country) and, on top, the logins "
             "the model flags for a new IP address or network (Table VI); next to the model alone, the rules add the new-device challenges back. "
             if vfb["policies"][PROP]["changed"] == vfb["policies"][BASE]["flagged"] and vfb["policies"][BASE]["unchanged"] == 0
             and claims["the rules add more false challenges than the model's gap to the baseline (public, returning users)"]
             else ". ")
          + "The public data has no coordinates, so impossible travel cannot be tested there."), like=p)
    if IPX:
        p = para_after(p, (
            f"*A tested change that we did not adopt.* On the public data the largest group of false challenges without a changed behaviour is a new IP address on a known network "
            f"({xfb['base']['new_ip']:,} of {xfb['base']['flagged']:,} false challenges in Table {t_why}). Dynamic home and mobile addresses change often, so a new IP address on a network the user already uses may be harmless. "
            "We tested one change: the IP term of the model is set to 0 for such a login. The model was trained again and the thresholds were set again on the validation data. "
            f"The rule for the decision was fixed before we looked at the test data: adopt the change only if, on both datasets, the validation AUC of the model drops by no more than "
            f"{IPX['decision_rule']['max_val_auc_drop']} and the false challenges at the baseline's detection level do not increase. "
            f"On the public data the change passed: the validation AUC went from {xpv['base']['auc']:.4f} to {xpv['variant']['auc']:.4f} and the false challenges from "
            f"{xpv['base']['fcr_at_baseline_detection']['count']:,} to {xpv['variant']['fcr_at_baseline_detection']['count']:,} of {xpv['base']['fcr_at_baseline_detection']['of']:,}. "
            f"On the generated data it failed, narrowly: the AUC went from {xgv['base']['auc']:.4f} to {xgv['variant']['auc']:.4f}, within the limit, "
            f"but the false challenges rose from {xgv['base']['fcr_at_baseline_detection']['count']:,} to {xgv['variant']['fcr_at_baseline_detection']['count']:,} of {xgv['base']['fcr_at_baseline_detection']['of']:,}. "
            "The rule needs both datasets, so we did not adopt the change, and the results in this report are those of the original model. "
            "Afterwards we looked at the test data once. "
            f"On the returning users of the public data the change caught {xp_v['TP']} takeovers of {xp_v['n_takeovers']} instead of {xp_b['TP']}, "
            f"challenged {xp_v['FP']:,} instead of {xp_b['FP']:,} legitimate logins ({pct(xp_v['false_challenge_rate'])}% instead of {pct(xp_b['false_challenge_rate'])}%) "
            f"and raised the AUC of the model from {xpt['base']['auc_learned']:.3f} to {xpt['variant']['auc_learned']:.3f}. "
            f"The false challenges for a new IP address on a known network fell from {xfb['base']['new_ip']:,} to {xfb['variant']['new_ip']:,}, "
            f"while those for a new network rose from {xfb['base']['new_network']:,} to {xfb['variant']['new_network']:,}. "
            f"The difference in catches is not significant (McNemar p {pval(xp_p)}). "
            f"On the generated data the test result was nearly the same ({xg_v['TP']} of {xg_v['n_takeovers']} takeovers in both runs, {xg_b['FP']:,} and {xg_v['FP']:,} false challenges). "
            "The change is a candidate for future work, to be tested on data with more takeovers."), like=p)

    # ---- VIII. Limitations ----
    lim = set_text(P_("[State the current limitations"), (
        "*Data and evaluation.* (i) Neither dataset is a raw log of real logins: the public one is synthesized from real logins by its authors, the other is "
        f"ours. (ii) The public test period has only {n_v['ato']} takeovers ({k_ato} on returning users), so the intervals are wide. (iii) We use a sample of users, so signals that "
        "count accounts per IP are weaker than in the full data. (iv) The original demo page uses made-up users of the generated data; the demo site uses real "
        "accounts created at sign-up. (v) We assume that an honest user always passes MFA and an attacker never does. (vi) The new-user rule and the "
        "lockout never fire in the generated test data; on the public data they fire mostly on legitimate logins, so their security value is shown by the automated tests and the live demo, not by the replay. (vii) The impossible-travel rule (900 km/h) is "
        "responsible for most extra false challenges; its threshold was not tuned and it relies on IP-based positions, which VPNs and mobile networks make unreliable. "
        "It should be tuned on validation data or combined with device and network context."))
    lim = para_after(lim, (
        "*Security and deployment.* (viii) The hop from CloudFront to the load balancer is plain HTTP over the AWS network; only the visitor's hop is HTTPS, and "
        "a custom domain with a certificate on the load balancer would close the gap. (ix) POST /login-risk trusts its caller by design, because it is meant to be called by a "
        "login server: anyone who reaches the load balancer can send any user, address or position. It needs caller authentication (for example IAM or mutual TLS) in production. "
        "(x) The lockout lets an attacker lock a known account out for five minutes at a time, so it needs per-address throttling or a way to unlock. "
        "(xi) The code is sent by e-mail, not by SMS or an app. Amazon SES is in the sandbox, so it sends only to verified addresses: a tester must verify their address first, and a public site would need production access. (xii) The origin secret is passed to the servers "
        "as a stack parameter in their start-up script; AWS Secrets Manager would be better. (xiii) The service has one NAT gateway, so one zone failure would cut outgoing "
        "internet access. (xiv) The account type does not allow console sign-in for the member users."
        + (" (xv) The load and scaling tests were run before the rules and the demo site were added." if LOAD_TEST_BEFORE_RULES else "")), like=lim)
    para_after(lim, (
        "*Future work.* A device is recognised only by browser family and operating system. A MAC address cannot be used: it never leaves the local network, "
        "so a server on the internet does not see it, and browsers do not reveal it. A persistent device cookie (\"remember this device\") would be a stronger "
        "device signal. Further steps: choose a lower challenge budget in advance and test it on new data, "
        + ("test again the change that treats a new IP address on a known network as low risk (on data with more takeovers), " if IPX else "")
        + "find signals that can judge a first login, send "
        "codes by SMS or an app (and ask SES for production access), add a domain name, and connect the service to an identity provider."), like=lim)
    cl = set_text(P_("[Summarise the problem"), (
        "We built a risk-adaptive authentication service on AWS that scores every login from behaviour and context, applies hard rules (new user, new country, new device, "
        "impossible travel, lockout) and asks for MFA only when needed. It runs in its own network across two Availability Zones behind CloudFront and a load balancer, is created from one template, and "
        f"scaled from two to four servers while answering {sc['total']['ok']:,} logins with {sc['total']['errors'] or 'no'} errors. On generated data with long user histories the deployed policy caught "
        f"{pct(gp['detection_rate'])}% of takeovers against {pct(gb['detection_rate'])}% for static rules, but challenged {ratio:.1f} times as many legitimate logins "
        f"({pct(gp['false_challenge_rate'], 2)}% against {pct(gb['false_challenge_rate'], 2)}%); {gain_txt}. On public data, where most users "
        f"log in only a few times and the first login is always challenged, it caught {vkp['TP']} against {vkb['TP']} of {k_ato} takeovers of returning users (McNemar p {pval(p_known)}). Simple rules are therefore a strong "
        "reference. What the policy adds is a challenge level that can be tuned, a block tier that spares honest users, a lockout, and a reason for each decision."))

    # ---- team ----
    set_text([x for x in doc.paragraphs if x.text.strip() == "TABLE IV"][-1], f"TABLE {team_no}")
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
        "Configuration details": f"Configuration: {region}, {itype} and t3.micro, AMI {cloud['image_id']}, seed {cfg['seed']}, Python {env['python']}, "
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
    ("ec2_instances.png", "EC2 console after the Cognito update: two web servers (t3.micro) running, one in each Availability Zone; the two terminated ones were replaced by an instance refresh."),
    ("autoscaling_activity.png", "Auto Scaling group rba-web during the scaling test of Fig. 8 (17 Dec 22:40 UTC): the request alarm raised the desired capacity from 2 to 4 and launched i-0a1122b3128b0895f; the later termination is from an instance refresh on 18 Dec."),
    ("launch_template.png", "Launch template rba-web, version 3 (the one the Auto Scaling group uses): AMI ami-0f4ee4755de7eb299, instance type t3.micro, key pair rba-key, security group, and an 8 GiB encrypted gp3 volume."),
    ("load_balancer.png", "Application Load Balancer and its healthy targets."),
    ("vpc_map.png", "VPC resource map: two public and two private subnets in two Availability Zones, with their route tables."),
    ("s3_bucket.png", "S3 bucket with the code, model, processed, raw, results and seeds folders."),
    ("iam_users.png", "IAM users, one per team member."),
    ("dashboard_top.png", "CloudWatch dashboard during the scaling test: decisions, servers, requests and response time."),
    ("dashboard_bottom.png", "CloudWatch dashboard: CPU and the latest decisions from the application log."),
    ("alarm_history.png", "CloudWatch alarm \"many blocked logins\": it went off during the test and recovered."),
    ("cloudfront.png", "Amazon CloudFront distribution d3powe8k9hxpf9.cloudfront.net: its only origin is the load balancer (Elastic Load Balancing, HTTP only), giving HTTPS for the demo site."),
    ("site_login.png", "Demo site after the Cognito update: the first login of a new account gets STEP-UP (reason: new user) and the 6-digit code is e-mailed by Amazon SES, never shown on the page. Panels show the context from the device (browser location, browser, system) and from the server (time, IP address, network, country, city); IP address and coordinates blurred for privacy."),
    ("cloudformation.png", "CloudFormation stack rba, deployed successfully (UPDATE_COMPLETE)."),
    ("cognito.png", "Amazon Cognito user pool rba-users: the accounts and passwords of the demo site."),
    ("ses.png", "Amazon SES: the verified sender address of the step-up code (address blurred; SES sandbox)."),
    ("lambda.png", "Lambda function rba-profile-loader, started by S3 when a new model is uploaded."),
    ("demo_block.png", "Live demo on EC2 behind the load balancer: an account takeover is blocked."),
    ("billing.png", "AWS credits on 17 December 2026: $180 available. The used amount still shows $0 because AWS updates this page about once a day."),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.environ.get("RBA_RESULTS") or os.path.join(ROOT, "results"))
    ap.add_argument("--out", default=os.path.join(ROOT, "report", "CS489_Phase2_Report.docx"))
    a = ap.parse_args()
    print("wrote", build(a.results, a.out))


if __name__ == "__main__":
    main()
