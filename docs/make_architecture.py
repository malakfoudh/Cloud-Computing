"""Draw the cloud architecture diagram (Fig. 1) -> docs/architecture.png

Usage: python docs/make_architecture.py
"""
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "architecture.png")
_o = os.path.join(os.path.dirname(os.path.dirname(OUT)), "deploy", "outputs.json")
S3_MODE = os.path.exists(_o) and json.load(open(_o)).get("backend") == "s3"
# AWS architecture-icon category colours
C = {"storage": "#7AA116", "compute": "#ED7100", "db": "#C925D1", "net": "#8C4FFF",
     "mgmt": "#E7157B", "sec": "#DD344C", "client": "#444444"}
INK = "#222222"

fig, ax = plt.subplots(figsize=(7.0, 5.0))
ax.set_xlim(0, 140)
ax.set_ylim(0, 100)
ax.axis("off")


def box(x, y, w, h, title, sub, kind):
    col = C[kind]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.5",
                                fc=col + "14", ec=col, lw=1.4))
    ty = y + h - 3.2 if sub else y + h / 2
    ax.text(x + w / 2, ty, title, ha="center", va="center", fontsize=7.6,
            fontweight="bold", color=INK)
    ax.text(x + w / 2, y + (h - 4.5) / 2, sub, ha="center", va="center", fontsize=6.1,
            color="#444444", linespacing=1.25)
    return (x, y, w, h)


def arrow(p, q, label="", color="#555555", rad=0.0, lx=0, ly=0, style="-|>", ls="-"):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=9, lw=1.1, color=color,
                                 connectionstyle=f"arc3,rad={rad}", linestyle=ls))
    if label:
        ax.text((p[0] + q[0]) / 2 + lx, (p[1] + q[1]) / 2 + ly, label, fontsize=5.8, color=color,
                ha="center", va="center", bbox=dict(fc="white", ec="none", pad=0.6))


def zone(x, y, w, h, title):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=2",
                                fc="none", ec="#9aa3b2", lw=0.9, ls=(0, (4, 3))))
    ax.text(x + 1.5, y + h - 2.2, title, fontsize=7, color="#5a6472", fontweight="bold", va="center")


# AWS cloud boundary
ax.add_patch(FancyBboxPatch((22, 2), 116, 96, boxstyle="round,pad=0.2,rounding_size=2",
                            fc="#fafbfc", ec="#232F3E", lw=1.3))
ax.text(24, 95.5, "AWS Cloud · us-east-1", fontsize=8, fontweight="bold", color="#232F3E", va="center")
zone(25, 58, 110, 34, "Batch pipeline: data, experiments, model training")
zone(25, 4, 110, 43, "Real-time zero-trust access path")

# ---- batch lane ----
box(28, 62, 30, 23, "Amazon S3", "raw/  ·  processed/\nresults/<run-id>/\nmodel/  ·  code/\nSSE-S3, private", "storage")
box(72, 62, 30, 23, "Amazon EC2", "Amazon Linux 2023\npreprocess → stream\nscoring → train risk\nmodel → evaluate", "compute")
box(111, 66, 21, 15, "AWS IAM", "LabRole /\ninstance profile", "sec")

# ---- online lane ----
box(2, 22, 17, 16, "Client", "login app /\nweb demo", "client")
box(28, 19, 24, 22, "Function URL" if S3_MODE else "API Gateway", ("HTTPS endpoint" if S3_MODE else "HTTP API") + "\nPOST /login-risk\n/login-failed\n/mfa-verified", "compute" if S3_MODE else "net")
box(62, 19, 26, 22, "AWS Lambda", "rba-risk-engine\nPython 3.12, 512 MB\nUBA + context +\nlearned risk model", "compute")
box(60, 6, 30, 9, "CloudWatch Logs", "", "mgmt")
DB = C["storage"] if S3_MODE else C["db"]
if S3_MODE:
    box(99, 12, 34, 29, "S3 live state", "state/profiles/\n(behaviour profiles)\nstate/ip/ (IP windows)\nstate/events/\n(audit log)", "storage")
else:
    box(99, 12, 34, 29, "Amazon DynamoDB", "rba-user-profiles\n(behaviour profiles)\nrba-ip-activity (TTL)\nrba-auth-events\n(audit log, TTL)", "db")

# batch arrows
arrow((58, 78), (72, 78), "① raw data", color=C["storage"], ly=2.2)
arrow((72, 68), (58, 68), "② processed,\nresults, model", color=C["compute"], ly=-3.6)
arrow((111, 73), (102, 73), color=C["sec"], ls=(0, (3, 2)))
ax.text(106.5, 76, "role", fontsize=5.6, color=C["sec"], ha="center")
# S3 -> online
arrow((47, 62), (72, 41), "③ model + global stats\n(Lambda cold start)", color=C["storage"], lx=-6, ly=0)
arrow((56, 62), (110, 41), "④ profiles bulk load", color=DB, rad=-0.1, lx=12, ly=2)
# online arrows
arrow((19, 33), (28, 33), color=C["client"])
arrow((28, 27), (19, 27), color=C["client"])
ax.text(10.5, 40.5, "login context →", fontsize=5.4, ha="center", color=C["client"])
ax.text(10.5, 19.5, "ALLOW /\nSTEP_UP / BLOCK", fontsize=5.4, ha="center", va="top", color=C["client"])
arrow((52, 30), (62, 30), color=C["compute"] if S3_MODE else C["net"])
arrow((88, 34), (99, 34), "read\nprofile", color=DB, ly=3.5)
arrow((99, 25), (88, 25), "update /\naudit", color=DB, ly=-3.8)
arrow((75, 19), (75, 15), color=C["mgmt"])

fig.savefig(OUT, dpi=300, bbox_inches="tight", facecolor="white")
print("wrote", OUT)
