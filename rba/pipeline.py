"""End-to-end pipeline, executed on the EC2 worker (or locally for testing).

  1. generate raw login telemetry          -> s3://BUCKET/raw/logins.csv.gz
  2. preprocess (read from S3)             -> s3://BUCKET/processed/
  3. experiments (read processed from S3)  -> results/  (metrics, scored logins)
  4. figures                               -> results/figures/
  5. upload results + model artefacts      -> s3://BUCKET/results/RUN_ID/
                                              s3://BUCKET/model/  (used by Lambda)

Usage:
    python -m rba.pipeline --bucket my-bucket --run-id run-001 --scaling
    python -m rba.pipeline --local            # same steps, local folders only
"""
import argparse
import json
import subprocess
import sys
import time

from rba import io_utils


def step(name, args, log):
    t = time.time()
    print(f"\n=== {name} ===", flush=True)
    subprocess.run([sys.executable, "-m"] + args, check=True)
    log.append({"step": name, "seconds": round(time.time() - t, 2), "cmd": " ".join(args)})


def seed_runs(a, root, log):
    """Repeat the experiment with other seeds; aggregate mean / std of key metrics."""
    import statistics
    rows = []
    for seed in [a.seed] + list(a.extra_seeds):
        res_dir = "results" if seed == a.seed else f"results/seeds/seed-{seed}"
        if seed != a.seed:
            raw = io_utils.join(root, "seeds", f"seed-{seed}", "raw.csv.gz")
            proc = io_utils.join(root, "seeds", f"seed-{seed}", "processed")
            step(f"seed {seed}: generate", ["rba.generate_data", "--users", str(a.users), "--days",
                                            str(a.days), "--seed", str(seed), "--out", raw], log)
            step(f"seed {seed}: preprocess", ["rba.preprocess", "--raw", raw, "--out", proc], log)
            step(f"seed {seed}: experiments", ["rba.experiments", "--processed", proc, "--out", res_dir], log)
        m = io_utils.read_json(io_utils.join(res_dir, "metrics.json"))
        b, p = m["main"]["Baseline (static rules)"], m["main"]["Proposed (model + rules)"]
        lf = m["main"]["Proposed, low-friction (model + rules)"]
        mo, ro = m["main"]["Proposed model only (no rules)"], m["main"]["Rules only"]
        rows.append({"seed": seed, "test_ato": m["test_counts"]["ato"],
                     "baseline_detection": b["detection_rate"], "baseline_fcr": b["false_challenge_rate"],
                     "baseline_f1": b["f1"], "proposed_detection": p["detection_rate"],
                     "proposed_fcr": p["false_challenge_rate"], "proposed_f1": p["f1"],
                     "proposed_account_detection": p["account_detection"],
                     "baseline_account_detection": b["account_detection"],
                     "lowfriction_detection": lf["detection_rate"], "lowfriction_fcr": lf["false_challenge_rate"],
                     "lowfriction_f1": lf["f1"], "auc": m["ablation"]["Proposed (learned risk model)"]["auc"],
                     "modelonly_detection": mo["detection_rate"], "modelonly_fcr": mo["false_challenge_rate"],
                     "modelonly_f1": mo["f1"], "rulesonly_detection": ro["detection_rate"],
                     "rulesonly_fcr": ro["false_challenge_rate"], "rulesonly_f1": ro["f1"]})
    keys = [k for k in rows[0] if k not in ("seed",)]
    agg = {k: {"mean": round(statistics.mean(r[k] for r in rows), 4),
               "std": round(statistics.stdev(r[k] for r in rows), 4) if len(rows) > 1 else 0.0}
           for k in keys}
    io_utils.write_json({"seeds": [r["seed"] for r in rows], "runs": rows, "aggregate": agg},
                        "results/seed_summary.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--run-id", default=time.strftime("run-%Y%m%d-%H%M%S"))
    ap.add_argument("--users", type=int, default=3000)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--scaling", action="store_true")
    ap.add_argument("--skip-generate", action="store_true", help="raw data already uploaded")
    ap.add_argument("--real", action="store_true",
                    help="use the sample of the public RBA dataset (made by rba.fetch_real); does not replace the live model")
    ap.add_argument("--extra-seeds", type=int, nargs="*", default=[],
                    help="repeat generate/preprocess/experiments with these seeds (robustness)")
    a = ap.parse_args()
    if not a.local and not a.bucket:
        ap.error("--bucket is required unless --local")

    root = "data" if a.local else f"s3://{a.bucket}"
    raw = io_utils.join(root, "raw", "logins.csv.gz")
    processed = io_utils.join(root, "processed")
    if a.real:
        raw, processed = io_utils.join(root, "raw", "rba-sample.csv.gz"), io_utils.join(root, "processed", "real")
    log = []
    t0 = time.time()
    if not (a.skip_generate or a.real):
        step("generate", ["rba.generate_data", "--users", str(a.users), "--days", str(a.days),
                          "--seed", str(a.seed), "--out", raw], log)
    step("preprocess", ["rba.preprocess", "--raw", raw, "--out", processed]
         + (["--source", "kaggle-rba"] if a.real else []), log)
    exp = ["rba.experiments", "--processed", processed, "--out", "results"]
    step("experiments", exp + (["--scaling"] if a.scaling else []), log)
    if a.extra_seeds:
        seed_runs(a, root, log)
    step("figures", ["rba.plots", "--results", "results"], log)

    summary = {"run_id": a.run_id, "total_seconds": round(time.time() - t0, 2), "steps": log,
               "args": vars(a), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0))}
    io_utils.write_json(summary, "results/pipeline_log.json")
    io_utils.write_bytes(io_utils.read_bytes(io_utils.join(processed, "dataset_summary.json")),
                         "results/dataset_summary.json")
    if not a.local:
        dest = f"s3://{a.bucket}/results/{a.run_id}"
        io_utils.upload_dir("results", dest)
        if not a.real:
            io_utils.upload_dir("results/model", f"s3://{a.bucket}/model")
        print(f"\nuploaded results -> {dest}")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
