/* Debloater front-end. Plain JavaScript, no frameworks, no network calls
   except to the local Python server. */

(() => {
  "use strict";

  const TOKEN = (document.querySelector('meta[name="debloater-token"]') || {}).content || "";
  const $ = (id) => document.getElementById(id);

  let state = null;
  let selection = new Set();
  let animationScale = 0.5; // chosen with the Animation speed slider
  let suSelection = new Set(); // apps the user allowed to be disabled with su if the normal disable fails
  let planInitialized = false;
  let activeSection = null;
  let searchTerm = "";
  let expanded = false;
  let currentStep = "connect";
  let adbVersion = "";
  let polling = false;
  let lastFocus = null;

  // -------------------------------------------------------------------------
  // Small helpers
  // -------------------------------------------------------------------------

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function fmtMb(value) {
    if (value == null || Number.isNaN(Number(value))) return "not measured";
    const number = Number(value);
    if (Math.abs(number) >= 1024) return `${(number / 1024).toFixed(2)} GB`;
    return `${number.toFixed(1)} MB`;
  }

  function fmtInt(value) {
    if (value == null || Number.isNaN(Number(value))) return "not measured";
    return Number(value).toLocaleString();
  }

  function fmtSeconds(value) {
    if (value == null || Number.isNaN(Number(value))) return "not measured";
    const seconds = Math.max(0, Math.round(Number(value)));
    if (seconds >= 3600) return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
    return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
  }

  function plural(count, word) {
    return `${count} ${word}${count === 1 ? "" : "s"}`;
  }

  function showBanner(text, kind = "bad") {
    const banner = $("banner");
    banner.classList.remove("hidden", "warn", "good");
    if (kind === "warn" || kind === "good") banner.classList.add(kind);
    $("bannerText").textContent = text;
  }

  function hideBanner() {
    $("banner").classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Local API
  // -------------------------------------------------------------------------

  async function api(path, options = {}) {
    const headers = Object.assign(
      { "X-Debloater-Token": TOKEN, "Accept": "application/json" },
      options.headers || {},
    );
    if (options.body) headers["Content-Type"] = "application/json";
    let response;
    try {
      response = await fetch(path, Object.assign({}, options, { headers }));
    } catch (error) {
      throw new Error("Could not reach the Debloater server. Is the terminal window still open?");
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      throw new Error((data && data.error) || `The server returned ${response.status}.`);
    }
    return data;
  }

  function post(path, body = {}) {
    return api(path, { method: "POST", body: JSON.stringify(body) });
  }

  // Which undo script fits the computer running this browser (the app is local,
  // so the browser's OS is the same machine that has ADB). Windows -> .bat,
  // everything else (Linux, macOS) -> .sh.
  function isWindowsHost() {
    const uad = navigator.userAgentData;
    const hint = (uad && uad.platform) || navigator.platform || navigator.userAgent || "";
    return /win/i.test(hint);
  }
  const ROLLBACK = isWindowsHost()
    ? { main: "rollback.bat", other: "rollback.sh", otherLabel: "Linux / macOS" }
    : { main: "rollback.sh", other: "rollback.bat", otherLabel: "Windows" };

  function applyRollbackLabels() {
    document.querySelectorAll(".rollback-name").forEach((el) => { el.textContent = ROLLBACK.main; });
    const primary = $("restartDownloadRollbackBtn");
    if (primary) primary.textContent = `Download ${ROLLBACK.main}`;
    const other = $("restartDownloadRollbackShBtn");
    if (other) other.textContent = `Download ${ROLLBACK.other} (${ROLLBACK.otherLabel})`;
    const undoBtn = $("undoDownloadBtn");
    if (undoBtn) undoBtn.textContent = `Download ${ROLLBACK.main}`;
  }

  function downloadUrl(name) {
    return `/api/download/${encodeURIComponent(name)}?token=${encodeURIComponent(TOKEN)}`;
  }

  // -------------------------------------------------------------------------
  // Progress overlay and job polling
  // -------------------------------------------------------------------------

  function showOverlay(title) {
    lastFocus = document.activeElement;
    $("overlayTitle").textContent = title;
    $("overlayMessage").textContent = "Starting…";
    $("overlayLog").textContent = "";
    $("progressBar").style.width = "0%";
    $("progressPct").textContent = "0%";
    $("overlay").classList.remove("hidden");
  }

  function hideOverlay() {
    $("overlay").classList.add("hidden");
    if (lastFocus && typeof lastFocus.focus === "function") {
      try { lastFocus.focus(); } catch (error) { /* ignore */ }
    }
  }

  function paintJob(job) {
    const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
    $("progressBar").style.width = `${progress}%`;
    $("progressPct").textContent = `${progress}%`;
    $("overlayMessage").textContent = job.message || "Working…";
    const log = $("overlayLog");
    log.textContent = (job.logs || []).join("\n");
    log.scrollTop = log.scrollHeight;
  }

  async function runJob(request, title) {
    if (polling) return null;
    polling = true;
    showOverlay(title);
    try {
      const started = await request;
      const job = started && started.job;
      if (!job || !job.id) {
        hideOverlay();
        await refreshState();
        return started;
      }
      while (true) {
        const current = await api(`/api/job/${encodeURIComponent(job.id)}`);
        paintJob(current);
        if (current.status === "done") {
          hideOverlay();
          await refreshState();
          if (current.result && current.result.state) {
            state = current.result.state;
            ensureSelection();
            renderAll();
          }
          return current.result;
        }
        if (current.status === "error") {
          hideOverlay();
          await refreshState();
          showBanner(current.error || "The operation failed.");
          return null;
        }
        await sleep(700);
      }
    } catch (error) {
      hideOverlay();
      showBanner(error.message || String(error));
      await refreshState().catch(() => {});
      return null;
    } finally {
      polling = false;
    }
  }

  // -------------------------------------------------------------------------
  // State and navigation
  // -------------------------------------------------------------------------

  async function refreshState() {
    state = await api("/api/state");
    ensureSelection();
    renderAll();
    const target = stepForPhase();
    if (target) goStep(target, false);
  }

  function stepForPhase() {
    if (!state) return "connect";
    switch (state.phase) {
      case "scanned": return "review";
      case "applied": return "apply";
      case "undone": return "apply";
      case "restarted": return "restart";
      case "reported": return "report";
      case "connected": return "connect";
      default: return "connect";
    }
  }

  function stepAllowed(step) {
    if (!state) return step === "connect";
    if (step === "connect") return true;
    if (step === "review") return !!(state.plan && state.plan.sections);
    if (step === "apply") return !!(state.apply_summary || state.undo_summary);
    if (step === "restart") return !!state.apply_summary;
    if (step === "report") return !!state.report;
    return false;
  }

  function goStep(step, scroll = true) {
    if (!stepAllowed(step)) return;
    currentStep = step;
    document.querySelectorAll(".panel").forEach((panel) => panel.classList.add("hidden"));
    const panel = $(`panel-${step}`);
    if (panel) panel.classList.remove("hidden");
    const order = ["connect", "review", "apply", "restart", "report"];
    document.querySelectorAll(".step").forEach((button) => {
      const key = button.dataset.step;
      button.classList.toggle("active", key === step);
      button.classList.toggle("done", order.indexOf(key) > -1 && order.indexOf(key) < order.indexOf(step));
      button.setAttribute("aria-current", key === step ? "step" : "false");
    });
    if (scroll) window.scrollTo({ top: 0, behavior: "smooth" });
    if (step === "review") renderReview();
    if (step === "apply") renderApply();
    if (step === "restart") renderRestart();
    if (step === "report") { renderReport(); loadAnimation(); }
  }

  // -------------------------------------------------------------------------
  // Animation speed (optional, after the report)
  // -------------------------------------------------------------------------

  function fmtScale(value) {
    return `${Number(value)}\u00d7`;
  }

  function setAnimSlider(value) {
    $("animSlider").value = String(value);
    $("animValue").textContent = fmtScale(value);
  }

  async function loadAnimation() {
    const demo = !!(state && state.demo);
    $("animApplyBtn").disabled = demo;
    if (demo) {
      $("animStatus").textContent = "Demo mode is read-only. Start Debloater without --demo to change animation speed.";
      return;
    }
    try {
      const data = await api("/api/animation-read");
      const values = Object.values(data.values || {}).filter((value) => value != null);
      const first = values.length ? Number(values[0]) : 1;
      if (Number.isFinite(first)) setAnimSlider(Math.min(2, first));
      const mixed = new Set(values).size > 1;
      $("animStatus").textContent = mixed
        ? "The three scales currently differ; applying sets them all to the same value."
        : "Keeps the phone connected. Takes effect immediately; some apps need a restart to notice.";
    } catch (error) {
      $("animStatus").textContent = `Could not read the current speed: ${error.message}`;
    }
  }

  async function applyAnimation() {
    const scale = Number($("animSlider").value);
    $("animApplyBtn").disabled = true;
    try {
      const data = await post("/api/animation", { scale });
      setAnimSlider(data.scale);
      $("animStatus").textContent = `Animation speed set to ${fmtScale(data.scale)}. Undo all changes also restores the previous values.`;
      state = await api("/api/state");
    } catch (error) {
      $("animStatus").textContent = error.message;
      showBanner(error.message);
    } finally {
      $("animApplyBtn").disabled = !!(state && state.demo);
    }
  }

  // -------------------------------------------------------------------------
  // Selection
  // -------------------------------------------------------------------------

  function allSelectableItems() {
    const items = [];
    if (!state || !state.plan) return items;
    for (const section of state.plan.sections || []) {
      for (const group of section.groups || []) {
        for (const item of group.items || []) {
          if (item.kind !== "manual") items.push(item);
        }
      }
    }
    return items;
  }

  function ensureSelection() {
    if (!state || !state.plan) {
      selection.clear();
      suSelection.clear();
      planInitialized = false;
      return;
    }
    const valid = new Set(allSelectableItems().map((item) => item.id));
    for (const id of Array.from(selection)) {
      if (!valid.has(id)) selection.delete(id);
    }
    for (const id of Array.from(suSelection)) {
      if (!valid.has(id)) suSelection.delete(id);
    }
    if (!planInitialized) {
      applyPreset("recommended", false);
      planInitialized = true;
    }
  }

  function applyPreset(name, render = true) {
    const items = allSelectableItems();
    selection = new Set();
    if (name === "minimal") {
      for (const item of items) if (Number(item.level) === 1) selection.add(item.id);
    } else if (name === "recommended") {
      for (const item of items) if (Number(item.level) === 1 || Number(item.level) === 2) selection.add(item.id);
    }
    document.querySelectorAll("[data-preset]").forEach((button) => {
      button.setAttribute("aria-pressed", button.dataset.preset === name ? "true" : "false");
    });
    if (render) updateSelectionUI();
  }

  function selectedInGroup(section, group) {
    return (group.items || [])
      .filter((item) => item.kind !== "manual")
      .filter((item) => selection.has(item.id));
  }

  function selectableInGroup(group) {
    return (group.items || []).filter((item) => item.kind !== "manual");
  }

  function updateSelectionUI() {
    const items = allSelectableItems();
    const count = items.filter((item) => selection.has(item.id)).length;
    $("selectedCount").textContent = `${plural(count, "change")} selected`;
    $("selectedHint").textContent = state && state.demo
      ? "Demo mode is read-only. Start Debloater without --demo to apply changes to a real phone."
      : count
        ? "Nothing changes until you press Apply. The undo file is written before every change."
        : "Nothing changes until you press Apply.";
    $("applyBtn").disabled = count === 0 || !!(state && state.demo);

    document.querySelectorAll("[data-select]").forEach((input) => {
      input.checked = selection.has(input.dataset.select);
    });
    document.querySelectorAll("[data-su]").forEach((input) => {
      const id = input.dataset.su;
      if (!selection.has(id)) suSelection.delete(id);
      input.disabled = !selection.has(id);
      input.checked = suSelection.has(id) && selection.has(id);
    });
    document.querySelectorAll("[data-group-select]").forEach((input) => {
      if (!state || !state.plan) return;
      const section = (state.plan.sections || []).find((entry) => entry.key === input.dataset.section);
      const group = section && (section.groups || []).find((entry) => entry.title === input.dataset.group);
      if (!group) return;
      const selectable = selectableInGroup(group);
      const checked = selectable.filter((item) => selection.has(item.id));
      input.checked = selectable.length > 0 && checked.length === selectable.length;
      input.indeterminate = checked.length > 0 && checked.length < selectable.length;
      input.disabled = selectable.length === 0;
    });
  }

  // -------------------------------------------------------------------------
  // Connect view
  // -------------------------------------------------------------------------

  function renderConnect() {
    if (!state) return;
    const demo = !!state.demo;
    const adbFound = !!state.adb_path;
    const adbPill = $("adbPill");
    adbPill.textContent = demo ? "demo" : adbFound ? "found" : "not checked";
    adbPill.className = `pill ${adbFound ? (demo ? "warn" : "good") : ""}`;

    const adbStatus = $("adbStatus");
    if (demo) {
      adbStatus.classList.remove("hidden", "bad");
      adbStatus.classList.add("warn");
      adbStatus.textContent = "Demo mode uses a sample phone. No ADB is started and nothing can be changed.";
    } else if (adbFound) {
      adbStatus.classList.remove("hidden", "bad", "warn");
      adbStatus.classList.add("good");
      $("adbMissing").open = false;
      adbStatus.textContent = `${adbVersion || "adb detected"} · ${state.adb_path}`;
    } else {
      adbStatus.classList.add("hidden");
    }

    const devices = state.devices || [];
    const list = $("deviceList");
    if (!devices.length) {
      list.innerHTML = `<p class="muted small-note">No USB devices reported yet. Run <strong>Detect ADB</strong> after connecting the phone.</p>`;
    } else {
      list.innerHTML = devices.map((device) => {
        const label = device.model || "Android phone";
        const stateText = device.state === "device" ? "ready" : device.state;
        const tail = device.serial_tail ? `ending ${device.serial_tail}` : "";
        return `<label class="device-choice ${device.selected ? "selected" : ""}">
          <input type="radio" name="phone" value="${esc(device.serial || "")}" ${device.selected ? "checked" : ""}>
          <span>
            <span class="device-name">${esc(label)}</span>
            <span class="device-sub">${esc(stateText)}${tail ? ` · ${esc(tail)}` : ""}</span>
          </span>
        </label>`;
      }).join("");
    }

    // If the backend already picked a phone, the radio is checked. When it has
    // not (for example an older state payload), pre-select the only ready phone
    // so "Use this phone" always has a serial to send.
    if (!list.querySelector('input[name="phone"]:checked')) {
      const readySerials = devices
        .filter((device) => device.state === "device" && device.serial)
        .map((device) => device.serial);
      if (readySerials.length === 1) {
        const input = Array.from(list.querySelectorAll('input[name="phone"]'))
          .find((entry) => entry.value === readySerials[0]);
        if (input) {
          input.checked = true;
          const label = input.closest(".device-choice");
          if (label) label.classList.add("selected");
        }
      }
    }

    const connected = !!state.serial;
    const devicePill = $("devicePill");
    devicePill.textContent = connected ? "connected" : devices.length ? "not selected" : "not connected";
    devicePill.className = `pill ${connected ? "good" : devices.length ? "warn" : ""}`;

    const hint = $("deviceHint");
    const ready = devices.filter((device) => device.state === "device");
    const unauthorized = devices.filter((device) => device.state !== "device");
    if (connected) {
      hint.classList.remove("hidden", "bad", "warn");
      hint.classList.add("good");
      const name = state.device && state.device.model ? ` · ${state.device.model}` : "";
      hint.textContent = demo ? "Sample phone loaded. Scan it to preview the review list." : `Phone connected${name}. Ready to scan.`;
    } else if (unauthorized.length) {
      hint.classList.remove("hidden", "good");
      hint.classList.add("warn");
      hint.textContent = "The phone is listed but not ready. Unlock it and tap Allow on the USB debugging prompt.";
    } else if (adbFound) {
      hint.classList.remove("hidden", "good", "bad");
      hint.classList.add("warn");
      hint.textContent = ready.length ? "Select your phone, then press Use this phone." : "Plug in the phone, unlock it, and enable USB debugging.";
    } else {
      hint.classList.add("hidden");
    }

    $("connectBtn").disabled = !adbFound || demo;
    $("connectBtn").textContent = demo ? "Demo phone" : devices.length ? "Use this phone" : "Find my phone";
    $("detectBtn").disabled = demo;
    $("scanBtn").disabled = !connected;
    $("scanBtn").textContent = state.phase === "scanned" ? "Scan again" : "Scan phone";

    const pathInput = $("adbPath");
    if (document.activeElement !== pathInput) pathInput.value = demo ? "" : state.adb_path || "";
  }

  // -------------------------------------------------------------------------
  // Review view
  // -------------------------------------------------------------------------

  function itemMatches(item) {
    if (!searchTerm) return true;
    const haystack = [
      item.name, item.pkg, item.summary, item.does, item.lose, item.affects,
      item.action, item.uad, item.group,
    ].join(" ").toLowerCase();
    return haystack.includes(searchTerm);
  }

  function riskLabel(risk) {
    if (risk === "use") return "You may use this";
    if (risk === "data") return "Deletes its data";
    return "Safe";
  }

  function actionLabel(action) {
    return ({
      uninstall: "Remove", disable: "Disable", hide: "Hide", mute: "Mute",
      restrict: "Restrict", setting: "Change setting", animation: "Animation speed",
    })[action] || action;
  }

  function scaleLabel(value) {
    const v = Number(value);
    if (v === 0) return "Off (no animations)";
    if (Math.abs(v - 1) < 0.001) return "1\u00d7 (normal)";
    const factor = 1 / v;
    const text = factor >= 10 ? Math.round(factor) : Number(factor.toFixed(1));
    return `${Number(v.toFixed(2))}\u00d7 (${text}\u00d7 ${v < 1 ? "faster" : "slower"})`;
  }

  function animationHtml(item) {
    const min = item.min ?? 0, max = item.max ?? 2, step = item.step ?? 0.05;
    const current = Number(item.current ?? 1);
    return `<div class="anim-opt">
      <div class="anim-row">
        <input type="range" data-anim min="${esc(min)}" max="${esc(max)}" step="${esc(step)}"
          value="${esc(animationScale)}" aria-label="Animation speed scale">
        <output class="anim-value" data-anim-value>${esc(scaleLabel(animationScale))}</output>
      </div>
      <div class="anim-presets">
        ${[[0, "Off"], [0.5, "0.5\u00d7"], [1, "Normal"]].map(([value, label]) =>
          `<button type="button" class="chip-btn" data-anim-preset="${value}">${esc(label)}</button>`).join("")}
        <span class="fine-print">Now on the phone: ${esc(Number(current.toFixed(2)))}\u00d7</span>
      </div>
    </div>`;
  }

  function suOptionHtml(item) {
    if (!item.su_eligible) return "";
    const on = suSelection.has(item.id) && selection.has(item.id);
    const off = selection.has(item.id) ? "" : "disabled";
    return `<label class="su-opt" title="Optional. Needs a rooted phone. su is only used to disable the app, never to uninstall it.">
      <input type="checkbox" data-su="${esc(item.id)}" ${on ? "checked" : ""} ${off}
        aria-label="Use su to disable ${esc(item.name)} if the normal disable fails">
      <span>If disabling fails, try with <code>su</code> (rooted phones only)</span>
    </label>`;
  }

  function itemHtml(item) {
    if (item.kind === "manual") {
      return `<div class="item manual">
        <span></span>
        <div class="item-main">
          <div class="item-title"><span>${esc(item.name)}</span></div>
          <div class="item-summary">${esc(item.path || "")}</div>
          <div class="item-meta"><span>${esc(item.why || "")}</span></div>
        </div>
        <div class="item-right"><span class="flag">on the phone</span></div>
      </div>`;
    }
    const checked = selection.has(item.id) ? "checked" : "";
    const flags = [];
    if (item.downloaded) flags.push(`<span class="flag data">downloaded app</span>`);
    if (item.refuse) flags.push(`<span class="flag warn">phone may refuse</span>`);
    if (item.uad) flags.push(`<span class="flag">UAD: ${esc(item.uad)}</span>`);
    if (item.uad_list) flags.push(`<span class="flag">${esc(item.uad_list)}</span>`);
    const details = [
      ["Does", item.does],
      ["You lose", item.lose],
      ["Affects", item.affects],
      ["Action", actionLabel(item.action)],
      ["Rating", riskLabel(item.risk)],
    ];
    return `<div class="item ${expanded ? "open" : ""}" data-item="${esc(item.id)}">
      <input type="checkbox" data-select="${esc(item.id)}" ${checked} aria-label="Select ${esc(item.name)}">
      <div class="item-main">
        <div class="item-title">
          <span>${esc(item.name)}</span>
          <span class="risk ${esc(item.risk || "safe")}">${esc(riskLabel(item.risk))}</span>
        </div>
        <div class="item-summary">${esc(item.summary || "")}</div>
        <div class="item-meta">
          <code>${esc(item.pkg || "")}</code>
          ${flags.join("")}
        </div>
        ${suOptionHtml(item)}
        ${item.kind === "animation" ? animationHtml(item) : ""}
        <button class="details-btn" type="button">Details</button>
        <div class="details">
          <dl>${details.map(([label, value]) => `<dt>${esc(label)}</dt><dd>${esc(value || "")}</dd>`).join("")}</dl>
        </div>
      </div>
      <div class="item-right"><span class="pill">${esc(actionLabel(item.action))}</span></div>
    </div>`;
  }

  function groupHtml(section, group) {
    const items = (group.items || []).filter(itemMatches);
    if (!items.length) return "";
    const selectable = items.filter((item) => item.kind !== "manual");
    const selected = selectable.filter((item) => selection.has(item.id));
    const allChecked = selectable.length > 0 && selected.length === selectable.length;
    const head = `<div class="group-head">
      <div class="group-title">
        <h3>${esc(group.title)}</h3>
        <span class="group-meta">${selectable.length ? `${selected.length} of ${selectable.length} selected` : "Manual steps"}</span>
      </div>
      ${selectable.length ? `<label class="group-select">
        <input type="checkbox" data-group-select data-section="${esc(section.key)}" data-group="${esc(group.title)}" ${allChecked ? "checked" : ""}>
        Select all
      </label>` : ""}
    </div>`;
    return `<section class="group">${head}<div class="items">${items.map(itemHtml).join("")}</div></section>`;
  }

  function renderReview() {
    const hasPlan = !!(state && state.plan && state.plan.sections);
    $("reviewEmpty").classList.toggle("hidden", hasPlan);
    $("reviewContent").classList.toggle("hidden", !hasPlan);
    if (!hasPlan) return;

    const plan = state.plan;
    const device = plan.device || {};
    const name = [device.manufacturer, device.model].filter(Boolean).join(" ") || "Android phone";
    $("devName").textContent = name;
    $("devEyebrow").textContent = `Connected phone · ${device.skin || "Android"}`;
    const chips = [
      device.android ? `Android ${device.android}` : "",
      device.sdk ? `SDK ${device.sdk}` : "",
      device.carrier ? `Carrier: ${device.carrier}` : "",
      device.market_name || "",
    ].filter(Boolean);
    $("devChips").innerHTML = chips.map((chip) => `<span class="chip">${esc(chip)}</span>`).join("");

    const stats = plan.stats || {};
    $("reviewStats").innerHTML = [
      [stats.installed, "apps"],
      [stats.candidates, "offered"],
      [stats.protected, "protected"],
      [stats.restrict, "to restrict"],
    ].map(([value, label]) => `<div class="stat"><b>${esc(fmtInt(value))}</b><span>${esc(label)}</span></div>`).join("");

    const warnings = [];
    if (plan.blocked) warnings.push({ text: plan.blocked, bad: true });
    (plan.warnings || []).forEach((warning) => warnings.push({ text: warning, bad: false }));
    $("reviewWarnings").innerHTML = warnings.map((warning) =>
      `<div class="warning ${warning.bad ? "bad" : ""}">${esc(warning.text)}</div>`).join("");

    const uad = plan.uad || {};
    let uadText = "";
    if (uad.count) {
      const source = { download: "just downloaded", cache: "cached", "stale-cache": "cached (refresh failed)", none: "built-in rules only" }[uad.source] || uad.source;
      uadText = `UAD-ng ${fmtInt(uad.count)} packages · ${source}`;
    } else if (uad.source === "none") {
      uadText = "UAD-ng unavailable · built-in rules only";
    }
    $("uadBadge").textContent = uadText;
    $("uadBadge").title = uad.error || uad.url || "";

    if (!activeSection || (activeSection !== "_left" && !plan.sections.some((section) => section.key === activeSection))) {
      const first = plan.sections.find((section) => (section.groups || []).some((group) => (group.items || []).length));
      activeSection = first ? first.key : (plan.sections[0] || {}).key;
    }
    renderTabs();
    renderSections();

    $("expandBtn").textContent = expanded ? "Collapse all" : "Expand all";
    updateSelectionUI();
    $("applyBtn").disabled = !selection.size || !!plan.blocked || !!state.demo;
    if (plan.blocked) {
      $("selectedHint").textContent = "This phone is managed. Debloating is blocked.";
    }
  }

  function renderTabs() {
    const plan = state.plan;
    const tabs = $("sectionTabs");
    const sections = (plan.sections || []).map((section) => {
      const count = (section.groups || []).reduce((sum, group) =>
        sum + (group.items || []).filter(itemMatches).filter((item) => item.kind !== "manual").length, 0);
      return { key: section.key, title: section.title, count };
    });
    if (searchTerm) {
      const current = activeSection;
      if (!current) activeSection = sections.length ? sections[0].key : null;
    }
    if (!activeSection && sections.length) activeSection = sections[0].key;
    const leftCount = (plan.done || []).length;
    let html = sections.map((tab) =>
      `<button class="tab ${activeSection === tab.key ? "active" : ""}" type="button" data-tab="${esc(tab.key)}">
        ${esc(tab.title)}<span class="count">${tab.count || ""}</span>
      </button>`).join("");
    if (leftCount) {
      html += `<button class="tab ${activeSection === "_left" ? "active" : ""}" type="button" data-tab="_left">
        Left alone<span class="count">${leftCount}</span></button>`;
    }
    tabs.innerHTML = html;
  }

  function renderSections() {
    const plan = state.plan;
    const container = $("sectionContent");
    if (activeSection === "_left") {
      const done = plan.done || [];
      if (!done.length) {
        container.innerHTML = `<div class="empty-state"><h2>Nothing left alone</h2><p>Every installed package was classified by the UAD-ng list.</p></div>`;
        return;
      }
      container.innerHTML = `<div class="group"><div class="group-head">
        <div class="group-title"><h3>Packages that were not offered</h3>
        <span class="group-meta">${done.length} item${done.length === 1 ? "" : "s"}</span></div>
      </div><div class="items">${done.map((entry) =>
        `<div class="item manual"><span></span><div class="item-main"><div class="item-summary">${esc(entry)}</div></div></div>`).join("")}</div></div>`;
      return;
    }

    let sections = plan.sections || [];
    if (searchTerm) {
      sections = sections.filter((section) =>
        (section.groups || []).some((group) => (group.items || []).some(itemMatches)));
      container.innerHTML = sections.length
        ? sections.map((section) => `<div class="search-section-title">${esc(section.title)}</div>` +
            (section.groups || []).map((group) => groupHtml(section, group)).join("")).join("")
        : `<div class="empty-state"><h2>No matches</h2><p>Try a different app name or package.</p></div>`;
      return;
    }

    const section = sections.find((entry) => entry.key === activeSection);
    if (!section) {
      container.innerHTML = "";
      return;
    }
    const groups = (section.groups || []).map((group) => groupHtml(section, group)).join("");
    const note = section.note ? `<p class="section-note">${esc(section.note)}</p>` : "";
    const empty = `<div class="empty-state"><h2>Nothing here</h2><p>No installed packages matched this section.</p></div>`;
    container.innerHTML = note + (groups || empty);
  }

  // -------------------------------------------------------------------------
  // Apply view
  // -------------------------------------------------------------------------

  function renderApply() {
    const summary = state && state.apply_summary;
    $("applyEmpty").classList.toggle("hidden", !!summary);
    $("applyContent").classList.toggle("hidden", !summary);
    if (!summary) return;

    const counts = summary.counts || {};
    const stats = [
      ["Removed", counts.removed || 0, "good"],
      ["Disabled", (counts.disabled || 0) + (counts.hidden || 0), ""],
      ...(counts.su_disabled ? [["Disabled via su", counts.su_disabled, ""]] : []),
      ["Muted", counts.muted || 0, ""],
      ["Restricted", counts.restricted || 0, ""],
      ["Settings", counts.setting || 0, ""],
      ["Failed", counts.failed || 0, counts.failed ? "bad" : ""],
    ];
    $("applyStats").innerHTML = stats.map(([label, value, tone]) =>
      `<div class="stat-card ${tone}"><b>${esc(fmtInt(value))}</b><span>${esc(label)}</span></div>`).join("");
    $("applySubtitle").textContent = `Finished ${new Date(summary.finished_at || Date.now()).toLocaleString()}. ` +
      "The undo file is ready. Restart the phone once, then test the basics.";

    const rows = summary.results || [];
    $("applyResults").innerHTML = `<thead><tr><th>App</th><th>Action</th><th>Result</th><th>Detail</th></tr></thead><tbody>` +
      rows.map((row) => {
        const tone = row.status === "failed" ? "status-bad" : row.status === "removed" || row.status === "disabled" ? "status-ok" : "status-warn";
        return `<tr>
          <td>${esc(row.name || row.pkg)}<div class="fine-print">${esc(row.pkg)}</div></td>
          <td>${esc(actionLabel(row.action))}</td>
          <td class="${tone}">${esc(row.status)}</td>
          <td>${esc(row.detail || "")}</td>
        </tr>`;
      }).join("") + "</tbody>";
    $("applyResultPill").textContent = plural(rows.length, "change");
    $("applyResultPill").className = `pill ${counts.failed ? "bad" : "good"}`;

    const undo = state.undo_summary;
    const undoCard = $("undoCard");
    if (undo) {
      const c = undo.counts || {};
      undoCard.innerHTML = `<div class="card-head"><h2>Undo result</h2><span class="pill ${c.failed ? "warn" : "good"}">${c.failed ? "some failed" : "done"}</span></div>
        <p class="muted">Restored: ${fmtInt(c.restored)} · Failed: ${fmtInt(c.failed)} · Skipped: ${fmtInt(c.skipped)}</p>
        <div class="table-wrap"><table class="data-table"><thead><tr><th>Change</th><th>Result</th><th>Detail</th></tr></thead><tbody>
        ${(undo.results || []).map((row) => `<tr><td>${esc(row.name || row.pkg)}</td><td class="${row.status === "Success" ? "status-ok" : "status-bad"}">${esc(row.status)}</td><td>${esc(row.detail || "")}</td></tr>`).join("")}
        ${(undo.skipped || []).map((row) => `<tr><td>${esc(row.name || row.pkg)}</td><td class="status-warn">skipped</td><td>${esc(row.note || "")}</td></tr>`).join("")}
        </tbody></table></div>`;
    } else {
      undoCard.innerHTML = `<div class="card-head"><h2>Undo</h2><span class="pill">safety net</span></div>
        <p class="muted">The restore commands were saved before each change. You can undo everything that is restorable right now, or download the files for later.</p>
        <div class="row-actions">
          <button class="btn danger" id="undoNowBtn" type="button">Undo all changes now</button>
          <button class="btn ghost" id="undoDownloadBtn" type="button">Download ${ROLLBACK.main}</button>
        </div>`;
      $("undoNowBtn").addEventListener("click", undoNow);
      $("undoDownloadBtn").addEventListener("click", downloadAllUndo);
    }
    $("goRestartBtn").textContent = state.phase === "restarted" || state.phase === "reported" ? "Go to restart & test" : "Restart phone";
  }

  // -------------------------------------------------------------------------
  // Restart view
  // -------------------------------------------------------------------------

  function renderRestart() {
    const allowed = !!(state && state.apply_summary);
    $("restartEmpty").classList.toggle("hidden", allowed);
    $("restartContent").classList.toggle("hidden", !allowed);
    if (!allowed) return;

    const restarted = !!state.restart_summary || state.phase === "restarted" || state.phase === "reported";
    $("restartBtn").textContent = restarted ? "Restart again" : "Restart phone";
    $("restartBtn").disabled = false;
    $("finishBtn").disabled = !restarted;
    $("restartTitle").textContent = restarted ? "Phone restarted" : "Restart and test";
    $("restartSubtitle").textContent = restarted
      ? "Test the checklist on the phone. When it has been on for at least three minutes, build the measured report."
      : "The phone is restarted once. Keep it connected and unlocked after it boots. The tool retries any disabled app that comes back.";

    const status = $("restartStatus");
    if (restarted) {
      const retried = (state.restart_summary && state.restart_summary.retried) || [];
      const retriedBad = retried.filter((entry) => !entry.ok);
      status.classList.remove("hidden", "bad");
      status.classList.add(retriedBad.length ? "warn" : "good");
      status.textContent = retriedBad.length
        ? `${plural(retriedBad.length, "disabled app")} came back after the restart and could not be disabled again. Check the report.`
        : "The phone restarted and disabled apps stayed off.";
    } else {
      status.classList.add("hidden");
    }

    const saved = localStorage.getItem("debloater-checklist");
    if (saved) {
      try {
        const checks = JSON.parse(saved);
        document.querySelectorAll("#testChecklist input[type=checkbox]").forEach((input) => {
          input.checked = !!checks[input.closest("li").querySelector("label").textContent.trim()];
        });
      } catch (error) { /* ignore */ }
    }
  }

  // -------------------------------------------------------------------------
  // Report view
  // -------------------------------------------------------------------------

  function rowValue(row, side) {
    const value = row[side];
    if (row.kind === "int") return fmtInt(value);
    if (row.kind === "mb") return fmtMb(value);
    if (row.kind === "seconds") return fmtSeconds(value);
    if (row.kind === "seconds_decimal") return value == null ? "not measured" : `${Number(value).toFixed(3)} s`;
    return value == null ? "not measured" : String(value);
  }

  function rowChange(row) {
    if (row.change == null) return "—";
    const sign = Number(row.change) > 0 ? "+" : "";
    if (row.kind === "int") return sign + fmtInt(row.change);
    if (row.kind === "mb") return sign + fmtMb(row.change);
    if (row.kind === "seconds_decimal") return `${sign}${Number(row.change).toFixed(3)} s`;
    return sign + String(row.change);
  }

  function renderReport() {
    const report = state && state.report;
    $("reportEmpty").classList.toggle("hidden", !!report);
    $("reportContent").classList.toggle("hidden", !report);
    if (!report) return;

    const device = report.device || {};
    const name = [device.manufacturer, device.model].filter(Boolean).join(" ") || "Android phone";
    $("reportSubtitle").textContent = `${name} · Android ${device.android || "?"} · ${new Date(report.created_at || Date.now()).toLocaleString()}`;

    $("reportTable").innerHTML = `<thead><tr><th>Measure</th><th>Before</th><th>After</th><th>Change</th></tr></thead><tbody>` +
      (report.rows || []).map((row) => `<tr>
        <td>${esc(row.measure)}</td>
        <td>${esc(rowValue(row, "before"))}</td>
        <td>${esc(rowValue(row, "after"))}</td>
        <td>${esc(rowChange(row))}</td>
      </tr>`).join("") + "</tbody>";

    $("reportWarnings").innerHTML = (report.warnings || []).map((warning) =>
      `<div class="warning">${esc(warning)}</div>`).join("");
    $("reportNotes").innerHTML = (report.notes || []).map((note) => `<li>${esc(note)}</li>`).join("");
    $("reportTips").innerHTML = (report.manual || []).map((tip) =>
      `<li><strong>${esc(tip.title)}</strong>: ${esc(tip.path)}. ${esc(tip.why || "")}</li>`).join("");

    const results = report.results || [];
    $("reportResults").innerHTML = `<thead><tr><th>App</th><th>Action</th><th>Result</th><th>Detail</th></tr></thead><tbody>` +
      results.map((row) => `<tr>
        <td>${esc(row.name || row.pkg)}<div class="fine-print">${esc(row.pkg)}</div></td>
        <td>${esc(actionLabel(row.action))}</td>
        <td class="${row.status === "failed" ? "status-bad" : "status-ok"}">${esc(row.status)}</td>
        <td>${esc(row.detail || "")}</td>
      </tr>`).join("") + "</tbody>";

    const files = state.files || [];
    $("fileList").innerHTML = files.map((file) =>
      `<a class="file-link" href="${downloadUrl(file)}" download>${esc(file)}</a>`).join("") ||
      `<p class="muted">No session files were found.</p>`;

    $("newRoundBtn").disabled = false;
    renderOptimize(report);
  }

  function renderOptimize(report) {
    const result = report.optimize || state.optimize_summary;
    const sdk = Number((report.device || {}).sdk || (state.device || {}).sdk || 0);
    const button = $("optimizeBtn");
    $("optimizeIntro").classList.toggle("hidden", !!result);
    $("optimizeResult").classList.toggle("hidden", !result);
    $("optimizePill").textContent = result ? (result.ok ? "done" : "did not run") : "optional";
    $("optimizePill").className = `pill ${result ? (result.ok ? "good" : "warn") : ""}`;
    const unsupported = sdk && sdk < 24;
    button.disabled = !!(state.demo || unsupported);
    $("optimizeHint").textContent = state.demo
      ? "Demo mode is read-only."
      : unsupported
        ? "This needs Android 7 (SDK 24) or newer."
        : "Keep the phone connected and unlocked while it runs.";
    if (!result) return;
    const launches = result.launch_times || [];
    $("optimizeResult").innerHTML = `<p class="muted">${esc(result.ok ? "Android finished optimizing apps." : "Android did not run the optimization.")} ${esc(result.detail || "")}</p>` +
      (launches.length
        ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>App</th><th>Launch before</th><th>Launch after</th><th>Change</th></tr></thead><tbody>` +
          launches.map((row) => `<tr><td>${esc(row.package)}</td><td>${esc(Number(row.before_s).toFixed(3))} s</td><td>${esc(Number(row.after_s).toFixed(3))} s</td><td>${esc((row.change_s > 0 ? "+" : "") + Number(row.change_s).toFixed(3))} s</td></tr>`).join("") +
          `</tbody></table></div><p class="fine-print">Median of five runs for a sample of apps, not a guarantee for every app. The result is also added to report.md.</p>`
        : `<p class="fine-print">No launch-time comparison was possible on this phone.</p>`);
  }

  // -------------------------------------------------------------------------
  // Actions
  // -------------------------------------------------------------------------

  async function detectAdb() {
    try {
      const data = await post("/api/detect", {});
      adbVersion = data.version || "";
      await refreshState();
      if (!state.serial && (state.devices || []).length) {
        showBanner("Phone found. Select it below and press Use this phone.", "warn");
      }
    } catch (error) {
      showBanner(error.message || String(error));
    }
  }

  async function saveAdbPath() {
    const value = $("adbPath").value.trim();
    try {
      const data = await post("/api/adb-path", { path: value });
      adbVersion = data.version || "";
      await refreshState();
      showBanner(value ? "adb path saved." : "Using automatic adb detection.", "warn");
    } catch (error) {
      showBanner(error.message || String(error));
    }
  }

  async function connectPhone() {
    let chosen = document.querySelector('input[name="phone"]:checked');
    if (!chosen) {
      const ready = ((state && state.devices) || []).filter((device) => device.state === "device" && device.serial);
      if (ready.length === 1) {
        chosen = Array.from(document.querySelectorAll('input[name="phone"]'))
          .find((input) => input.value === ready[0].serial) || null;
        if (chosen) {
          chosen.checked = true;
          const label = chosen.closest(".device-choice");
          if (label) label.classList.add("selected");
        }
      }
    }
    try {
      const data = await post("/api/connect", { serial: chosen ? chosen.value : "" });
      await refreshState();
      const connected = (data && data.state && data.state.phase === "connected")
        || (state && (
          state.serial ||
          (state.devices || []).some((device) => device.selected) ||
          state.phase === "connected"
        ));
      if (!connected) {
        showBanner("The phone was not selected. Pick your phone in the list, then press Use this phone again.");
        return;
      }
      showBanner("Phone connected. Scanning now…", "good");
      await scanPhone();
    } catch (error) {
      const message = error.message || String(error);
      showBanner(message);
      const hint = $("deviceHint");
      if (hint) {
        hint.classList.remove("hidden", "good", "warn");
        hint.classList.add("bad");
        hint.textContent = message;
      }
    }
  }

  async function scanPhone() {
    const ready = state && (
      state.serial ||
      (state.devices || []).some((device) => device.selected) ||
      state.phase === "connected" ||
      state.phase === "scanned"
    );
    if (!ready) {
      showBanner("Connect a phone first.");
      return;
    }
    planInitialized = false;
    activeSection = null;
    selection.clear();
    suSelection.clear();
    const result = await runJob(post("/api/scan", {}), "Scanning the phone");
    if (result) {
      goStep("review");
    }
  }

  async function applyChanges() {
    if (state && state.demo) {
      showBanner("Demo mode is read-only. Start Debloater without --demo to apply changes to a real phone.", "warn");
      return;
    }
    const ids = Array.from(selection);
    if (!ids.length) return;
    const policy = $("refusePolicy").value;
    const suIds = ids.filter((id) => suSelection.has(id));
    const suNote = suIds.length
      ? ` ${plural(suIds.length, "app")} may be disabled using su if the normal disable fails. ` +
        "Watch the phone: your root manager may ask you to allow it. su is never used to uninstall."
      : "";
    const animNote = allSelectableItems().some((item) => item.kind === "animation" && selection.has(item.id))
      ? ` Animation speed will be set to ${scaleLabel(animationScale)}.` : "";
    const yes = await confirmDialog(
      "Apply these changes?",
      `${plural(ids.length, "change")} will be applied to the phone. The undo file is written before the first change. ` +
      "Keep the cable connected and do not turn the phone off." + animNote + suNote,
      "Apply changes",
    );
    if (!yes) return;
    const animationItem = allSelectableItems().find((item) => item.kind === "animation" && selection.has(item.id));
    const payload = { ids, policy, su_ids: suIds };
    if (animationItem) payload.animation_scale = animationScale;
    const result = await runJob(post("/api/apply", payload), "Applying changes");
    if (result) goStep("apply");
  }

  async function optimizeApps() {
    if (state && state.demo) {
      showBanner("Demo mode is read-only. Start Debloater without --demo to use a real phone.", "warn");
      return;
    }
    const yes = await confirmDialog(
      "Optimize apps now?",
      "Android will optimize apps for 5–20 minutes. The phone may get warm and slow. Keep it connected and unlocked. " +
      "This changes nothing that needs undoing, and you can skip it.",
      "Optimize apps",
    );
    if (!yes) return;
    const result = await runJob(post("/api/optimize", {}), "Optimizing apps");
    if (result) {
      goStep("report");
      showBanner("Optimization finished. The result was added to report.md.", "good");
    }
  }

  async function undoNow() {
    const yes = await confirmDialog(
      "Undo all changes?",
      "The tool will run the saved restore commands in reverse order. Downloaded-type apps cannot be restored by these commands.",
      "Undo all",
    );
    if (!yes) return;
    const result = await runJob(post("/api/undo", {}), "Undoing changes");
    if (result) {
      goStep("apply");
      showBanner("Undo finished. Restart the phone and check the basics.", "warn");
    }
  }

  async function restartPhone() {
    const yes = await confirmDialog(
      "Restart the phone?",
      "The phone will reboot now. Keep it connected and unlock it when it boots. This is the only restart the tool performs.",
      "Restart phone",
    );
    if (!yes) return;
    const result = await runJob(post("/api/restart", {}), "Restarting the phone");
    if (result) {
      goStep("restart");
      showBanner("Phone restarted. Test the checklist, wait three minutes, then finish.", "warn");
    }
  }

  async function finishAndMeasure() {
    const boxes = Array.from(document.querySelectorAll("#testChecklist input[type=checkbox]"));
    const unchecked = boxes.filter((box) => !box.checked).length;
    let yes = true;
    if (unchecked) {
      yes = await confirmDialog(
        "Some checks are not ticked",
        `${plural(unchecked, "check")} are still unticked. The report can still be built, but test the basics before closing this session.`,
        "Build the report",
      );
    }
    if (!yes) return;
    const result = await runJob(post("/api/report", { min_uptime: 180 }), "Measuring the phone");
    if (result) {
      goStep("report");
      showBanner("Report ready. Download it and keep the undo file.", "warn");
    }
  }

  async function newRound() {
    const yes = await confirmDialog(
      "Scan the phone again?",
      "This starts a fresh read-only scan in the same session folder. Existing undo files stay where they are.",
      "Scan again",
    );
    if (!yes) return;
    selection.clear();
    suSelection.clear();
    planInitialized = false;
    activeSection = null;
    const result = await runJob(post("/api/scan", {}), "Scanning the phone again");
    if (result) goStep("review");
  }

  function downloadAllUndo() {
    window.location.href = downloadUrl(ROLLBACK.main);
  }

  // -------------------------------------------------------------------------
  // Dialogs
  // -------------------------------------------------------------------------

  // A message with only an OK button, so the result is seen wherever the page is scrolled.
  async function notice(title, text) {
    $("confirmCancel").classList.add("hidden");
    const ok = $("confirmOk");
    const style = ok.className;
    ok.className = "btn primary"; // a success message should not look like a warning
    await confirmDialog(title, text, "OK");
    ok.className = style;
    $("confirmCancel").classList.remove("hidden");
  }

  function confirmDialog(title, text, okLabel) {
    return new Promise((resolve) => {
      const overlay = $("confirmOverlay");
      $("confirmTitle").textContent = title;
      $("confirmText").textContent = text;
      $("confirmOk").textContent = okLabel || "Continue";
      overlay.classList.remove("hidden");
      const finish = (value) => {
        overlay.classList.add("hidden");
        $("confirmOk").removeEventListener("click", onOk);
        $("confirmCancel").removeEventListener("click", onCancel);
        window.removeEventListener("keydown", onKey);
        resolve(value);
      };
      const onOk = () => finish(true);
      const onCancel = () => finish(false);
      const onKey = (event) => {
        if (event.key === "Escape") finish(false);
      };
      $("confirmOk").addEventListener("click", onOk);
      $("confirmCancel").addEventListener("click", onCancel);
      window.addEventListener("keydown", onKey);
    });
  }

  function openHelp() {
    $("helpOverlay").classList.remove("hidden");
  }

  function closeHelp() {
    $("helpOverlay").classList.add("hidden");
  }

  // -------------------------------------------------------------------------
  // Rendering dispatcher
  // -------------------------------------------------------------------------

  function renderAll() {
    if (!state) return;
    if ($("versionBadge")) $("versionBadge").textContent = state.version ? `v${state.version}` : "";
    $("sessionBadge").textContent = state.session ? `session ${state.session}` : "local session";
    $("sessionBadge").title = "Session files are saved on this computer.";
    renderConnect();
    if (state.plan) renderReview();
    renderApply();
    renderRestart();
    renderReport();
    // Buttons on the current step might need a state refresh.
    if (currentStep === "review" && !state.plan) goStep("connect", false);
    if (currentStep === "apply" && !state.apply_summary) goStep("review", false);
    if (currentStep === "restart" && !state.apply_summary) goStep("review", false);
    if (currentStep === "report" && !state.report) goStep("restart", false);
  }

  // -------------------------------------------------------------------------
  // Event wiring
  // -------------------------------------------------------------------------

  function wire() {
    $("detectBtn").addEventListener("click", detectAdb);
    $("pathToggle").addEventListener("click", () => $("pathBox").classList.toggle("hidden"));
    $("savePathBtn").addEventListener("click", saveAdbPath);
    $("adbConsent").addEventListener("change", (event) => {
      $("installAdbBtn").disabled = !event.target.checked;
    });
    $("installAdbBtn").addEventListener("click", async () => {
      const button = $("installAdbBtn");
      button.disabled = true;
      button.textContent = "Working…";
      try {
        let data = await post("/api/install-adb", { consent: true });
        if (data.installed) {
          const yes = await confirmDialog(
            "ADB is already installed",
            `Found at ${data.path}. Do you want to update it or reconfigure? This downloads the latest copy into Debloater’s own folder and uses that one.`,
            "Yes, update"
          );
          if (!yes) {
            button.textContent = "Install ADB for me";
            button.disabled = false;
            return;
          }
          button.textContent = "Downloading…";
          data = await post("/api/install-adb", { consent: true, replace: true });
        }
        adbVersion = data.version || "";
        await refreshState();
        await notice(
          "ADB is set up",
          `${data.version || "ADB"} installed at ${(data.state && data.state.adb_path) || "Debloater’s folder"}. Next, plug in your phone and press Detect ADB.`
        );
      } catch (error) {
        await notice("ADB was not installed", error.message || String(error));
      }
      button.textContent = "Install ADB for me";
      button.disabled = !$("adbConsent").checked;
    });
    $("connectBtn").addEventListener("click", connectPhone);
    $("scanBtn").addEventListener("click", scanPhone);
    $("reviewEmptyConnect").addEventListener("click", () => goStep("connect"));
    $("applyEmptyReview").addEventListener("click", () => goStep("review"));

    $("stepper").addEventListener("click", (event) => {
      const button = event.target.closest(".step");
      if (!button) return;
      if (validateStep(button.dataset.step)) goStep(button.dataset.step);
    });

    document.querySelectorAll("[data-preset]").forEach((button) => {
      button.addEventListener("click", () => applyPreset(button.dataset.preset));
    });

    $("itemSearch").addEventListener("input", (event) => {
      searchTerm = event.target.value.trim().toLowerCase();
      renderReview();
    });

    $("expandBtn").addEventListener("click", () => {
      expanded = !expanded;
      renderReview();
    });

    $("sectionTabs").addEventListener("click", (event) => {
      const tab = event.target.closest("[data-tab]");
      if (!tab) return;
      activeSection = tab.dataset.tab;
      renderReview();
    });

    function selectAnimationItem() {
      const item = allSelectableItems().find((entry) => entry.kind === "animation");
      if (item && !selection.has(item.id)) {
        selection.add(item.id);
        markPresetCustom();
        updateSelectionUI();
      }
    }

    function setAnimationScale(value, syncSlider) {
      animationScale = Math.min(2, Math.max(0, Math.round(Number(value) * 100) / 100));
      document.querySelectorAll("[data-anim-value]").forEach((node) => { node.textContent = scaleLabel(animationScale); });
      if (syncSlider) document.querySelectorAll("[data-anim]").forEach((node) => { node.value = animationScale; });
    }

    // While dragging, only update the label; re-rendering would drop the slider.
    $("sectionContent").addEventListener("input", (event) => {
      if (event.target.matches("[data-anim]")) setAnimationScale(event.target.value, false);
    });

    $("sectionContent").addEventListener("change", (event) => {
      const input = event.target;
      if (input.matches("[data-anim]")) {
        setAnimationScale(input.value, false);
        selectAnimationItem();
      } else if (input.matches("[data-su]")) {
        if (input.checked) suSelection.add(input.dataset.su);
        else suSelection.delete(input.dataset.su);
        updateSelectionUI();
      } else if (input.matches("[data-select]")) {
        if (input.checked) selection.add(input.dataset.select);
        else selection.delete(input.dataset.select);
        markPresetCustom();
        updateSelectionUI();
      } else if (input.matches("[data-group-select]")) {
        const section = state.plan.sections.find((entry) => entry.key === input.dataset.section);
        const group = section && section.groups.find((entry) => entry.title === input.dataset.group);
        if (group) {
          selectableInGroup(group).forEach((item) => {
            if (input.checked) selection.add(item.id);
            else selection.delete(item.id);
          });
          markPresetCustom();
          updateSelectionUI();
        }
      }
    });

    $("sectionContent").addEventListener("click", (event) => {
      const preset = event.target.closest("[data-anim-preset]");
      if (preset) {
        setAnimationScale(preset.dataset.animPreset, true);
        selectAnimationItem();
        return;
      }
      const button = event.target.closest(".details-btn");
      if (button) {
        const item = button.closest(".item");
        if (item) item.classList.toggle("open");
      }
    });

    $("animSlider").addEventListener("input", (event) => setAnimSlider(event.target.value));
    document.querySelectorAll("[data-anim]").forEach((button) => {
      button.addEventListener("click", () => setAnimSlider(button.dataset.anim));
    });
    $("animApplyBtn").addEventListener("click", applyAnimation);
    $("applyBtn").addEventListener("click", applyChanges);
    $("goRestartBtn").addEventListener("click", () => {
      if (state.phase === "restarted" || state.phase === "reported") goStep("restart");
      else restartPhone();
    });
    $("downloadUndoBtn").addEventListener("click", downloadAllUndo);
    $("restartDownloadRollbackBtn").addEventListener("click", downloadAllUndo);
    $("restartDownloadRollbackShBtn").addEventListener("click", () => { window.location.href = downloadUrl(ROLLBACK.other); });
    $("restartBtn").addEventListener("click", restartPhone);
    $("finishBtn").addEventListener("click", finishAndMeasure);
    $("downloadReportBtn").addEventListener("click", () => { window.location.href = downloadUrl("report.md"); });
    $("newRoundBtn").addEventListener("click", newRound);
    $("optimizeBtn").addEventListener("click", optimizeApps);

    document.querySelectorAll("#testChecklist input[type=checkbox]").forEach((input) => {
      input.addEventListener("change", () => {
        const checks = {};
        document.querySelectorAll("#testChecklist li").forEach((li) => {
          const box = li.querySelector("input[type=checkbox]");
          checks[li.querySelector("label").textContent.trim()] = box.checked;
        });
        localStorage.setItem("debloater-checklist", JSON.stringify(checks));
      });
    });

    $("helpBtn").addEventListener("click", openHelp);
    $("helpClose").addEventListener("click", closeHelp);
    $("helpOverlay").addEventListener("click", (event) => {
      if (event.target === $("helpOverlay")) closeHelp();
    });

    $("bannerClose").addEventListener("click", hideBanner);

    $("quitBtn").addEventListener("click", async () => {
      const yes = await confirmDialog("Quit Debloater?", "The local server will stop. Session files stay on this computer.", "Quit");
      if (!yes) return;
      try {
        await post("/api/quit", {});
        showBanner("Debloater has stopped. You can close this tab.", "warn");
      } catch (error) {
        showBanner(error.message || String(error));
      }
    });

    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (!$("helpOverlay").classList.contains("hidden")) closeHelp();
      }
    });
  }

  function validateStep(step) {
    if (stepAllowed(step)) return true;
    const messages = {
      review: "Scan the phone first.",
      apply: "Apply the selected changes first.",
      restart: "Apply the selected changes first.",
      report: "Restart the phone and build the report first.",
    };
    showBanner(messages[step] || "That step is not available yet.");
    return false;
  }

  function markPresetCustom() {
    document.querySelectorAll("[data-preset]").forEach((button) => button.setAttribute("aria-pressed", "false"));
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------

  async function boot() {
    applyRollbackLabels();
    wire();
    try {
      await refreshState();
    } catch (error) {
      showBanner(error.message || String(error));
      return;
    }
    if (state && state.demo) {
      showBanner("Demo mode: this is a sample phone. Scanning and downloads work; applying changes is disabled. Start Debloater without --demo to use a real phone.", "warn");
      return;
    }
    if (state.adb_path) {
      try {
        const data = await post("/api/detect", {});
        adbVersion = data.version || "";
        await refreshState();
      } catch (error) {
        // A saved path can become invalid; renderConnect already handles it.
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  $("updateBtn").addEventListener("click", async () => {
    const message = $("updateMessage");
    const link = $("updateLink");
    message.textContent = "Checking…";
    link.classList.add("hidden");
    $("updateApply").classList.add("hidden");
    $("updateQuit").classList.add("hidden");
    $("updateDialog").showModal();
    try {
      const result = await api("/api/update");
      message.textContent = result.message;
      if (result.update) {
        link.href = result.url;
        link.classList.remove("hidden");
        if (result.manual) message.textContent += ` ${result.manual}`;
        else {
          $("updateApply").classList.remove("hidden");
          $("updateApply").disabled = false;
        }
      }
    } catch (error) {
      message.textContent = "Could not check for updates.";
    }
  });
  $("updateApply").addEventListener("click", async () => {
    const message = $("updateMessage");
    $("updateApply").disabled = true;
    message.textContent = "Downloading and installing. Keep this window open…";
    try {
      const data = await post("/api/apply-update", {});
      message.textContent = `Version ${data.version} is installed. Quit Debloater, then start it again to finish.`;
      $("updateApply").classList.add("hidden");
      $("updateLink").classList.add("hidden");
      $("updateQuit").classList.remove("hidden");
    } catch (error) {
      message.textContent = `${error.message || String(error)} You can get it from GitHub instead.`;
      $("updateApply").disabled = false;
    }
  });
  $("updateQuit").addEventListener("click", async () => {
    try {
      await post("/api/quit", {});
    } catch (error) { /* the server may close before replying */ }
    $("updateQuit").classList.add("hidden");
    $("updateMessage").textContent = "Debloater has stopped. Close this tab and start Debloater again.";
  });
  $("aboutBtn").addEventListener("click", () => $("aboutDialog").showModal());
  async function showStore() {
    const message = $("storeMessage");
    const list = $("storeList");
    list.textContent = "";
    message.textContent = "Loading themes…";
    try {
      const data = await api("/api/catalog");
      message.textContent = data.themes.length ? "" : "No themes are published yet.";
      data.themes.forEach((theme) => {
        const row = document.createElement("li");
        const name = document.createElement("span");
        const button = document.createElement("button");
        name.textContent = theme.name;
        button.type = "button";
        button.className = theme.installed ? "btn small" : "btn small primary";
        button.textContent = theme.installed ? "Remove" : "Install";
        button.addEventListener("click", async () => {
          button.disabled = true;
          try {
            await post(`/api/themes/${theme.installed ? "remove" : "install"}`, { id: theme.id });
            await window.reloadThemes();
            await showStore();
          } catch (error) {
            message.textContent = error.message || String(error);
            button.disabled = false;
          }
        });
        row.append(name, button);
        list.append(row);
      });
    } catch (error) {
      message.textContent = error.message || String(error);
    }
  }
  $("moreThemes").addEventListener("click", () => {
    $("themeStore").showModal();
    showStore();
  });
})();
