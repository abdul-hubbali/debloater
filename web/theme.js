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

  // No saved choice: detect the OS mode on launch and keep following it.
  apply(stored() || system());

  document.addEventListener("DOMContentLoaded", function () {
    apply(root.getAttribute("data-theme") || system());
    var btn = document.getElementById("themeBtn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      try { localStorage.setItem(KEY, next); } catch (e) { /* private mode */ }
      apply(next);
    });
  });

  // Follow OS changes until the user picks a theme manually.
  if (media && media.addEventListener) {
    media.addEventListener("change", function () { if (!stored()) apply(system()); });
  }
})();
