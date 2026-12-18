"""Draw Fig. 1, the deployed AWS architecture (infra/template.yaml) -> docs/architecture.png

Usage: python docs/make_architecture.py
"""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "architecture.png")
# AWS architecture-icon category colours
C = {"storage": "#5E8A10", "compute": "#D86613", "db": "#B01FB9", "net": "#7B3FE4",
     "mgmt": "#D0156C", "sec": "#C92A3F", "client": "#444444"}
INK = "#222222"

fig, ax = plt.subplots(figsize=(7.7, 6.2))
ax.set_xlim(-10, 144)
ax.set_ylim(0, 124)
ax.axis("off")


def frame(x, y, w, h, title, ec, fc="none", ls="-", lw=1.1, size=6.8):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.2", fc=fc, ec=ec, lw=lw, ls=ls))
    ax.text(x + 1.3, y + h - 2.3, title, fontsize=size, fontweight="bold", color=ec, va="center", zorder=6,
            bbox=dict(fc=fc if fc != "none" else "white", ec="none", pad=0.4))


def box(x, y, w, h, title, sub, kind, fs=5.4):
    col = C[kind]
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.0", fc="white", ec=col, lw=1.3, zorder=3))
    ax.text(x + w / 2, y + h - 2.5, title, ha="center", va="center", fontsize=6.6, fontweight="bold", color=INK, zorder=4)
    ax.text(x + w / 2, y + (h - 3.8) / 2, sub, ha="center", va="center", fontsize=fs, color="#444444", linespacing=1.2, zorder=4)


def title(x, y, w, h, text, kind):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.0", fc="white", ec=C[kind], lw=1.3, zorder=3))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=6.2, fontweight="bold", color=INK, zorder=4)


def arrow(pts, color, n=None, ls="-", at=None, style="-|>"):
    """Straight segments through pts; a numbered dot marks the step."""
    for p, q in zip(pts[:-2], pts[1:-1]):
        ax.plot([p[0], q[0]], [p[1], q[1]], color=color, lw=1.15, ls=ls, zorder=5, solid_capstyle="round")
    ax.add_patch(FancyArrowPatch(pts[-2], pts[-1], arrowstyle=style, mutation_scale=8, lw=1.15, color=color,
                                 linestyle=ls, shrinkA=0, shrinkB=0, zorder=5))
    if n:
        x, y = at or ((pts[-2][0] + pts[-1][0]) / 2, (pts[-2][1] + pts[-1][1]) / 2)
        ax.text(x, y, str(n), fontsize=5.6, fontweight="bold", color="white", ha="center", va="center", zorder=7,
                bbox=dict(boxstyle="circle,pad=0.22", fc=color, ec="white", lw=0.6))


# ---- outside AWS ----
box(-9, 76, 27, 14, "Users", "browser: /site demo,\ndemo page and\nPOST /login-risk", "client")
box(-9, 98, 27, 21, "Amazon CloudFront", "global edge service\nHTTPS (*.cloudfront.net)\nadds viewer IP, ASN,\ncountry, city, lat/lon\n+ secret X-Origin-Verify", "net", fs=5.0)
box(-9, 32, 27, 14, "Zenodo", "public RBA\nlogin dataset", "client")

# ---- region and VPC ----
frame(22, 1, 121, 122, "AWS Region eu-north-1 (Stockholm), 2 zones, 4 subnets  ·  CloudFormation stack \"rba\"", "#232F3E", "#fafbfc", size=6.2)
frame(25, 22, 83, 95, "VPC 10.20.0.0/16", C["net"], "#ffffff", size=6.4)
for x, z, n in ((27, "a", 0), (61, "b", 1)):
    frame(x, 25, 32.5, 78, f"Availability Zone eu-north-1{z}", "#4a6fa5", ls=(0, (4, 3)), lw=0.9, size=4.9)
    frame(x + 1.2, 77, 30, 21, f"Public · 10.20.{n}.0/24", "#4d8a1f", "#f3f9ec", lw=0.8, size=5.0)
    frame(x + 1.2, 27, 30, 46, f"Private · 10.20.{10 + n}.0/24", "#1f6f8b", "#eef7fa", lw=0.8, size=5.0)

