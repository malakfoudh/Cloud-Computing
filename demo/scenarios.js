window.SCENARIOS = [
 {
  "name": "Habitual login",
  "expect": "ALLOW",
  "story": "Known user, usual IP, device and place.",
  "body": {
   "user_id": "u02941",
   "ip": "24.84.215.138",
   "asn": "64585",
   "country": "NL",
   "device_type": "desktop",
   "os": "Windows",
   "browser": "Chrome 127",
   "lat": 52.4201,
   "lon": 4.9482
  }
 },
 {
  "name": "Same user, new network",
  "expect": "ALLOW or STEP_UP",
  "story": "Same device and city, but a different ISP / IP (e.g. a cafe).",
  "body": {
   "user_id": "u02941",
   "ip": "10.3.77.201",
   "asn": "64502",
   "country": "NL",
   "device_type": "desktop",
   "os": "Windows",
   "browser": "Chrome 127",
   "lat": 52.4201,
   "lon": 4.9482
  }
 },
 {
  "name": "Travelling user",
  "expect": "STEP_UP",
  "story": "Known device, but a new country. Zero trust: verify, don't block.",
  "body": {
   "user_id": "u02485",
   "ip": "10.9.44.12",
   "asn": "64530",
   "country": "AE",
   "device_type": "mobile",
   "os": "Android",
   "browser": "Samsung Internet 25",
   "lat": 25.2,
   "lon": 55.27,
   "note_time_shift_h": 9
  }
 },
 {
  "name": "Account takeover",
  "expect": "BLOCK",
  "story": "Stolen password used from a datacenter IP with a headless browser.",
  "body": {
   "user_id": "u01187",
   "ip": "100.17.200.31",
   "asn": "64600",
   "country": "US",
   "device_type": "desktop",
   "os": "Linux",
   "browser": "Headless Chrome 131",
   "lat": 40.71,
   "lon": -74.01
  },
  "failed_before": 3
 }
];
