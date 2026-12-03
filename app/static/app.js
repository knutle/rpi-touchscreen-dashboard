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
    $("time").textContent = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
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
    btn.addEventListener("click", () => showConfirm(btn.dataset.action));
  });
  $("cancel").addEventListener("click", hideConfirm);
  $("ok").addEventListener("click", runAction);
  document.addEventListener("contextmenu", (e) => e.preventDefault());

  tick();
  refreshStatus();
  setInterval(tick, 1000);
  setInterval(refreshStatus, STATUS_INTERVAL_MS);
})();
