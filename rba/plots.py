"""Figures for the report (sized for one IEEE column, 3.4 in wide).

Usage: python -m rba.plots --results results/ --out results/figures/
"""
import argparse
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, ORANGE, AQUA, GRAY, TEXT = "#257de0", "#f47230", "#00b894", "#9a9a9a", "#333333"
BASE, PROP = ORANGE, BLUE

plt.rcParams.update({
    "font.size": 7.5, "font.family": "DejaVu Sans", "axes.edgecolor": "#bbbbbb",
    "axes.labelcolor": TEXT, "xtick.color": TEXT, "ytick.color": TEXT,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": "#e6e6e6", "grid.linewidth": 0.6, "legend.frameon": False,
    "savefig.dpi": 300, "savefig.bbox": "tight",
})


def _bar_labels(ax, bars, fmt="{:.1f}"):
    for b in bars:
        ax.annotate(fmt.format(b.get_height()), (b.get_x() + b.get_width() / 2, b.get_height()),
                    xytext=(0, 2), textcoords="offset points", ha="center", va="bottom",
                    fontsize=6.5, color=TEXT)


def roc(m, out):
    fig, ax = plt.subplots(figsize=(3.4, 2.5))
    styles = {"UBA only (unsupervised)": (GRAY, "--"),
              "UBA + context (unsupervised)": (AQUA, "-."),
              "Proposed (learned risk model)": (PROP, "-")}
    for name, (c, ls) in styles.items():
        r = m["roc"][name]
        auc = m["ablation"][name]["auc"]
        ax.plot([100 * x for x in r["fpr"]], [100 * y for y in r["tpr"]], color=c, ls=ls,
                lw=1.6, label=f"{name.replace(' (unsupervised)', '')} (AUC {auc:.3f})")
    b = m["main"]["Baseline (static rules)"]
    ax.scatter([100 * b["false_challenge_rate"]], [100 * b["detection_rate"]], s=36, color=BASE,
               zorder=5, edgecolor="white", linewidth=1.2, label="Baseline static rules")
    p = m["main"]["Proposed (learned risk model)"]
    ax.scatter([100 * p["false_challenge_rate"]], [100 * p["detection_rate"]], s=36, color=PROP,
               marker="D", zorder=6, edgecolor="white", linewidth=1.2, label="Proposed operating point")
    ax.set_xlim(0, 3)
    ax.set_ylim(40, 101)
    ax.set_xlabel("False-challenge rate on legitimate logins (%)")
    ax.set_ylabel("Account-takeover detection rate (%)")
    ax.legend(loc="lower right", fontsize=6.2)
    fig.savefig(os.path.join(out, "fig_roc.png"))
    plt.close(fig)


def comparison(m, out):
    names = ["Baseline (static rules)", "Proposed (learned risk model)", "Proposed, low-friction (max-F1)"]
    labels = ["Baseline", "Proposed", "Low-\nfriction"]
    colors = [BASE, PROP, "#8fbef0"]
    fig, axes = plt.subplots(1, 2, figsize=(3.4, 2.1))
    for ax, key, title in ((axes[0], "detection_rate", "Detection rate (%) ↑"),
                           (axes[1], "false_challenge_rate", "False-challenge rate (%) ↓")):
        vals = [100 * m["main"][n][key] for n in names]
        bars = ax.bar(range(3), vals, color=colors, width=0.62, edgecolor="white", linewidth=1)
        _bar_labels(ax, bars, "{:.1f}" if key == "detection_rate" else "{:.2f}")
        ax.set_xticks(range(3))
        ax.set_xticklabels(labels, fontsize=6.5)
        ax.set_title(title, fontsize=7.5, color=TEXT)
        ax.grid(axis="x", visible=False)
        ax.set_ylim(0, max(vals) * 1.2)
    fig.tight_layout(w_pad=1.5)
    fig.savefig(os.path.join(out, "fig_comparison.png"))
    plt.close(fig)


def by_attack(m, out):
    at = m["by_attack"]
    keys = list(at)
    fig, ax = plt.subplots(figsize=(3.4, 2.0))
    w = 0.38
    x = range(len(keys))
    b1 = ax.bar([i - w / 2 for i in x], [100 * at[k]["baseline"] for k in keys], w, color=BASE,
                label="Baseline", edgecolor="white", linewidth=1)
    b2 = ax.bar([i + w / 2 for i in x], [100 * at[k]["proposed"] for k in keys], w, color=PROP,
                label="Proposed", edgecolor="white", linewidth=1)
    _bar_labels(ax, list(b1) + list(b2), "{:.0f}")
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{k}\n(n={at[k]['n']})" for k in keys])
    ax.set_ylabel("Detection rate (%)")
    ax.set_ylim(0, 115)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.16))
    fig.savefig(os.path.join(out, "fig_by_attack.png"))
    plt.close(fig)


def scaling(m, out):
    if "scaling" not in m:
        return
    s = m["scaling"]
    fig, ax = plt.subplots(figsize=(3.4, 1.9))
    ev = [r["events"] / 1000 for r in s]
    ax.plot(ev, [r["seconds"] for r in s], color=PROP, marker="o", ms=4, lw=1.6)
    for r in s:
        ax.annotate(f"{r['events_per_s'] / 1000:.0f}k ev/s", (r["events"] / 1000, r["seconds"]),
                    xytext=(4, -9), textcoords="offset points", fontsize=6.2, color=TEXT)
    ax.set_xlabel("Login events processed (thousands)")
    ax.set_ylabel("Batch time (s)")
    ax.set_ylim(0, max(r["seconds"] for r in s) * 1.25)
    fig.savefig(os.path.join(out, "fig_scaling.png"))
    plt.close(fig)


def lambda_latency(lat, out):
    rows = lat["levels"]
    fig, ax = plt.subplots(figsize=(3.4, 1.9))
    c = [r["concurrency"] for r in rows]
    ax.plot(c, [r["p50_ms"] for r in rows], color=PROP, marker="o", ms=4, lw=1.6, label="p50")
    ax.plot(c, [r["p95_ms"] for r in rows], color=BASE, marker="s", ms=4, lw=1.6, label="p95")
    ax.set_xlabel("Concurrent clients")
    ax.set_ylabel("End-to-end latency (ms)")
    ax.set_xticks(c)
    ax.set_ylim(0, max(r["p95_ms"] for r in rows) * 1.25)
    ax.legend(loc="upper left", ncol=2)
    fig.savefig(os.path.join(out, "fig_lambda_latency.png"))
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results/")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = a.out or os.path.join(a.results, "figures")
    os.makedirs(out, exist_ok=True)
    m = json.load(open(os.path.join(a.results, "metrics.json")))
    roc(m, out)
    comparison(m, out)
    by_attack(m, out)
    scaling(m, out)
    lat_path = os.path.join(a.results, "lambda_latency.json")
    if os.path.exists(lat_path):
        lambda_latency(json.load(open(lat_path)), out)
    print("figures ->", out)


if __name__ == "__main__":
    main()
