/* Theme handling. Loaded in <head> (blocking) so the right theme is set before
   first paint. Kept as a separate file because the CSP forbids inline scripts.
   Follows the OS colour scheme until the user picks a theme manually. */
(function () {
  "use strict";
  var root = document.documentElement;
  var KEY = "debloater-theme";
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function stored() {
    try { var v = localStorage.getItem(KEY); return v === "dark" || v === "light" ? v : null; }
    catch (e) { return null; }
  }
  function system() { return media && media.matches ? "dark" : "light"; }
  function apply(theme) {
    root.setAttribute("data-theme", theme);
    var btn = document.getElementById("themeBtn");
    if (btn) {
      var label = theme === "dark" ? "Switch to light mode" : "Switch to dark mode";
      btn.setAttribute("aria-label", label);
      btn.setAttribute("title", label);
    }
  }

  // Dark grows out of the button; going light sucks it back in.
  function wipe(from, next, change) {
    var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (calm || !document.startViewTransition) { change(); return; }
    var box = from.getBoundingClientRect();
    root.style.setProperty("--wipe-x", box.left + box.width / 2 + "px");
    root.style.setProperty("--wipe-y", box.top + box.height / 2 + "px");
    // Just far enough to reach the farthest corner, so no time is spent off screen.
    var x = box.left + box.width / 2, y = box.top + box.height / 2;
    root.style.setProperty("--wipe-r", Math.ceil(Math.hypot(
      Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))) + "px");
    root.classList.add("theme-wipe");
    root.classList.toggle("to-light", next === "light");
    function end() { root.classList.remove("theme-wipe", "to-light"); }
    document.startViewTransition(change).finished.then(end, end);
  }

  // No saved choice: detect the OS mode on launch and keep following it.
  apply(stored() || system());

  document.addEventListener("DOMContentLoaded", function () {
    if (window.initStyleGate) window.initStyleGate();
    apply(root.getAttribute("data-theme") || system());
    var btn = document.getElementById("themeBtn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      try { localStorage.setItem(KEY, next); } catch (e) { /* private mode */ }
      wipe(btn, next, function () { apply(next); });
    });
  });

  // Follow OS changes until the user picks a theme manually.
  if (media && media.addEventListener) {
    media.addEventListener("change", function () { if (!stored()) apply(system()); });
  }
})();

