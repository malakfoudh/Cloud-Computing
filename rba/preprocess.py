"""Preprocessing: raw login telemetry -> clean, time-split event stream.

Steps (in order):
  1. schema mapping (synthetic or Kaggle RBA dataset -> common schema)
  2. cleaning: strip/normalise strings, drop rows without user/timestamp
  3. missing values -> "unknown" (categorical) / NaN kept for lat-lon
  4. de-duplication of identical events
  5. feature derivation: epoch seconds, 4-hour time-of-day bin
  6. chronological ordering and temporal split
       warm-up (profile building) 60 % | validation 20 % | test 20 %
     A temporal split avoids leaking the future into user profiles.

Usage:
    python -m rba.preprocess --raw s3://BUCKET/raw/logins.csv.gz \
        --out s3://BUCKET/processed/
"""
import argparse
import time

import pandas as pd

from rba import io_utils

CATEGORICAL = ["user_id", "ip", "asn", "country", "city", "device_type", "os", "browser"]
SPLITS = (0.60, 0.80)

# Public RBA dataset: fixed calendar split, chosen from the label counts only, before any
# method was run. The takeover labels stop in November 2020, so later months (where a missing
# label may just mean "not investigated") are left out. Takeovers: 59 train, 27 validation, 55 test.
REAL_SPLIT = ("2020-06-01", "2020-08-01", "2020-12-01")  # validation starts, test starts, end

# Column mapping for the public RBA dataset (Wiefling et al., Kaggle)
KAGGLE_RBA = {
    "Login Timestamp": "timestamp", "User ID": "user_id", "IP Address": "ip",
    "ASN": "asn", "Country": "country", "City": "city", "Device Type": "device_type",
    "OS Name and Version": "os", "Browser Name and Version": "browser",
    "Login Successful": "success", "Is Attack IP": "is_attack",
    "Is Account Takeover": "is_ato",
}


def load_raw(path, source):
    df = io_utils.read_csv(path)
    if source == "kaggle-rba":
        df = df.rename(columns=KAGGLE_RBA)[list(KAGGLE_RBA.values())]
        df["lat"] = float("nan")   # dataset has no coordinates
        df["lon"] = float("nan")
        df["attack_type"] = df["is_ato"].map({True: "ato", 1: "ato"}).fillna("")
        df["event_id"] = [f"k{i:09d}" for i in range(len(df))]
        for c in ("success", "is_attack", "is_ato"):
            df[c] = df[c].astype(str).str.lower().isin(["true", "1"]).astype(int)
    return df


def preprocess(df, calendar=None):
    stats = {"raw_rows": int(len(df))}
    df = df.dropna(subset=["user_id", "timestamp"]).copy()
    stats["after_dropna"] = int(len(df))
    for c in CATEGORICAL:
        df[c] = df[c].astype(str).str.strip().replace({"": "unknown", "nan": "unknown", "None": "unknown"})
    for c in ("os", "browser"):
        # drop minor versions so "Chrome 120.0.1" and "Chrome 120.0.2" match
        df[c] = df[c].str.replace(r"(\d+)\.[\d.]+", r"\1", regex=True)
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True, format="mixed").astype("int64") // 10**9
    dedup_cols = ["user_id", "ts", "ip", "browser", "os", "success"]
    before = len(df)
    df = df.drop_duplicates(subset=dedup_cols)
    stats["duplicates_removed"] = int(before - len(df))
    df["hour_bin"] = ((df["ts"] % 86400) // 14400).astype(int).astype(str)  # 6 bins of 4h
    if calendar:
        val_start, test_start, end = (int(pd.Timestamp(x, tz="UTC").timestamp()) for x in calendar)
        stats["after_label_period_removed"] = int((df.ts >= end).sum())
        df = df[df.ts < end]
    df = df.sort_values(["ts", "event_id"]).reset_index(drop=True)
    t_min, t_max = df.ts.min(), df.ts.max()
    cut1 = t_min + (t_max - t_min) * SPLITS[0]
    cut2 = t_min + (t_max - t_min) * SPLITS[1]
    if calendar:
        cut1, cut2 = val_start, test_start
    df["split"] = "warmup"
    df.loc[df.ts >= cut1, "split"] = "val"
    df.loc[df.ts >= cut2, "split"] = "test"
    stats["rows"] = int(len(df))
    return df, stats


def summarize(df, stats):
    s = dict(stats)
    s.update({
        "users": int(df.user_id.nunique()),
        "features": ["ip", "asn", "country", "city", "lat", "lon", "device_type", "os",
                     "browser", "hour_bin", "success"],
        "successful_logins": int(df.success.sum()),
        "failed_logins": int((df.success == 0).sum()),
        "attack_attempts": int(df.is_attack.sum()),
        "ato_logins": int(df.is_ato.sum()),
        "compromised_accounts": int(df[df.is_ato == 1].user_id.nunique()),
        "attack_types": {k: int(v) for k, v in df[df.is_ato == 1].attack_type.value_counts().items()},
        "date_range": [str(pd.to_datetime(df.ts.min(), unit="s")), str(pd.to_datetime(df.ts.max(), unit="s"))],
        "split_rows": {k: int(v) for k, v in df.split.value_counts().items()},
        "split_ato": {k: int(v) for k, v in df[df.is_ato == 1].split.value_counts().items()},
        "countries": int(df.country.nunique()),
        "distinct_ips": int(df.ip.nunique()),
    })
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default="data/raw/logins.csv.gz")
    ap.add_argument("--source", choices=["synthetic", "kaggle-rba"], default="synthetic")
    ap.add_argument("--out", default="data/processed/")
    a = ap.parse_args()
    t = time.time()
    df, stats = preprocess(load_raw(a.raw, a.source), REAL_SPLIT if a.source == "kaggle-rba" else None)
    summary = summarize(df, stats)
    summary["preprocess_seconds"] = round(time.time() - t, 2)
    cols = ["event_id", "ts", "user_id", "ip", "asn", "country", "city", "lat", "lon",
            "device_type", "os", "browser", "hour_bin", "success", "is_attack", "is_ato",
            "attack_type", "split"]
    io_utils.write_csv(df[cols], io_utils.join(a.out, "events.csv.gz"))
    io_utils.write_json(summary, io_utils.join(a.out, "dataset_summary.json"))
    print(f"processed {summary['rows']:,} events in {summary['preprocess_seconds']} s -> {a.out}")


if __name__ == "__main__":
    main()
