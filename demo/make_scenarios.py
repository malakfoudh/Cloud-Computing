"""Build demo scenarios (real users from the dataset) for demo/index.html.

Writes demo/scenarios.js, which the page loads with a <script> tag (works from
file:// without a web server).

Usage: python demo/make_scenarios.py [--profiles results/model/profiles.json]
"""
import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def top(counts):
    return max(counts, key=counts.get)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", default=os.path.join(ROOT, "results", "model", "profiles.json"))
    a = ap.parse_args()
    profiles = json.load(open(a.profiles))
    users = sorted(profiles.items(), key=lambda kv: -kv[1]["n"])
    (u1, p1), (u2, p2), (u3, p3) = users[10], users[40], users[80]

    def habitual(uid, p):
        c = p["counts"]
        return {"user_id": uid, "ip": top(c["ip"]), "asn": top(c["asn"]), "country": top(c["country"]),
                "device_type": top(c["device_type"]), "os": top(c["os"]), "browser": top(c["browser"]),
                "lat": p["last"]["lat"], "lon": p["last"]["lon"]}

    h1 = habitual(u1, p1)
    travel = dict(habitual(u2, p2), ip="10.9.44.12", asn="64530", country="AE", lat=25.2, lon=55.27,
                  note_time_shift_h=9)
    stuffing = dict(habitual(u3, p3), ip="100.17.200.31", asn="64600", country="US", lat=40.71,
                    lon=-74.01, browser="Headless Chrome 131", os="Linux", device_type="desktop")
    targeted = dict(habitual(u1, p1), ip="10.3.77.201", asn="64502")
    scenarios = [
        {"name": "Habitual login", "expect": "ALLOW",
         "story": "Known user, usual IP, device and place.", "body": h1},
        {"name": "Same user, new network", "expect": "ALLOW or STEP_UP",
         "story": "Same device and city, but a different ISP / IP (e.g. a cafe).", "body": targeted},
        {"name": "Travelling user", "expect": "STEP_UP",
         "story": "Known device, but a new country. Zero trust: verify, don't block.", "body": travel},
        {"name": "Account takeover", "expect": "BLOCK",
         "story": "Stolen password used from a datacenter IP with a headless browser.",
         "body": stuffing, "failed_before": 3},
    ]
    with open(os.path.join(ROOT, "demo", "scenarios.js"), "w") as f:
        f.write("window.SCENARIOS = " + json.dumps(scenarios, indent=1) + ";\n")
    outputs = os.path.join(ROOT, "deploy", "outputs.json")
    if os.path.exists(outputs):  # fills in the API address; config.js is not committed
        with open(outputs) as src, open(os.path.join(ROOT, "demo", "config.js"), "w") as f:
            f.write("window.RBA_API = " + json.dumps(json.load(src)["api_url"]) + ";\n")
    print("wrote demo/scenarios.js with", len(scenarios), "scenarios")


if __name__ == "__main__":
    main()
