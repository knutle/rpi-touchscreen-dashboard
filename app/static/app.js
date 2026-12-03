(function () {
  "use strict";

  const STATUS_INTERVAL_MS = 5000;
  const CONFIRM_TIMEOUT_MS = 10000;
  const LABELS = {
    restart: { ask: "Restart?", busy: "Restarting…" },
    shutdown: { ask: "Shut down?", busy: "Shutting down…" },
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
    } catch (e) {
      // Server may be briefly unavailable (e.g. during update); keep last values.
    }
  }

  function showConfirm(action) {
    pendingAction = action;
    $("confirm-text").textContent = LABELS[action].ask;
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
    $("busy-text").textContent = LABELS[action].busy;
    $("busy").hidden = false;
    try {
      const res = await fetch(`/api/${action}`, {
        method: "POST",
        headers: { "X-Requested-With": "rpi-dashboard" },
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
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

  const pages = Array.from(document.querySelectorAll("#pm-pages .page"));
  let pageIndex = 0;

  function showPage(i) {
    pageIndex = Math.min(pages.length - 1, Math.max(0, i));
    pages.forEach((p, n) => { p.hidden = n !== pageIndex; });
    $("pm-page").textContent = `${pageIndex + 1}/${pages.length}`;
    $("pm-prev").disabled = pageIndex === 0;
    $("pm-next").disabled = pageIndex === pages.length - 1;
  }

  $("pm-prev").addEventListener("click", () => showPage(pageIndex - 1));
  $("pm-next").addEventListener("click", () => showPage(pageIndex + 1));

  // Horizontal swipe on the page area also flips pages.
  let swipeX = null;
  $("pm-pages").addEventListener("pointerdown", (e) => { swipeX = e.clientX; });
  $("pm-pages").addEventListener("pointerup", (e) => {
    if (swipeX === null) return;
    const dx = e.clientX - swipeX;
    swipeX = null;
    if (Math.abs(dx) >= 50) showPage(pageIndex + (dx < 0 ? 1 : -1));
  });
  $("pm-pages").addEventListener("pointercancel", () => { swipeX = null; });

  function showPanel() {
    pmMessage("");
    showPage(0);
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

  tick();
  refreshStatus();
  refreshPironman();
  setInterval(tick, 1000);
  setInterval(refreshStatus, STATUS_INTERVAL_MS);
  setInterval(() => { if (!$("pm").hidden) refreshPironman(); }, STATUS_INTERVAL_MS);
})();
