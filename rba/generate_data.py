"""Synthetic login-telemetry generator for risk-based authentication (RBA).

Produces a labelled stream of login attempts that mimics the schema of the
public RBA login dataset of Wiefling et al. (timestamp, user, IP, ASN,
country, city, browser, OS, device type, success, attack labels) and adds
geo-coordinates for impossible-travel checks.

Legitimate behaviour deliberately contains realistic "benign anomalies"
(travel, new devices, VPN use, dynamic IPs, password typos) so that false
challenges can be measured. Three attack campaigns are injected:
  * stuffing  - credential stuffing from bot/proxy IPs, few successes
  * phishing  - remote account takeover with a stolen password
  * targeted  - local attacker (same country, common device), hardest case

Usage:
    python -m rba.generate_data --users 3000 --days 120 --seed 42 \
        --out data/raw/logins.csv.gz
"""
import argparse
import math
import random
from datetime import datetime, timezone

import pandas as pd

# (country, user weight, [(city, lat, lon), ...])
GEO = [
    ("EG", 0.30, [("Cairo", 30.04, 31.24), ("Giza", 30.01, 31.21), ("Alexandria", 31.20, 29.92)]),
    ("SA", 0.08, [("Riyadh", 24.71, 46.68), ("Jeddah", 21.49, 39.19)]),
    ("AE", 0.07, [("Dubai", 25.20, 55.27), ("Abu Dhabi", 24.45, 54.38)]),
    ("GB", 0.06, [("London", 51.51, -0.13), ("Manchester", 53.48, -2.24)]),
    ("DE", 0.06, [("Berlin", 52.52, 13.40), ("Munich", 48.14, 11.58)]),
    ("FR", 0.04, [("Paris", 48.86, 2.35), ("Lyon", 45.76, 4.84)]),
    ("US", 0.10, [("New York", 40.71, -74.01), ("Chicago", 41.88, -87.63), ("San Francisco", 37.77, -122.42)]),
    ("NO", 0.05, [("Oslo", 59.91, 10.75), ("Bergen", 60.39, 5.32)]),
    ("TR", 0.04, [("Istanbul", 41.01, 28.98), ("Ankara", 39.93, 32.86)]),
    ("IN", 0.06, [("Mumbai", 19.08, 72.88), ("Bangalore", 12.97, 77.59)]),
    ("JO", 0.03, [("Amman", 31.95, 35.93)]),
    ("MA", 0.03, [("Casablanca", 33.57, -7.59)]),
    ("BR", 0.03, [("Sao Paulo", -23.55, -46.63)]),
    ("SG", 0.02, [("Singapore", 1.35, 103.82)]),
    ("NL", 0.03, [("Amsterdam", 52.37, 4.90)]),
]
COUNTRY = {c: (w, cities) for c, w, cities in GEO}

DESKTOP = [("Windows", 0.70), ("macOS", 0.22), ("Linux", 0.08)]
MOBILE = [("Android", 0.65), ("iOS", 0.35)]
BROWSERS = {
    "Windows": [("Chrome", 0.70), ("Edge", 0.20), ("Firefox", 0.10)],
    "macOS": [("Safari", 0.55), ("Chrome", 0.40), ("Firefox", 0.05)],
    "Linux": [("Firefox", 0.55), ("Chrome", 0.45)],
    "Android": [("Chrome Mobile", 0.80), ("Samsung Internet", 0.20)],
    "iOS": [("Mobile Safari", 0.85), ("Chrome Mobile iOS", 0.15)],
}


def wchoice(rng, items):
    r = rng.random() * sum(w for _, w in items)
    for v, w in items:
        r -= w
        if r <= 0:
            return v
    return items[-1][0]


class Net:
    """Registry of synthetic autonomous systems and IP addresses."""

    def __init__(self, rng):
        self.rng = rng
        self.asns = {}  # asn -> (country, type, prefix)
        self.by_country = {}
        n = 64500  # private-use ASN range (RFC 6996) - clearly synthetic
        for ci, (c, _, _) in enumerate(GEO):
            for t, k in (("residential", 3), ("mobile", 2), ("business", 1)):
                for _ in range(k):
                    n += 1
                    self.asns[n] = (c, t, (10 + ci, len(self.asns) % 250))
                    self.by_country.setdefault((c, t), []).append(n)
        self.hosting = []
        for c in ("US", "DE", "NL", "SG", "FR", "GB"):
            for _ in range(2):
                n += 1
                self.asns[n] = (c, "hosting", (100 + len(self.hosting), n % 250))
                self.hosting.append(n)

    def asn(self, country, kind):
        return self.rng.choice(self.by_country[(country, kind)])

    def ip(self, asn):
        a, b = self.asns[asn][2]
        return f"{a}.{b}.{self.rng.randint(0, 255)}.{self.rng.randint(1, 254)}"


