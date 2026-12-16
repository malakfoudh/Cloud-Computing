"""Read/write helpers that work transparently with local paths and s3:// URIs."""
import io
import json
import os


def _split(uri):
    b, _, k = uri[5:].partition("/")
    return b, k


def _s3():
    import boto3
    return boto3.client("s3")


def read_bytes(path):
    if path.startswith("s3://"):
        b, k = _split(path)
        return _s3().get_object(Bucket=b, Key=k)["Body"].read()
    with open(path, "rb") as f:
        return f.read()


def write_bytes(data, path, content_type="application/octet-stream"):
    if path.startswith("s3://"):
        b, k = _split(path)
        _s3().put_object(Bucket=b, Key=k, Body=data, ContentType=content_type)
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def read_csv(path, **kw):
    import pandas as pd
    comp = "gzip" if path.endswith(".gz") else None
    return pd.read_csv(io.BytesIO(read_bytes(path)), compression=comp, **kw)


def write_csv(df, path):
    buf = io.BytesIO()
    comp = {"method": "gzip", "mtime": 0} if path.endswith(".gz") else None
    df.to_csv(buf, index=False, compression=comp)
    write_bytes(buf.getvalue(), path, "text/csv")


def read_json(path):
    return json.loads(read_bytes(path))


def write_json(obj, path):
    write_bytes(json.dumps(obj, indent=2, default=str).encode(), path, "application/json")


def join(base, *parts):
    return "/".join([base.rstrip("/")] + [p.strip("/") for p in parts])


def upload_dir(local_dir, dest):
    """Copy every file of a local folder to dest (local folder or s3:// prefix)."""
    for root, _, files in os.walk(local_dir):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, local_dir)
            write_bytes(read_bytes(src), join(dest, rel))
