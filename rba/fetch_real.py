"""Download the public RBA login dataset into S3 and cut a user sample from it.

Source: S. Wiefling, P. R. Jorgensen, S. Thunem, L. Lo Iacono, "Login Data Set
for Risk-Based Authentication", Zenodo 2022, doi:10.5281/zenodo.6782156 (CC BY 4.0).
More than 33 million logins, synthesized by its authors from the real logins of
an online service in Norway. Runs on the EC2 worker, not on a laptop.

  1. download rba-dataset.zip and check its MD5      -> s3://BUCKET/raw/rba-dataset.zip
  2. pass 1: count logins, labels and users          -> results/RUN_ID/real_data_summary.json
  3. pass 2: keep ALL logins of the sampled users    -> s3://BUCKET/raw/rba-sample.csv.gz
     sample = every user with a labelled account takeover
              + N other users drawn at random (fixed seed)

Usage: python -m rba.fetch_real --bucket my-bucket --run-id fetch-001 --users 100000
"""
import argparse
import gzip
import hashlib
import json
import time
import urllib.request
import zipfile

import numpy as np
import pandas as pd

from rba import io_utils

RECORD = "https://zenodo.org/api/records/6782156"
TS, UID = "Login Timestamp", "User ID"
OK, ATT, ATO = "Login Successful", "Is Attack IP", "Is Account Takeover"
KEEP = [TS, UID, "IP Address", "Country", "City", "ASN", "Browser Name and Version",
        "OS Name and Version", "Device Type", OK, ATT, ATO]


def download(path):
    with urllib.request.urlopen(RECORD, timeout=60) as r:
        f = [x for x in json.load(r)["files"] if x["key"] == "rba-dataset.zip"][0]
    md5, n = hashlib.md5(), 0
    with urllib.request.urlopen(f["links"]["self"], timeout=120) as r, open(path, "wb") as out:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            out.write(b)
            md5.update(b)
            n += len(b)
            if n % (100 << 20) == 0:
                print(f"  {n >> 20} MB", flush=True)
    assert f["checksum"] == "md5:" + md5.hexdigest(), "download is damaged"
    return {"bytes": n, "checksum": f["checksum"]}


def chunks(path, **kw):
    """Read the CSV straight from the zip file (it is about 9 GB when unpacked)."""
    with zipfile.ZipFile(path) as z:
        name = [x for x in z.namelist() if x.lower().endswith(".csv") and "__MACOSX" not in x][0]
        with z.open(name) as f:
            yield from pd.read_csv(f, chunksize=1_000_000, **kw)


def describe(d):
    """Facts about the labels only: nothing here looks at how well a method performs."""
    month = d.ts.values.astype("datetime64[ms]").astype("datetime64[M]")
    names, n_month = np.unique(month, return_counts=True)
    ok = d[d.ok]
    per_user = ok.groupby("uid").size()
    ato = d[d.ato]
    first = ok.groupby("uid").ts.min()
    seen_before = int((ato.ts.values > first.reindex(ato.uid).values).sum())
    return {
        "logins": int(len(d)), "users": int(d.uid.nunique()), "successful": int(d.ok.sum()),
        "users_with_success": int(len(per_user)),
        "successful_logins_per_user": {str(q): float(per_user.quantile(q)) for q in (.25, .5, .75, .9, .99)},
        "from_attack_ip": int(d.att.sum()), "successful_from_attack_ip": int((d.att & d.ok).sum()),
        "takeover_logins": int(len(ato)), "takeover_successful": int(ato.ok.sum()),
        "takeover_users": int(ato.uid.nunique()), "takeover_from_attack_ip": int(ato.att.sum()),
        "takeover_with_earlier_successful_login": seen_before,
        "first": str(pd.to_datetime(d.ts.min(), unit="ms")), "last": str(pd.to_datetime(d.ts.max(), unit="ms")),
        "by_month": {str(m): {"logins": int(n), "takeovers": int((month[d.ato.values] == m).sum())}
                     for m, n in zip(names, n_month)},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--users", type=int, default=100_000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--zip", default="rba-dataset.zip")
    a = ap.parse_args()
    import boto3
    s3, t0 = boto3.client("s3"), time.time()
    info = download(a.zip)
    s3.upload_file(a.zip, a.bucket, "raw/rba-dataset.zip")
    print(f"dataset is in S3 after {time.time() - t0:.0f} s", flush=True)

    parts = []
    for i, c in enumerate(chunks(a.zip, usecols=[TS, UID, OK, ATT, ATO])):
        if i == 0:
            print(c.head(3).to_string(), c.dtypes.to_string(), sep="\n", flush=True)
        ts = c[TS] if c[TS].dtype.kind in "iu" else pd.to_datetime(c[TS], format="mixed").astype("datetime64[ms]").astype("int64")
        parts.append(pd.DataFrame({"ts": ts.astype("int64"), "uid": c[UID].astype("int64"),
                                   "ok": c[OK].astype(bool), "att": c[ATT].astype(bool), "ato": c[ATO].astype(bool)}))
    d = pd.concat(parts, ignore_index=True)
    del parts
    full = describe(d)
    print(json.dumps(full, indent=1), flush=True)

    ato_users = np.unique(d.uid[d.ato].values)
    others = np.setdiff1d(np.unique(d.uid[d.ok].values), ato_users)  # users who logged in at least once
    rng = np.random.default_rng(a.seed)
    keep = pd.Index(np.concatenate([ato_users, rng.choice(others, min(a.users, len(others)), replace=False)]))
    sample = describe(d[d.uid.isin(keep)])
    del d
    n = 0
    with gzip.open("rba-sample.csv.gz", "wt", newline="") as f:
        for i, c in enumerate(chunks(a.zip, usecols=KEEP)):
            c = c[c[UID].isin(keep)]
            c[KEEP].to_csv(f, index=False, header=(i == 0))
            n += len(c)
    s3.upload_file("rba-sample.csv.gz", a.bucket, "raw/rba-sample.csv.gz")
    io_utils.write_json({"source": "doi:10.5281/zenodo.6782156", "file": info, "seed": a.seed,
                         "random_users": a.users, "full": full, "sample": sample, "sample_rows": n,
                         "seconds": round(time.time() - t0, 1)},
                        f"s3://{a.bucket}/results/{a.run_id}/real_data_summary.json")
    print(f"sample: {n:,} logins of {len(keep):,} users; done in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