# (major version on day 0, days between major releases) - auto-updating browsers
RELEASES = {"Chrome": (126, 28), "Chrome Mobile": (126, 28), "Chrome Mobile iOS": (126, 28),
            "Headless Chrome": (126, 28), "Edge": (126, 28), "Firefox": (127, 28),
            "Safari": (17, 120), "Mobile Safari": (17, 120), "Samsung Internet": (25, 90)}


def browser_string(dev, rel_s):
    """Browser name + major version at time rel_s (devices update with a lag)."""
    base, every = RELEASES[dev["browser"]]
    return f"{dev['browser']} {base + int((rel_s / 86400 - dev['lag']) // every)}"


def make_device(rng, kind=None):
    kind = kind or ("mobile" if rng.random() < 0.45 else "desktop")
    os_ = wchoice(rng, MOBILE if kind == "mobile" else DESKTOP)
    return {"device_type": kind, "os": os_, "browser": wchoice(rng, BROWSERS[os_]),
            "lag": rng.uniform(-20, 10)}


def jitter(rng, lat, lon, km=8):
    d = km / 111.0
    return round(lat + rng.uniform(-d, d), 4), round(lon + rng.uniform(-d, d), 4)


def generate(users=3000, days=120, seed=42, start="2026-06-01"):
    rng = random.Random(seed)
    net = Net(rng)
    t0 = datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp()
    T = days * 86400
    rows = []

    def emit(ts, uid, ip, asn, country, city, lat, lon, dev, success, attack=None):
        dev = dict(dev, browser=browser_string(dev, ts - t0))
        rows.append({
            "timestamp": ts, "user_id": uid, "ip": ip, "asn": asn,
            "asn_type": net.asns[asn][1], "country": country, "city": city,
            "lat": lat, "lon": lon, "device_type": dev["device_type"],
            "os": dev["os"], "browser": dev["browser"], "success": int(success),
            "is_attack": int(attack is not None), "is_ato": int(attack is not None and success),
            "attack_type": attack or "",
        })

    countries = [(c, w) for c, w, _ in GEO]
    profiles = []
    for u in range(users):
        uid = f"u{u:05d}"
        home = wchoice(rng, countries)
        city = rng.choice(COUNTRY[home][1])
        home_asn = net.asn(home, "residential")
        p = {
            "uid": uid, "home": home, "city": city,
            "home_asn": home_asn, "home_ips": [net.ip(home_asn)],
            "mobile_asn": net.asn(home, "mobile"),
            "work_asn": net.asn(home, "business") if rng.random() < 0.35 else None,
            "devices": [make_device(rng) for _ in range(rng.choice([1, 1, 2, 2, 3]))],
            "rate": rng.lognormvariate(-0.2, 0.7),         # logins per day
            "hour_mu": rng.gauss(14, 3), "hour_sd": rng.uniform(1.5, 4),
            "vpn": rng.random() < 0.05,
            "shared": rng.random() < 0.15,   # sometimes uses lab / shared computers
        }
        p["work_ip"] = net.ip(p["work_asn"]) if p["work_asn"] else None
        trip = None
        if rng.random() < 0.25:
            dest = wchoice(rng, [(c, w) for c, w in countries if c != home])
            s = rng.uniform(5, days - 12) * 86400
            trip = (s, s + rng.uniform(2, 10) * 86400, dest, rng.choice(COUNTRY[dest][1]))
        p["trip"] = trip
        p["new_device_at"] = rng.uniform(10, days) * 86400 if rng.random() < 0.20 else None
        profiles.append(p)

        # ---------------- legitimate activity ----------------
        day = 0
        while day < days:
            n = _poisson(rng, p["rate"])
            for _ in range(n):
                hour = (rng.gauss(p["hour_mu"], p["hour_sd"])) % 24
                ts = t0 + day * 86400 + hour * 3600 + rng.uniform(0, 3599) / 60
                rel = ts - t0
                if p["new_device_at"] and rel > p["new_device_at"] and len(p["devices"]) < 4:
                    p["devices"].append(make_device(rng))
                    p["new_device_at"] = None
                dev = rng.choice(p["devices"])
                if p["shared"] and rng.random() < 0.05:
                    dev = make_device(rng, "desktop")
                if trip and trip[0] <= rel <= trip[1]:
                    c, (cname, la, lo) = trip[2], trip[3]
                    asn = net.asn(c, rng.choice(["residential", "mobile", "business"]))
                    ip = net.ip(asn)
                elif p["vpn"] and rng.random() < 0.15:
                    asn = rng.choice(net.hosting)
                    c = net.asns[asn][0]
                    cname, la, lo = COUNTRY[c][1][0]
                    ip = net.ip(asn)
                else:
                    c, (cname, la, lo) = home, city
                    r = rng.random()
                    if dev["device_type"] == "mobile" and r < 0.5:
                        asn, ip = p["mobile_asn"], net.ip(p["mobile_asn"])
                    elif p["work_asn"] and 8 <= hour <= 17 and r < 0.6:
                        asn, ip = p["work_asn"], p["work_ip"]
                    else:
                        if rng.random() < 0.02:  # ISP rotates the dynamic IP
                            p["home_ips"].append(net.ip(home_asn))
                        asn, ip = home_asn, p["home_ips"][-1]
                la, lo = jitter(rng, la, lo)
                if rng.random() < 0.04:  # password typo before success
                    emit(ts - rng.uniform(10, 120), uid, ip, asn, c, cname, la, lo, dev, False)
                emit(ts, uid, ip, asn, c, cname, la, lo, dev, True)
            day += 1

    # ---------------- attacks ----------------
    def attacker_device():
        if rng.random() < 0.5:  # spoofed "most common" fingerprint
            return {"device_type": "desktop", "os": "Windows", "browser": "Chrome", "lag": 0}
        if rng.random() < 0.5:
            return {"device_type": "desktop", "os": "Linux", "lag": 0,
                    "browser": rng.choice(["Chrome", "Firefox", "Headless Chrome"])}
        return make_device(rng)

    compromised = set()

    # (a) credential stuffing campaigns
    for _ in range(max(1, days // 8)):
        start_ts = t0 + rng.uniform(1, days - 1) * 86400
        bots = []
        for _ in range(rng.randint(25, 50)):
            if rng.random() < 0.6:
                asn = rng.choice(net.hosting)
            else:
                asn = net.asn(rng.choice(GEO)[0], "residential")  # residential proxy
            bots.append((asn, net.ip(asn), attacker_device()))
        targets = rng.sample(profiles, min(len(profiles), rng.randint(300, 700)))
        for i, p in enumerate(targets):
            asn, ip, dev = bots[i % len(bots)]
            c = net.asns[asn][0]
            cname, la, lo = rng.choice(COUNTRY[c][1])
            ts = start_ts + rng.uniform(0, 3 * 3600)
            ok = rng.random() < 0.03
            emit(ts, p["uid"], ip, asn, c, cname, la, lo, dev, ok, "stuffing")
            if ok:
                compromised.add(p["uid"])
                for _ in range(rng.randint(0, 3)):  # later abuse of the account
                    asn2, ip2, _ = rng.choice(bots)
                    c2 = net.asns[asn2][0]
                    cn2, la2, lo2 = rng.choice(COUNTRY[c2][1])
                    emit(ts + rng.uniform(1, 72) * 3600, p["uid"], ip2, asn2, c2, cn2, la2, lo2, dev, True, "stuffing")

    pool = [p for p in profiles if p["uid"] not in compromised]
    victims = rng.sample(pool, min(len(pool), int(0.06 * users)))
    n_ph = int(len(victims) * 0.6)
    # (b) phishing -> remote takeover
    for p in victims[:n_ph]:
        c = wchoice(rng, [(x, w) for x, w in countries if x != p["home"]])
        asn = net.asn(c, rng.choice(["residential", "mobile"]))
        dev = attacker_device()
        ts = t0 + rng.uniform(2, days - 1) * 86400
        for k in range(rng.randint(1, 4)):
            cname, la, lo = rng.choice(COUNTRY[c][1])
            emit(ts + k * rng.uniform(2, 48) * 3600, p["uid"], net.ip(asn), asn, c, cname,
                 *jitter(rng, la, lo), dev, True, "phishing")
    # (c) targeted local takeover (same country, same ISP type, common device)
    for p in victims[n_ph:]:
        c = p["home"]
        asn = net.asn(c, rng.choice(["residential", "mobile"]))
        os_ = rng.choice([d["os"] for d in p["devices"]]) if rng.random() < 0.5 else "Windows"
        dev = {"device_type": "mobile" if os_ in ("Android", "iOS") else "desktop",
               "os": os_, "browser": BROWSERS[os_][0][0], "lag": rng.uniform(-10, 5)}
        ts = t0 + rng.uniform(2, days - 1) * 86400
        for k in range(rng.randint(1, 4)):
            hour_shift = rng.gauss(p["hour_mu"], 2) % 24
            day_ts = ts + k * 86400 * rng.uniform(0.5, 3)
            day_ts = day_ts - (day_ts % 86400) + hour_shift * 3600
            cname, la, lo = rng.choice(COUNTRY[c][1])
            emit(day_ts, p["uid"], net.ip(asn), asn, c, cname, *jitter(rng, la, lo), dev, True, "targeted")

    df = pd.DataFrame(rows)
    df = df[(df.timestamp >= t0) & (df.timestamp < t0 + T)]
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)
    df.insert(0, "event_id", [f"e{i:08d}" for i in range(len(df))])
    return df


def _poisson(rng, lam):
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--users", type=int, default=3000)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="data/raw/logins.csv.gz")
    a = ap.parse_args()
    from rba.io_utils import write_csv
    df = generate(a.users, a.days, a.seed)
    write_csv(df, a.out)
    print(f"wrote {len(df):,} login attempts ({df.is_ato.sum()} account-takeover logins) -> {a.out}")


if __name__ == "__main__":
    main()
