// Login demo site: captures location, browser and system on the device, sends them with the password,
// and shows what the risk engine decided and why. The server adds time, IP, network and country itself.
(() => {
  const $ = id => document.getElementById(id);
  const COLORS = {ALLOW: "var(--allow)", STEP_UP: "var(--step)", BLOCK: "var(--block)"};
  const REASONS = {
    new_user: "First sign-in of this account: there is no behaviour history yet, so we ask for a second factor.",
    impossible_travel: "Impossible travel: this location is too far from your last sign-in for the time that has passed.",
    new_country: "New country: you have not signed in from this country before.",
    account_locked: "Too many wrong passwords: the account is locked for a few minutes.",
    new_device: "New device: this browser or operating system has never been used on this account.",
    new_asn: "New network provider: this network has not been seen for this account.",
    ip_fanout: "Many different accounts signed in from this IP address in the last hour.",
    failed_attempts: "Wrong passwords were entered shortly before this sign-in.",
    high_risk: "The overall behaviour score is high for this account.",
  };

  // ---------------------------------------------------------------- small helpers (text only, never innerHTML)
  function el(tag, props, text) {
    const e = document.createElement(tag);
    Object.assign(e, props || {});
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function fillTable(table, rows) {
    table.replaceChildren(...rows.map(([k, v, cls]) => {
      const tr = el("tr");
      tr.append(el("td", {className: "k"}, k), el("td", {className: cls || "v"}, v === null || v === undefined ? "—" : String(v)));
      return tr;
    }));
  }
  async function post(path, body) {
    try {
      const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"},
                                   body: JSON.stringify(body), cache: "no-store"});
      return {status: r.status, data: await r.json().catch(() => ({}))};
    } catch (e) {
      return {status: 0, data: {error: "cannot reach the server"}};
    }
  }
  function say(id, text, cls) { const m = $(id); m.textContent = text; m.className = "msg " + (cls || ""); }

  // ---------------------------------------------------------------- what the device tells us
  const client = {lat: null, lon: null, geo_source: "none", browser: "unknown", os: "unknown", device_type: "desktop"};

  function detectSystem() {
    const ua = navigator.userAgent || "", uad = navigator.userAgentData;
    let browser = "", os = "", mobile = /Mobi|iPhone|iPod/.test(ua);
    if (uad && uad.brands && uad.brands.length) {
      const real = uad.brands.filter(b => !/not.?a.?brand/i.test(b.brand));
      const pick = real.find(b => !/^chromium$/i.test(b.brand)) || real[0];
      if (pick) browser = pick.brand.replace(/^Google /, "").replace(/^Microsoft /, "") + " " + pick.version;
      os = uad.platform || "";
      mobile = !!uad.mobile;
    }
    if (!browser) {
      for (const [re, name] of [[/Edg\/(\d+)/, "Edge"], [/OPR\/(\d+)/, "Opera"], [/(?:Firefox|FxiOS)\/(\d+)/, "Firefox"],
                                [/(?:Chrome|CriOS)\/(\d+)/, "Chrome"], [/Version\/(\d+).*Safari/, "Safari"]]) {
        const m = ua.match(re);
        if (m) { browser = name + " " + m[1]; break; }  // order matters: Edge and Opera also say "Chrome"
      }
    }
    if (!os) {
      os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad|iPod/.test(ua) ? "iOS" :
           /Mac OS X|Macintosh/.test(ua) ? "macOS" : /CrOS/.test(ua) ? "Chrome OS" : /Linux/.test(ua) ? "Linux" : "";
    }
    const tablet = /iPad|Tablet/.test(ua) || (/Android/.test(ua) && !/Mobile/.test(ua)) ||
                   (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    client.browser = browser || "unknown";
    client.os = os || "unknown";
    client.device_type = tablet ? "tablet" : mobile ? "mobile" : "desktop";
  }

  function showSent() {
    fillTable($("sent"), [
      ["latitude", client.lat === null ? "not shared" : client.lat.toFixed(4)],
      ["longitude", client.lon === null ? "not shared" : client.lon.toFixed(4)],
      ["location source", client.geo_source],
      ["browser", client.browser], ["system", client.os], ["device type", client.device_type]]);
  }

  function locate() {
    const status = $("geo-status");
    if (!navigator.geolocation || !window.isSecureContext) {
      status.textContent = "Location unavailable here (it needs HTTPS): the server will use the approximate location of your network.";
      return;
    }
    status.textContent = "Asking the browser for your location…";
    navigator.geolocation.getCurrentPosition(pos => {
      client.lat = pos.coords.latitude; client.lon = pos.coords.longitude; client.geo_source = "browser";
      status.textContent = "Location permission granted: precise position from your device (±" + Math.round(pos.coords.accuracy) + " m).";
      showSent();
    }, err => {
      status.textContent = (err && err.code === 1 ? "Location permission denied" : "Location not available") +
        ": the server will use the approximate location of your network.";
    }, {enableHighAccuracy: false, timeout: 15000, maximumAge: 60000});
  }

  // ---------------------------------------------------------------- tabs and forms
  function tab(name) {
    $("form-signup").classList.toggle("hidden", name !== "signup");
    $("form-login").classList.toggle("hidden", name !== "login");
    $("tab-signup").classList.toggle("active", name === "signup");
    $("tab-login").classList.toggle("active", name === "login");
    $("tab-signup").setAttribute("aria-selected", name === "signup");
    $("tab-login").setAttribute("aria-selected", name === "login");
  }
  $("tab-signup").onclick = () => tab("signup");
  $("tab-login").onclick = () => tab("login");

  $("form-signup").onsubmit = async ev => {
    ev.preventDefault();
    say("su-msg", "Creating the account…");
    const username = $("su-user").value.trim();
    const {status, data} = await post("/site/signup", {username, email: $("su-email").value.trim(), password: $("su-pass").value});
    if (status === 201) {
      say("su-msg", "Account '" + data.username + "' created. Now log in: the first login of a new account asks for a second factor.", "ok");
      $("su-pass").value = ""; $("su-email").value = ""; $("li-user").value = data.username; $("li-pass").value = "";
      tab("login"); say("li-msg", "Account '" + data.username + "' created. Enter your password to log in.", "ok");
      $("li-pass").focus();
    } else say("su-msg", data.error || "sign-up failed", "err");
  };

  let timer = null;
  $("form-login").onsubmit = async ev => {
    ev.preventDefault();
    const btn = $("li-btn");
    btn.disabled = true; say("li-msg", "Checking…");
    const body = {username: $("li-user").value.trim(), password: $("li-pass").value,
                  client: {lat: client.lat, lon: client.lon, geo_source: client.geo_source, browser: client.browser,
                           os: client.os, device_type: client.device_type}};
    const {status, data} = await post("/site/login", body);
    btn.disabled = false; $("li-pass").value = "";
    clearInterval(timer); $("lock").textContent = "";
    if (status === 401) {
      if (data.locked) { say("li-msg", "Too many wrong passwords: account locked.", "err"); lockScreen(data.retry_after_s); }
      else say("li-msg", data.error || "wrong username or password", "err");
    } else if (status === 423) {
      say("li-msg", "Account locked.", "err");
      showResult(data); lockScreen(data.retry_after_s);
    } else if (status === 200) {
      say("li-msg", "Password correct. Risk evaluated.", "ok");
      showResult(data);
    } else if (status === 503) {
      say("li-msg", "Password correct, but a second factor is needed. " + (data.error || "The code could not be e-mailed."), "err");
      showResult(data);
    } else say("li-msg", data.error || "login failed", "err");
  };

  function lockScreen(seconds) {
    $("mfa").replaceChildren();  // an older code box must not stay on screen while the account is locked
    setDecision("BLOCK");
    $("meterbar").style.width = "100%"; $("meterbar").style.background = COLORS.BLOCK;
    $("riskline").textContent = "Account locked";
    $("reasons").replaceChildren(el("li", {}, REASONS.account_locked));
    let left = Math.max(0, Math.round(seconds || 0));
    const tick = () => {
      $("lock").textContent = left > 0 ? "Try again in " + Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0")
                                       : "The lock has ended: you can try again.";
      if (left-- <= 0) clearInterval(timer);
    };
    clearInterval(timer); tick(); timer = setInterval(tick, 1000);
  }

  // ---------------------------------------------------------------- result panel
  function setDecision(d) {
    const e = $("decision");
    e.textContent = d.replace("_", "-");
    e.className = "decision " + d;
    void e.offsetWidth;  // restart the entrance animation on every new decision
    e.classList.add("pop");
  }

  function showResult(r) {
    $("mfa").replaceChildren();
    if (r.decision) setDecision(r.decision);
    const risk = typeof r.risk === "number" ? r.risk : 100;
    $("meterbar").style.width = Math.max(0, Math.min(100, risk)) + "%";
    $("meterbar").style.background = COLORS[r.decision] || COLORS.BLOCK;
    const th = r.thresholds || {};
    $("riskline").textContent = "Risk " + risk + "/100" + (r.score != null ? " · score " + r.score : "") +
      (th.step_up !== undefined ? " · step-up ≥ " + th.step_up + ", block ≥ " + th.block : "") +
      (r.history_logins !== undefined && r.history_logins !== null ? " · " + r.history_logins + " past logins" : "");
    $("reasons").replaceChildren(...(r.reasons || []).map(c => el("li", {}, REASONS[c] || c.replace(/_/g, " "))));
    if (!(r.reasons || []).length && r.decision === "ALLOW")
      $("reasons").append(el("li", {}, "Everything matches this account's usual behaviour."));

    const c = r.context || {};
    fillTable($("srv"), [
      ["server time (UTC)", c.server_time], ["IP address", c.ip], ["network (ASN)", c.asn], ["country", c.country],
      ["city", c.city], ["latitude", c.lat === null ? null : c.lat], ["longitude", c.lon === null ? null : c.lon],
      ["location source", c.geo_source], ["browser", c.browser], ["system", c.os], ["device type", c.device_type]]);
    $("perf").textContent = r.server_ms !== undefined ? "Server compute " + r.server_ms + " ms" +
      (r.served_by ? " · answered by " + r.served_by + " in " + r.zone : "") : "";

    const f = (r.signals && r.signals.features) || {};
    const maxAbs = Math.max(1, ...Object.values(f).map(Math.abs));
    $("feat").replaceChildren(...Object.entries(f).map(([k, v]) => {
      const tr = el("tr"), td = el("td"), bar = el("span", {className: "bar"});
      bar.style.width = (50 * Math.abs(v) / maxAbs) + "px"; bar.style.background = v > 0 ? "var(--block)" : "var(--allow)";
      td.append(bar);
      tr.append(el("td", {}, k), td, el("td", {className: "num"}, Number(v).toFixed(2)));
      return tr;
    }));
    const x = (r.signals && r.signals.context) || {};
    fillTable($("ctx"), [["Impossible travel", x.impossible_travel], ["Travel speed (km/h)", x.speed_kmh],
                         ["Accounts from this IP (1h)", x.ip_fanout], ["Recent failed passwords", x.failed_attempts]]);

    if (r.decision === "STEP_UP" && r.email_hint) stepUp(r);
    else if (r.decision === "STEP_UP" && r.error)
      $("mfa").append(el("div", {className: "msg err"}, "A second factor is needed. " + r.error));
    else if (r.decision === "ALLOW") $("mfa").append(el("div", {className: "msg ok"}, "Access granted."));
  }

  function stepUp(r) {
    const box = el("div", {className: "mail"});
    box.append(el("div", {}, "We emailed a 6-digit code to " + r.email_hint),
               el("div", {className: "muted"}, "Valid for " + Math.round((r.mfa_expires_s || 300) / 60) + " minutes, 5 tries. Check your inbox and spam folder."));
    const row = el("div", {className: "mfa-row"});
    const input = el("input", {placeholder: "6-digit code", inputMode: "numeric", maxLength: 6, autocomplete: "one-time-code"});
    const btn = el("button", {type: "button"}, "Verify");
    const msg = el("div", {className: "msg"});
    row.append(input, btn);
    box.append(row, msg);
    btn.onclick = async () => {
      btn.disabled = true;
      const {status, data} = await post("/site/mfa", {username: r.username, event_id: r.event_id, code: input.value.trim()});
      if (status === 200) {
        setDecision("ALLOW"); $("meterbar").style.background = COLORS.ALLOW;
        row.remove();
        msg.textContent = "Second factor verified: access granted." + (data.learned ? " This sign-in is now part of your profile." : "");
        msg.className = "msg ok";
      } else {
        msg.textContent = data.error || "verification failed"; msg.className = "msg err";
        btn.disabled = [410, 429, 409].includes(status);
        if (btn.disabled) input.disabled = true;
      }
    };
    $("mfa").replaceChildren(box);
  }

  detectSystem(); showSent(); locate();
})();
