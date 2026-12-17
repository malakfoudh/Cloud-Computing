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
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.axisbelow": True,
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
    low_fcr = max(b["false_challenge_rate"], p["false_challenge_rate"]) < 0.03
    ax.set_xlim(0, 3 if low_fcr else 100)  # zoom in when both methods challenge few users
    ax.set_ylim(40 if low_fcr else 0, 101)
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


def api_latency(lat, out):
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
    fig.savefig(os.path.join(out, "fig_api_latency.png"))
    plt.close(fig)


def two_datasets(public, generated, out):
    """Detection and false challenges of both methods on both datasets."""
    names = ["Baseline (static rules)", "Proposed (learned risk model)"]
    fig, axes = plt.subplots(2, 2, figsize=(3.4, 3.3))
    for row, (m, title) in zip(axes, ((public, "Public data"), (generated, "Generated data"))):
        n = m["test_counts"]["ato"]
        for ax, key, label in ((row[0], "detection_rate", "takeovers caught (%)"),
                               (row[1], "false_challenge_rate", "false challenges (%)")):
            vals = [100 * m["main"][x][key] for x in names]
            bars = ax.bar(range(2), vals, color=[BASE, PROP], width=0.6, edgecolor="white", linewidth=1)
            if key == "detection_rate":  # 95 % Wilson intervals
                from rba.experiments import wilson
                ci = [[100 * v for v in wilson(m["main"][x]["TP"], n)] for x in names]
                ax.errorbar(range(2), vals, yerr=[[v - c[0] for v, c in zip(vals, ci)], [c[1] - v for v, c in zip(vals, ci)]],
                            fmt="none", ecolor="#555555", elinewidth=0.9, capsize=3)
                for i, v in enumerate(vals):
                    ax.text(i, v / 2, f"{v:.1f}", ha="center", color="white", fontsize=7, fontweight="bold")
                ax.set_ylim(0, 108)
            else:
                _bar_labels(ax, bars, "{:.1f}" if max(vals) > 3 else "{:.2f}")
                ax.set_ylim(0, max(vals) * 1.25)
            ax.set_xticks(range(2))
            ax.set_xticklabels(["Baseline", "Proposed"], fontsize=6.5)
            ax.set_title(f"{title}:\n{label}", fontsize=6.8, color=TEXT)
            ax.grid(axis="x", visible=False)
    fig.tight_layout(w_pad=1.2, h_pad=1.0)
    fig.savefig(os.path.join(out, "fig_two_datasets.png"))
    plt.close(fig)


def autoscaling(d, out):
    """Load and number of web servers during infra/scale_test.py."""
    t = d["timeline"]
    mins = [r["second"] / 60 for r in t]
    rate = [60 * (b["requests"] - a["requests"]) / max(b["second"] - a["second"], 1) for a, b in zip(t, t[1:])]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(3.4, 2.5), sharex=True)
    a1.plot(mins[1:], rate, color=PROP, lw=1.6)
    a1.set_ylabel("Logins / min")
    a1.set_ylim(0, max(rate) * 1.2)
    a2.step(mins, [r["desired"] for r in t], where="post", color=BASE, lw=1.4, ls="--", label="requested")
    a2.step(mins, [r["in_service"] for r in t], where="post", color=AQUA, lw=1.6, label="in service")
    a2.set_ylabel("Web servers")
    a2.set_ylim(0, 5)
    a2.set_yticks(range(5))
    a2.set_xlabel("Minutes since the load started")
    a2.legend(loc="lower right", ncol=2)
    fig.tight_layout(h_pad=0.6)
    fig.savefig(os.path.join(out, "fig_autoscaling.png"))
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
        api_latency(json.load(open(lat_path)), out)
    scale_path, real = os.path.join(a.results, "autoscaling.json"), os.path.join(a.results, "real_data", "metrics.json")
    if os.path.exists(scale_path):
        autoscaling(json.load(open(scale_path)), out)
    if os.path.exists(real):
        two_datasets(json.load(open(real)), m, out)
    print("figures ->", out)


if __name__ == "__main__":
    main()
