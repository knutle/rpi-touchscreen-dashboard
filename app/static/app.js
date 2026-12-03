(function () {
  "use strict";

  const STATUS_INTERVAL_MS = 5000;
  const CONFIRM_TIMEOUT_MS = 10000;
  // `transient` actions come back: the busy overlay is cleared once the request finishes.
  const ACTIONS = {
    restart: { ask: "Restart?", busy: "Restarting…", path: "/api/restart" },
    shutdown: { ask: "Shut down?", busy: "Shutting down…", path: "/api/shutdown" },
    "ap-hostapd": {
      ask: "Restart Wi-Fi AP?", busy: "Restarting AP…",
      path: "/api/raspap/restart/hostapd", transient: true,
    },
    "ap-dnsmasq": {
      ask: "Restart DHCP/DNS?", busy: "Restarting DHCP…",
      path: "/api/raspap/restart/dnsmasq", transient: true,
    },
  };

  const $ = (id) => document.getElementById(id);
  const pad = (n) => String(n).padStart(2, "0");

  let uptimeBase = null;
  let uptimeFetchedAt = 0;
  let pendingAction = null;
  let confirmTimer = null;
  let showSeconds = readSetting("showSeconds", true);

  // Settings live in the kiosk browser profile, so they survive reboots.
  function readSetting(key, fallback) {
    try {
      const v = localStorage.getItem(key);
      return v === null ? fallback : JSON.parse(v);
    } catch (e) {
      return fallback;
    }
  }

  function writeSetting(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch (e) {
      // Storage unavailable (e.g. private mode); setting lasts until reload.
    }
  }

  function formatUptime(total) {
    const d = Math.floor(total / 86400);
    const h = Math.floor((total % 86400) / 3600);
    const m = Math.floor((total % 3600) / 60);
    if (d) return `${d}d ${h}h ${m}m`;
    if (h) return `${h}h ${m}m`;
    return `${m}m`;
  }

  function tick() {
    const now = new Date();
    let time = `${pad(now.getHours())}:${pad(now.getMinutes())}`;
    if (showSeconds) time += `:${pad(now.getSeconds())}`;
    $("time").textContent = time;
    $("date").textContent = now.toLocaleDateString(undefined, {
      weekday: "long", day: "numeric", month: "long", year: "numeric",
    });
    if (uptimeBase !== null) {
      const elapsed = Math.floor((Date.now() - uptimeFetchedAt) / 1000);
      $("uptime").textContent = formatUptime(uptimeBase + elapsed);
    }
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      uptimeBase = data.uptime_seconds;
      uptimeFetchedAt = Date.now();
      $("host").textContent = data.hostname;
      renderApSummary(data.raspap);
    } catch (e) {
      // Server may be briefly unavailable (e.g. during update); keep last values.
    }
  }

  function showConfirm(action) {
    pendingAction = action;
    $("confirm-text").textContent = ACTIONS[action].ask;
    $("confirm").hidden = false;
    clearTimeout(confirmTimer);
    confirmTimer = setTimeout(hideConfirm, CONFIRM_TIMEOUT_MS);
  }

  function hideConfirm() {
    pendingAction = null;
    clearTimeout(confirmTimer);
    $("confirm").hidden = true;
  }

  async function runAction() {
    const action = pendingAction;
    hideConfirm();
    if (!action) return;
    const spec = ACTIONS[action];
    $("busy-text").textContent = spec.busy;
    $("busy").hidden = false;
    try {
      const res = await fetch(spec.path, {
        method: "POST",
        headers: { "X-Requested-With": "rpi-dashboard" },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      if (spec.transient) {
        $("busy").hidden = true;
        if (spec.done) spec.done();
      }
    } catch (e) {
      $("busy-text").textContent = `Failed: ${e.message}`;
      setTimeout(() => { $("busy").hidden = true; }, 3000);
    }
  }

  document.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      hideSysPanel();
      showConfirm(btn.dataset.action);
    });
  });
  $("cancel").addEventListener("click", hideConfirm);
  $("ok").addEventListener("click", runAction);
  document.addEventListener("contextmenu", (e) => e.preventDefault());

  // Paged panel body: ◀ ▶ buttons, page counter and horizontal swipe. Call refresh() after
  // adding or removing .page elements.
  function makePager(container, prev, next, counter) {
    let pages = [];
    let index = 0;
    function show(i) {
      index = Math.min(pages.length - 1, Math.max(0, i));
      pages.forEach((p, n) => { p.hidden = n !== index; });
      counter.textContent = `${index + 1}/${pages.length}`;
      prev.disabled = index === 0;
      next.disabled = index === pages.length - 1;
    }
    function refresh() {
      pages = Array.from(container.querySelectorAll(".page"));
      show(index);
    }
    prev.addEventListener("click", () => show(index - 1));
    next.addEventListener("click", () => show(index + 1));
    let swipeX = null;
    container.addEventListener("pointerdown", (e) => { swipeX = e.clientX; });
    container.addEventListener("pointerup", (e) => {
      if (swipeX === null) return;
      const dx = e.clientX - swipeX;
      swipeX = null;
      if (Math.abs(dx) >= 50) show(index + (dx < 0 ? 1 : -1));
    });
    container.addEventListener("pointercancel", () => { swipeX = null; });
    refresh();
    return { show, refresh };
  }

  // --- Pironman control panel ---------------------------------------------
  const PANEL_IDLE_MS = 30000;
  const STEP_LIMITS = { rgb_blink_speed: [0, 100], fan_temp: [30, 80] };
  let pm = null;
  let panelTimer = null;

  function pmMessage(text, isError) {
    $("pm-msg").textContent = text || "";
    $("pm-msg").classList.toggle("error", !!isError);
  }

  function renderPironman(state) {
    pm = state;
    $("pm-open").hidden = !state.installed;
    if (!state.installed) {
      hidePanel();
      return;
    }
    const pill = $("pm-state");
    pill.textContent = state.service;
    pill.className = `pill ${state.service}`;
    document.querySelectorAll("[data-toggle]").forEach((btn) => {
      const on = !!state[btn.dataset.toggle];
      btn.textContent = on ? "On" : "Off";
      btn.classList.toggle("on", on);
    });
    $("pm-style").textContent = (state.rgb_style || "–").replace(/_/g, " ");
    $("pm-speed").textContent = state.rgb_blink_speed ?? "–";
    $("pm-fan").textContent = state.fan_temp == null ? "–" : `${state.fan_temp}°C`;
    const color = (state.rgb_color || "").toLowerCase();
    document.querySelectorAll(".swatch").forEach((s) => {
      s.classList.toggle("selected", s.dataset.color === color);
    });
  }

  async function refreshPironman() {
    try {
      const res = await fetch("/api/pironman", { cache: "no-store" });
      if (res.ok) renderPironman(await res.json());
    } catch (e) {
      // Leave the current state; next poll will retry.
    }
  }

  async function pmPost(path, body, busyText) {
    $("pm").classList.add("busy");
    pmMessage(busyText);
    try {
      const res = await fetch(`/api/pironman/${path}`, {
        method: "POST",
        headers: { "X-Requested-With": "rpi-dashboard", "Content-Type": "application/json" },
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      renderPironman(data);
      pmMessage("Saved");
    } catch (e) {
      pmMessage(`Failed: ${e.message}`, true);
      refreshPironman();
    } finally {
      $("pm").classList.remove("busy");
      armPanelTimer();
    }
  }

  function pmSet(key, value) {
    return pmPost("set", { key, value }, "Applying…");
  }

  function armPanelTimer() {
    clearTimeout(panelTimer);
    panelTimer = setTimeout(hidePanel, PANEL_IDLE_MS);
  }

  const pmPager = makePager($("pm-pages"), $("pm-prev"), $("pm-next"), $("pm-page"));

  function showPanel() {
    pmMessage("");
    pmPager.show(0);
    $("pm").hidden = false;
    armPanelTimer();
    refreshPironman();
  }

  function hidePanel() {
    clearTimeout(panelTimer);
    $("pm").hidden = true;
  }

  $("pm-open").addEventListener("click", showPanel);
  $("pm-close").addEventListener("click", hidePanel);
  $("pm").addEventListener("pointerdown", armPanelTimer);

  document.querySelectorAll("[data-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (pm) pmSet(btn.dataset.toggle, !pm[btn.dataset.toggle]);
    });
  });

  function cycleStyle(dir) {
    if (!pm || !pm.rgb_styles) return;
    const styles = pm.rgb_styles;
    const i = Math.max(0, styles.indexOf(pm.rgb_style));
    pmSet("rgb_style", styles[(i + dir + styles.length) % styles.length]);
  }
  $("pm-style-prev").addEventListener("click", () => cycleStyle(-1));
  $("pm-style-next").addEventListener("click", () => cycleStyle(1));

  document.querySelectorAll(".swatch").forEach((s) => {
    s.addEventListener("click", () => pmSet("rgb_color", s.dataset.color));
  });

  document.querySelectorAll("[data-step]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.step;
      if (!pm || pm[key] == null) return;
      const [lo, hi] = STEP_LIMITS[key];
      const next = Math.min(hi, Math.max(lo, pm[key] + Number(btn.dataset.delta)));
      if (next !== pm[key]) pmSet(key, next);
    });
  });

  $("pm-restart").addEventListener("click", () => pmPost("restart", null, "Restarting service…"));

  // --- System menu -----------------------------------------------------------
  let sysTimer = null;

  function showSysPanel() {
    $("sys").hidden = false;
    armSysTimer();
  }

  function hideSysPanel() {
    clearTimeout(sysTimer);
    $("sys").hidden = true;
  }

  function armSysTimer() {
    clearTimeout(sysTimer);
    sysTimer = setTimeout(hideSysPanel, PANEL_IDLE_MS);
  }

  $("sys-open").addEventListener("click", showSysPanel);
  $("sys-close").addEventListener("click", hideSysPanel);
  $("sys").addEventListener("pointerdown", armSysTimer);
  $("reload").addEventListener("click", () => window.location.reload());

  function renderSecondsToggle() {
    $("sec-toggle").textContent = showSeconds ? "On" : "Off";
    $("sec-toggle").classList.toggle("on", showSeconds);
  }
  $("sec-toggle").addEventListener("click", () => {
    showSeconds = !showSeconds;
    writeSetting("showSeconds", showSeconds);
    renderSecondsToggle();
    tick();
  });
  renderSecondsToggle();

  // --- RaspAP access point -------------------------------------------------
  const CLIENTS_PER_PAGE = 4;
  let apTimer = null;
  let qrTimer = null;
  const apPager = makePager($("ap-pages"), $("ap-prev"), $("ap-next"), $("ap-page"));

  function plural(n, word) {
    return `${n} ${word}${n === 1 ? "" : "s"}`;
  }

  function renderApSummary(ap) {
    $("ap-open").hidden = !ap;
    $("ap-line").hidden = !ap;
    if (!ap) {
      hideApPanel();
      return;
    }
    $("ap-ssid").textContent = ap.ssid || "Wi-Fi AP";
    $("ap-clients").textContent = ap.clients == null ? "? clients" : plural(ap.clients, "client");
  }

  function apMessage(text, isError) {
    $("ap-msg").textContent = text || "";
    $("ap-msg").classList.toggle("error", !!isError);
  }

  function setStatus(id, text, cls) {
    $(id).textContent = text;
    $(id).className = `kv-value ${cls || ""}`;
  }

  function formatSignal(dbm) {
    return dbm == null ? "" : `${dbm} dBm`;
  }

  function clientRow(c) {
    const row = document.createElement("div");
    row.className = "row client";
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = c.hostname || c.mac;
    const signal = document.createElement("span");
    signal.className = "signal";
    signal.textContent = formatSignal(c.signal_dbm);
    const sub = document.createElement("span");
    sub.className = "sub";
    const parts = [c.ip || c.mac];
    if (c.connected_seconds != null) parts.push(`connected ${formatUptime(c.connected_seconds)}`);
    sub.textContent = parts.join(" · ");
    row.append(name, signal, sub);
    return row;
  }

  function renderClientPages(stations, count) {
    const holder = $("ap-client-pages");
    holder.replaceChildren();
    const chunks = [];
    for (let i = 0; i < stations.length; i += CLIENTS_PER_PAGE) {
      chunks.push(stations.slice(i, i + CLIENTS_PER_PAGE));
    }
    if (!chunks.length) chunks.push([]);
    chunks.forEach((chunk) => {
      const page = document.createElement("section");
      page.className = "page";
      page.hidden = true;
      if (!chunk.length) {
        const empty = document.createElement("div");
        empty.className = "row empty";
        empty.textContent = count == null ? "Client list unavailable" : "No clients connected";
        page.append(empty);
      }
      chunk.forEach((c) => page.append(clientRow(c)));
      holder.append(page);
    });
    apPager.refresh();
  }

  function renderAp(ap) {
    if (!ap.installed) {
      renderApSummary(null);
      return;
    }
    renderApSummary({ ssid: ap.ssid, clients: ap.clients });
    const pill = $("ap-state");
    pill.textContent = ap.hostapd;
    pill.className = `pill ${ap.hostapd}`;
    setStatus("ap-f-ssid", ap.ssid || "–");
    setStatus("ap-f-channel", ap.channel == null ? "–"
      : [ap.channel, ap.band].filter(Boolean).join(" · "));
    setStatus("ap-f-ip", ap.ap_ip || "–");
    const up = ap.uplink || {};
    setStatus("ap-f-uplink", up.interface ? `${up.ip || "no IP"} (${up.interface})` : "none",
      up.interface ? "" : "bad");
    setStatus("ap-f-online", up.online ? "Online" : "Offline", up.online ? "ok" : "bad");
    $("ap-qr-open").hidden = !ap.qr_available;
    renderClientPages(ap.stations || [], ap.clients);
  }

  async function refreshAp() {
    try {
      const res = await fetch("/api/raspap", { cache: "no-store" });
      if (res.ok) renderAp(await res.json());
    } catch (e) {
      // Keep the last values; next poll will retry.
    }
  }

  function armApTimer() {
    clearTimeout(apTimer);
    apTimer = setTimeout(hideApPanel, PANEL_IDLE_MS);
  }

  function showApPanel() {
    apMessage("");
    apPager.show(0);
    $("ap").hidden = false;
    armApTimer();
    refreshAp();
  }

  function hideApPanel() {
    clearTimeout(apTimer);
    $("ap").hidden = true;
    hideQr();
  }

  function showQr() {
    // Cache-busting query: the image must reflect the current passphrase.
    $("ap-qr-img").src = `/api/raspap/qr.svg?t=${Date.now()}`;
    $("ap-qr-ssid").textContent = $("ap-f-ssid").textContent;
    $("ap-qr").hidden = false;
    clearTimeout(qrTimer);
    qrTimer = setTimeout(hideQr, PANEL_IDLE_MS);
  }

  function hideQr() {
    clearTimeout(qrTimer);
    $("ap-qr").hidden = true;
    $("ap-qr-img").removeAttribute("src");
  }

  ACTIONS["ap-hostapd"].done = ACTIONS["ap-dnsmasq"].done = () => {
    apMessage("Restarted");
    refreshAp();
  };

  $("ap-open").addEventListener("click", showApPanel);
  $("ap-close").addEventListener("click", hideApPanel);
  $("ap").addEventListener("pointerdown", armApTimer);
  $("ap-qr-open").addEventListener("click", showQr);
  $("ap-qr").addEventListener("click", hideQr);
  document.querySelectorAll("[data-ap-restart]").forEach((btn) => {
    btn.addEventListener("click", () => showConfirm(`ap-${btn.dataset.apRestart}`));
  });

  tick();
  refreshStatus();
  refreshPironman();
  setInterval(tick, 1000);
  setInterval(refreshStatus, STATUS_INTERVAL_MS);
  setInterval(() => { if (!$("pm").hidden) refreshPironman(); }, STATUS_INTERVAL_MS);
  setInterval(() => { if (!$("ap").hidden) refreshAp(); }, STATUS_INTERVAL_MS);
})();
