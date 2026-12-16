"""Record where an experiment ran (so reported results state their real origin)."""
import json
import os
import platform
import socket
import sys
import urllib.request


def _imds(path, token):
    req = urllib.request.Request(f"http://169.254.169.254/latest/{path}",
                                 headers={"X-aws-ec2-metadata-token": token})
    return urllib.request.urlopen(req, timeout=0.5).read().decode()


def ec2_metadata():
    try:
        req = urllib.request.Request("http://169.254.169.254/latest/api/token", method="PUT",
                                     headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
        token = urllib.request.urlopen(req, timeout=0.5).read().decode()
        doc = json.loads(_imds("dynamic/instance-identity/document", token))
        return {"platform": "AWS EC2", "instance_type": doc["instanceType"],
                "region": doc["region"], "availability_zone": doc["availabilityZone"],
                "instance_id": doc["instanceId"], "image_id": doc["imageId"]}
    except Exception:
        return None


def collect():
    import numpy, pandas, sklearn
    info = {
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "hostname": socket.gethostname(),
        "libs": {"numpy": numpy.__version__, "pandas": pandas.__version__,
                 "scikit-learn": sklearn.__version__},
    }
    ec2 = ec2_metadata()
    info["cloud"] = ec2 or {"platform": "local (not a cloud run)"}
    try:
        with open("/proc/meminfo") as f:
            info["mem_gb"] = round(int(f.readline().split()[1]) / 1e6, 1)
    except OSError:
        pass
    return info