/* Style choice and the start-up safety acknowledgement. */
(function () {
  "use strict";
  var root = document.documentElement;
  var KEY = "debloater-skin";
  var ID = /^[a-z][a-z0-9-]*$/; // "default" or the id of an installed theme
  var skin = "default";
  try { var saved = localStorage.getItem(KEY); if (saved === "apple") saved = "nothing"; // Apple was replaced
    if (ID.test(saved || "")) skin = saved; } catch (e) { /* private mode */ }
  // A cookie is shared by every port on 127.0.0.1, so it survives a launch on another port.
  var done = /(?:^|; )debloater-setup=(\w+)/.exec(String(document.cookie || ""));
  if (done && done[1] === "apple") done[1] = "nothing";
  if (done && ID.test(done[1])) skin = done[1];
  root.setAttribute("data-skin", skin);

  function remember(value) {
    document.cookie = "debloater-setup=" + value + "; max-age=31536000; path=/; SameSite=Strict";
  }

  window.initStyleGate = function () {
    var gate = document.getElementById("gate");
    if (!gate || !gate.showModal) return;
    var safety = document.getElementById("gateSafety");
    var ok = document.getElementById("gateOk");
    var ua = navigator.userAgent;
    var os = /Windows/.test(ua) ? "windows" : /Mac OS X/.test(ua) ? "darwin" : /Linux/.test(ua) ? "linux" : "";
    var mine = os && document.querySelector('[data-os="' + os + '"]');
    if (mine) mine.classList.add("primary"); // highlight this computer's download
    var acks = gate.querySelectorAll("[data-ack]");
    var checked = !!done; // the safety checkboxes are for the first launch only
    var seen = /(?:^|; )debloater-accepted=(\w+)/.exec(String(document.cookie || ""));
    var agreed = seen ? seen[1] : ""; // the style whose disclaimer was last accepted
    var fieldset = gate.querySelector("fieldset");
    var texts = [];
    function add(tag, text, parent) {
      var el = document.createElement(tag);
      el.textContent = text;
      parent.appendChild(el);
      return el;
    }
    // Rebuild the choices and disclaimers for whatever is installed.
    function show(list) {
      Array.prototype.forEach.call(gate.querySelectorAll("[data-added]"), function (el) { el.remove(); });
      list.forEach(function (theme) {
        var label = add("label", "", fieldset);
        label.setAttribute("data-added", "");
        var radio = add("input", "", label);
        radio.type = "radio"; radio.name = "skin"; radio.value = theme.id;
        label.appendChild(document.createTextNode(theme.name));
        var section = document.createElement("section");
        section.className = "disclaimer";
        section.hidden = true;
        section.setAttribute("data-added", "");
        section.setAttribute("data-disclaimer", theme.id);
        section.setAttribute("data-button", theme.button);
        theme.disclaimer.forEach(function (line, i) { add(i ? "p" : "h3", line, section); });
        gate.insertBefore(section, document.getElementById("gateOk").parentNode);
      });
      texts = gate.querySelectorAll("[data-disclaimer]");
      var have = gate.querySelector('input[value="' + current_() + '"]');
      if (!have) root.setAttribute("data-skin", "default"); // removed, or not downloaded yet
    }
    function load() {
      return fetch("/themes.json").then(function (r) { return r.json(); })
        .then(function (data) { show(data.themes); }, function () { show([]); });
    }
    window.reloadThemes = function () {
      var link = document.getElementById("themesCss");
      link.href = "/themes.css?" + Date.now();
      return load().then(function () {
        var current = gate.querySelector('input[value="' + current_() + '"]');
        if (current) current.checked = true;
        showDisclaimer();
      });
    };

    function current_() { return root.getAttribute("data-skin"); }
    function accepted() { return checked && agreed === current_(); }
    function ready() { return checked || Array.prototype.every.call(acks, function (a) { return a.checked; }); }
    var no = document.getElementById("gateNo");
    var declined = document.getElementById("gateDeclined");
    function decline(yes) {
      Array.prototype.forEach.call(gate.children, function (el) { el.classList.toggle("hidden", yes); });
      declined.classList.toggle("hidden", !yes);
      safety.classList.toggle("hidden", yes || checked);
    }
    no.addEventListener("click", function () { decline(true); });
    document.getElementById("gateBack").addEventListener("click", function () { decline(false); showDisclaimer(); });
    function showDisclaimer() {
      Array.prototype.forEach.call(texts, function (t) {
        t.hidden = t.getAttribute("data-disclaimer") !== current_();
        if (!t.hidden) ok.textContent = accepted() ? "Done" : t.getAttribute("data-button");
      });
      ok.disabled = !ready();
      no.hidden = accepted(); // nothing to decline once this style is accepted
    }
    function open() {
      decline(false);
      showDisclaimer();
      var current = gate.querySelector('input[value="' + root.getAttribute("data-skin") + '"]');
      if (current) current.checked = true;
      gate.showModal();
    }
    gate.addEventListener("change", function (e) {
      if (e.target.name === "skin") {
        root.setAttribute("data-skin", e.target.value);
        try { localStorage.setItem(KEY, e.target.value); } catch (err) { /* private mode */ }
      }
      showDisclaimer();
    });
    // Escape must not skip the safety checks or the disclaimer.
    gate.addEventListener("cancel", function (e) { if (!accepted()) e.preventDefault(); });
    gate.addEventListener("close", function () { if (!accepted()) open(); });
    ok.addEventListener("click", function () {
      if (!ready()) return;
      checked = true;
      agreed = current_();
      remember(agreed);
      document.cookie = "debloater-accepted=" + agreed + "; max-age=31536000; path=/; SameSite=Strict";
      gate.close();
    });
    document.getElementById("skinBtn").addEventListener("click", open);
    load().then(function () { if (!accepted()) open(); });
  };
})();
