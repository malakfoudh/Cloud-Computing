"""Cuts the AWS icons and the console screenshots used on the slides (needs Pillow). Output: presentation/img/."""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "presentation" / "img"
OUT.mkdir(exist_ok=True)

# official AWS icons, cut from our draw.io diagram (x, y, size)
DIAGRAM = Image.open(ROOT / "docs/diagrams/architecture.png").convert("RGB")
ICONS = {"users": (82, 139, 57), "cloudfront": (292, 140, 57), "lambda": (1640, 160, 57), "nat": (536, 369, 59), "alb": (681, 369, 59),
         "ec2": (682, 575, 57), "dynamodb": (1652, 280, 41), "cognito": (1640, 562, 57), "ses": (1640, 642, 57), "cloudwatch": (1640, 722, 57),
         "s3": (1640, 922, 57), "iam": (550, 1190, 57), "cloudformation": (1780, 1190, 57)}
for name, (x, y, d) in ICONS.items():
    icon = DIAGRAM.crop((x, y, x + d, y + d))
    if name in ("alb", "nat", "ec2"):  # these sit on a tinted subnet in the diagram: make the tint white
        tint = icon.getpixel((1, 1))
        icon.putdata([(255, 255, 255) if sum(abs(a - b) for a, b in zip(px, tint)) < 24 else px for px in icon.get_flattened_data()])
    icon.resize((228, 228), Image.LANCZOS).save(OUT / f"icon_{name}.png")

# console screenshots: the part to show, as fractions of the picture (left, top, right, bottom)
SHOTS = {"cloudformation": (0, 0, 1, 0.50), "ec2_instances": (0, 0, 1, 1), "site_login": (0, 0, 1, 0.60), "iam_users": (0.195, 0.21, 0.65, 0.53),
         "cognito": (0, 0, 0.34, 0.97), "dashboard_top": (0, 0.23, 1, 0.575), "autoscaling_activity": (0, 0.28, 1, 1)}
for name, (l, t, r, b) in SHOTS.items():
    im = Image.open(ROOT / f"docs/evidence/{name}.png").convert("RGB")
    im = im.crop((int(l * im.width), int(t * im.height), int(r * im.width), int(b * im.height)))
    im.thumbnail((1500, 1500), Image.LANCZOS)
    im.save(OUT / f"shot_{name}.png", optimize=True)
