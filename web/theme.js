/* Theme handling. Loaded in <head> (blocking) so the right theme is set before
   first paint. Kept as a separate file because the CSP forbids inline scripts. */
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

  apply(stored() || system());

  // Liquid glass is opt-in: off unless the user turned it on.
  var GKEY = "debloater-glass";
  function glassStored() {
    try { return localStorage.getItem(GKEY) === "on"; } catch (e) { return false; }
  }
  function applyGlass(on) {
    root.setAttribute("data-glass", on ? "on" : "off");
    var gb = document.getElementById("glassBtn");
    if (gb) {
      var label = on ? "Turn off liquid glass" : "Turn on liquid glass";
      gb.setAttribute("aria-pressed", on ? "true" : "false");
      gb.setAttribute("aria-label", label);
      gb.setAttribute("title", label);
    }
  }
  applyGlass(glassStored());

  document.addEventListener("DOMContentLoaded", function () {
    apply(root.getAttribute("data-theme") || system());
    applyGlass(root.getAttribute("data-glass") === "on");
    var gbtn = document.getElementById("glassBtn");
    if (gbtn) gbtn.addEventListener("click", function () {
      var next = root.getAttribute("data-glass") !== "on";
      try { localStorage.setItem(GKEY, next ? "on" : "off"); } catch (e) { /* private mode */ }
      applyGlass(next);
    });
    var btn = document.getElementById("themeBtn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      try { localStorage.setItem(KEY, next); } catch (e) { /* private mode */ }
      apply(next);
    });
  });

  // Follow the OS setting until the user picks a theme manually.
  if (media && media.addEventListener) {
    media.addEventListener("change", function () { if (!stored()) apply(system()); });
  }

  // Light follows the pointer over glass surfaces (skipped for touch and reduced motion).
  document.addEventListener("DOMContentLoaded", function () {
    if (!window.matchMedia || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var SEL = ".card, .group, .hero-note, .stat-card, .review-footer, .device-choice";
    var current = null, queued = null;
    function frame() {
      var ev = queued; queued = null;
      if (!ev) return;
      if (root.getAttribute("data-glass") !== "on") return;
      var el = ev.target.closest ? ev.target.closest(SEL) : null;
      if (current && current !== el) current.style.setProperty("--lit", "0");
      current = el;
      if (!el) return;
      var r = el.getBoundingClientRect();
      el.style.setProperty("--px", (ev.clientX - r.left) + "px");
      el.style.setProperty("--py", (ev.clientY - r.top) + "px");
      el.style.setProperty("--lit", "1");
    }
    document.addEventListener("pointermove", function (ev) {
      if (ev.pointerType === "touch") return;
      var first = !queued;
      queued = ev;
      if (first) requestAnimationFrame(frame);
    }, { passive: true });
    document.addEventListener("pointerleave", function () {
      if (current) current.style.setProperty("--lit", "0");
      current = null;
    });
  });
})();