title(45, 106, 31, 6.5, "Internet gateway", "net")
box(39, 84, 43, 9, "Application Load Balancer", "HTTP 80 → target group 8080, /health", "net")
title(30, 78.3, 18, 4.4, "NAT gateway", "net")
frame(29.5, 47, 62, 22, "Auto Scaling: 2–4", C["compute"], "#fff7f0", ls=(0, (3, 2)), lw=1.0, size=5.2)
WEB = "t3.micro · risk engine + /site\nnew user, country, device\nor impossible travel → MFA\n5 fails in 1 h → 5-min lock\nrole rba-web-role"
box(30.5, 48.5, 27, 15, "EC2 web server", WEB, "compute", fs=4.6)
box(63, 48.5, 27, 15, "EC2 web server", WEB, "compute", fs=4.6)
box(30, 29, 27, 16, "EC2 batch worker", "m7i-flex.large · 16 GB gp3\npreprocess, train, test\nrole rba-batch-role\nends itself after the job", "compute")
box(94.5, 34.5, 12.8, 29.5, "VPC", "gateway\nendpoints\nfor S3 and\nDynamoDB\n\n(traffic\ndoes not\nuse the\nNAT)", "net", fs=5.0)

# ---- regional services ----
box(113, 92, 28.5, 19, "Amazon DynamoDB", "rba-user-profiles\nrba-accounts (codes)\nrba-ip-activity (TTL)\nrba-auth-events (TTL)", "db")
box(113, 70, 28.5, 14, "AWS Lambda", "rba-profile-loader\nrole rba-loader-role", "compute")
box(113, 40, 28.5, 18, "Amazon S3", "private, versioned,\nencrypted\ncode/ · raw/ · processed/\nresults/ · model/", "storage")
box(25, 4, 37, 14, "Amazon CloudWatch", "logs /rba/*, dashboard,\n3 alarms → SNS e-mail", "mgmt")
box(65, 4, 43, 14, "AWS IAM", "3 least-privilege roles,\n3 read-only users (1 per member)", "sec")
box(113, 2.5, 28.5, 10.5, "SSM and Budgets", "key pair + AMI id (SSM)\ncost alert (Budgets)", "mgmt", fs=5.0)
box(113, 14.5, 28.5, 11, "Amazon SES", "e-mails the step-up code\nsandbox: verified only", "net")
box(113, 27.5, 28.5, 11, "Amazon Cognito", "user pool rba-users:\nsite accounts, passwords", "sec")

# ---- real-time path (orange) ----
R = "#C2410C"
arrow([(4.5, 90), (4.5, 98)], R, 1, at=(4.5, 94))
ax.text(7.2, 94, "HTTPS", fontsize=5.0, color=R, va="center")
arrow([(18, 109.3), (45, 109.3)], R, 2, at=(25.5, 109.3))
ax.text(33.5, 105.6, "HTTP :80 +\nX-Origin-Verify", fontsize=4.6, linespacing=1.15, color=R, ha="center", va="center", zorder=7)
arrow([(60.2, 106), (60.2, 93)], R, 3, at=(60.2, 99))
arrow([(54.5, 84), (54.5, 63.5)], R, 4, at=(54.5, 75))
arrow([(79, 84), (79, 63.5)], R, 4, at=(79, 75))
arrow([(90, 60), (94.5, 60)], R, style="<|-|>")
arrow([(101, 64), (101, 88), (110.5, 88), (110.5, 101), (113, 101)], R, 5, at=(105.8, 88))
arrow([(87, 48.5), (87, 33), (113, 33)], R, 6, at=(101, 33))
arrow([(81, 48.5), (81, 20), (113, 20)], R, 7, at=(101, 20))
ax.text(88.3, 31.3, "via NAT gateway", fontsize=4.4, color=R, va="center", ha="left", zorder=7)
ax.text(84, 20.9, "via NAT gateway", fontsize=4.4, color=R, va="center", ha="left", zorder=7)
# ---- batch path (blue) ----
B = "#1D4ED8"
arrow([(18, 39), (30, 39)], B, "A", at=(23.6, 39))
arrow([(57, 43), (94.5, 43)], B, "B", at=(76, 43), style="<|-|>")
arrow([(107.3, 43), (113, 43)], B, style="<|-|>")
arrow([(127.2, 58), (127.2, 70)], B, "C")
arrow([(127.2, 84), (127.2, 92)], B, "D", at=(127.2, 88))
arrow([(113, 54), (107.3, 54)], B)
arrow([(94.5, 54), (90, 54)], B, "E", at=(93.1, 54))
ax.text(4.5, 29, "A: downloaded through\nthe NAT gateway", fontsize=4.9, color=B, ha="center", va="center")
# logs
arrow([(43.5, 29), (43.5, 18)], C["mgmt"], ls=(0, (3, 2)))
arrow([(70, 48.5), (70, 20.5), (58, 20.5), (58, 18)], C["mgmt"], ls=(0, (3, 2)))
ax.text(40.8, 20.2, "logs and metrics\nvia NAT gateway", fontsize=5.0, linespacing=1.15, color=C["mgmt"], va="center", ha="right")

fig.savefig(OUT, dpi=300, bbox_inches="tight", facecolor="white", pad_inches=0.03)
print("wrote", OUT)
