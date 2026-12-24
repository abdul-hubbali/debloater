/* The layered-phone figure on the Connect screen.

   A line drawing in the spirit of Hairline's isometric figures: filled plates (so
   a plate hides what is behind it), hairline strokes, one lit layer. Moving across
   the figure opens the gap between layers; moving down picks a layer. With no
   pointer it walks itself through the layers, and holds still under
   prefers-reduced-motion. It only sets SVG attributes (the CSP forbids inline
   styles); colours come from the .fg-* classes in style.css. */
(function () {
  "use strict";

  var NS = "http://www.w3.org/2000/svg";
  var VIEW = { w: 400, h: 320, cx: 200, cy: 236, s: 1.3 };
  var K = 0.866; // cos 30 degrees
  // Bottom to top. The preinstalled layer is the one this tool reviews.
  var LAYERS = [
    { name: "system", note: "protected, never offered" },
    { name: "preinstalled apps", note: "reviewed by you" },
    { name: "your apps", note: "left alone" },
    { name: "screen", note: "" }
  ];
  var REVIEWED = 1;
  var TOUR = [1, 2, 3, 2, 1, 0];
  // Layers above the picked one rise by this much so its face is clear of them.
  var LIFT_MIN = 34, LIFT_RANGE = 22;

  function iso(x, y, z) {
    var px = VIEW.cx + (x - y) * K * VIEW.s;
    var py = VIEW.cy + (x + y) * 0.5 * VIEW.s - z;
    return px.toFixed(1) + "," + py.toFixed(1);
  }
  function poly(points, z) {
    return "M" + points.map(function (p) { return iso(p[0], p[1], z); }).join("L") + "Z";
  }
  function seg(x0, y0, x1, y1, z) {
    return "M" + iso(x0, y0, z) + "L" + iso(x1, y1, z);
  }
  function box(cx, cy, w, h) {
    return [[cx - w / 2, cy - h / 2], [cx + w / 2, cy - h / 2], [cx + w / 2, cy + h / 2], [cx - w / 2, cy + h / 2]];
  }
  function chamfer(x0, y0, x1, y1, c) {
    return [[x0 + c, y0], [x1 - c, y0], [x1, y0 + c], [x1, y1 - c], [x1 - c, y1], [x0 + c, y1], [x0, y1 - c], [x0, y0 + c]];
  }

  var TILE_COLS = [-20, 0, 20];
  var TILE_ROWS = [-42, -21, 0, 21, 42];
  var STRUCK = [[0, 0], [1, 2], [2, 1], [4, 2], [3, 0]]; // [row, col] tiles crossed out in the reviewed layer

  function tiles(z, size) {
    var d = "";
    TILE_ROWS.forEach(function (y) {
      TILE_COLS.forEach(function (x) { d += poly(box(x, y, size, size), z); });
    });
    return d;
  }
  function strikes(z, size) {
    var h = size * 0.3; // a short minus inside each tile
    return STRUCK.map(function (rc) {
      var x = TILE_COLS[rc[1]], y = TILE_ROWS[rc[0]];
      return seg(x - h, y + h, x + h, y - h, z);
    }).join("");
  }
  function details(index, z) {
    if (index === 3) { // screen: camera notch, text rows, one card
      return poly(box(0, -52, 16, 3), z) + seg(-24, -38, 24, -38, z) + seg(-24, -30, 10, -30, z) +
        seg(-24, -22, 18, -22, z) + poly(box(0, 20, 48, 52), z);
    }
    if (index === 2) { return tiles(z, 10) + poly(box(0, 52, 36, 4), z); }
    if (index === 1) { return tiles(z, 10) + poly(box(0, 52, 36, 4), z); }
    var d = poly(box(0, 0, 30, 30), z) + poly(box(0, 0, 14, 14), z); // system: a chip with pins
    [-10, 0, 10].forEach(function (k) {
      d += seg(k, -15, k, -23, z) + seg(k, 15, k, 23, z) + seg(-15, k, -23, k, z) + seg(15, k, 23, k, z);
    });
    return d + seg(-24, 42, 24, 42, z) + seg(-24, 50, 8, 50, z);
  }

  // Pure geometry for one pose. state: { gap, lift, sel }.
  function frame(state) {
    var layers = [];
    var top = 3 * state.gap + (state.sel < 3 ? state.lift : 0);
    for (var i = 0; i < LAYERS.length; i++) {
      var z = i * state.gap + (i > state.sel ? state.lift : 0);
      layers.push({
        plate: poly(chamfer(-32, -60, 32, 60, 7), z),
        detail: details(i, z),
        strike: i === REVIEWED ? strikes(z, 10) : "",
        plateRole: i === state.sel ? "hi" : "edge",
        detailRole: i === state.sel ? "hi" : (Math.abs(i - state.sel) === 1 ? "mid" : "lo")
      });
    }
    var conn = "";
    [[-32, -60], [32, -60], [32, 60], [-32, 60]].forEach(function (c) { conn += "M" + iso(c[0], c[1], 0) + "L" + iso(c[0], c[1], top); });
    return { layers: layers, connectors: conn };
  }

  function caption(sel) {
    var layer = LAYERS[sel];
    return layer.note ? layer.name + " \u00b7 " + layer.note : layer.name;
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { frame: frame, caption: caption, LAYERS: LAYERS, VIEW: VIEW };
  }
  if (typeof document === "undefined") return;

  function make(tag, attrs, parent) {
    var el = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    if (parent) parent.appendChild(el);
    return el;
  }

  function mount(host) {
    var captionEl = host.parentNode.querySelector("[data-figure-caption]");
    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var svg = make("svg", { viewBox: "0 0 " + VIEW.w + " " + VIEW.h, "aria-hidden": "true", focusable: "false" }, host);
    var conn = make("path", { "class": "fg fg-lo fg-dash" }, svg);
    var parts = LAYERS.map(function () {
      var g = make("g", {}, svg);
      return {
        plate: make("path", { "class": "fg fg-plate" }, g),
        detail: make("path", { "class": "fg" }, g),
        strike: make("path", { "class": "fg" }, g)
      };
    });

    var cur = { gap: 20, lift: 44, vGap: 0, vLift: 0, sel: REVIEWED };
    var tgt = { gap: 20, lift: 44 };
    var playing = !reduce;
    var running = false;
    var visible = true;
    var resume = 0;
    var shown = -1;
    var last = 0;

    function paint() {
      var f = frame(cur);
      conn.setAttribute("d", f.connectors);
      f.layers.forEach(function (layer, i) {
        var p = parts[i];
        p.plate.setAttribute("d", layer.plate);
        p.plate.setAttribute("class", "fg fg-plate fg-" + layer.plateRole);
        p.detail.setAttribute("d", layer.detail);
        p.detail.setAttribute("class", "fg fg-" + layer.detailRole);
        p.strike.setAttribute("d", layer.strike);
        p.strike.setAttribute("class", "fg fg-" + (i === cur.sel ? "hi" : "lo"));
      });
      if (shown !== cur.sel) {
        shown = cur.sel;
        var text = caption(cur.sel);
        if (captionEl) captionEl.textContent = text;
        host.setAttribute("aria-label", "Phone shown in layers: " + text);
      }
    }

    function aim(u, v) {
      u = Math.max(0, Math.min(1, u));
      v = Math.max(0, Math.min(1, v));
      cur.sel = Math.max(0, Math.min(3, 3 - Math.floor(v * 4)));
      tgt.gap = 8 + 24 * u;
      tgt.lift = cur.sel === 3 ? 0 : LIFT_MIN + LIFT_RANGE * u;
      kick();
    }

    function step(now) {
      var dt = Math.min(48, now - (last || now));
      last = now;
      if (playing) {
        var t = now / 1000;
        cur.sel = TOUR[Math.floor(t / 2.2) % TOUR.length];
        var u = 0.5 + 0.5 * Math.sin(t * 0.9);
        tgt.gap = 14 + 14 * u;
        tgt.lift = cur.sel === 3 ? 0 : LIFT_MIN + 12 * u;
      }
      var f = dt / 16.7;
      cur.vGap = (cur.vGap + (tgt.gap - cur.gap) * 0.16 * f) * Math.pow(0.74, f);
      cur.vLift = (cur.vLift + (tgt.lift - cur.lift) * 0.16 * f) * Math.pow(0.74, f);
      cur.gap += cur.vGap * f;
      cur.lift += cur.vLift * f;
      paint();
      var settled = Math.abs(tgt.gap - cur.gap) < 0.05 && Math.abs(tgt.lift - cur.lift) < 0.05 &&
        Math.abs(cur.vGap) < 0.05 && Math.abs(cur.vLift) < 0.05;
      if (visible && !document.hidden && (playing || !settled)) {
        requestAnimationFrame(step);
      } else {
        running = false;
        last = 0;
      }
    }
    function kick() {
      if (running || !visible || document.hidden) return;
      running = true;
      requestAnimationFrame(step);
    }

    function hold() { playing = false; window.clearTimeout(resume); }
    function release() {
      window.clearTimeout(resume);
      if (reduce) return;
      resume = window.setTimeout(function () { playing = true; kick(); }, 900);
    }

    host.addEventListener("pointerenter", hold);
    host.addEventListener("pointermove", function (e) {
      var r = host.getBoundingClientRect();
      hold();
      aim((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
    });
    host.addEventListener("pointerleave", release);
    host.addEventListener("focus", hold);
    host.addEventListener("blur", release);
    host.addEventListener("keydown", function (e) {
      var handled = true;
      var u = (tgt.gap - 8) / 24;
      if (e.key === "ArrowUp") cur.sel = Math.min(3, cur.sel + 1);
      else if (e.key === "ArrowDown") cur.sel = Math.max(0, cur.sel - 1);
      else if (e.key === "ArrowRight") u = Math.min(1, u + 0.25);
      else if (e.key === "ArrowLeft") u = Math.max(0, u - 0.25);
      else handled = false;
      if (!handled) return;
      e.preventDefault();
      hold();
      tgt.gap = 8 + 24 * u;
      tgt.lift = cur.sel === 3 ? 0 : LIFT_MIN + LIFT_RANGE * u;
      kick();
    });
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) {
        visible = entries[0].isIntersecting;
        if (visible) kick();
      }).observe(host);
    }
    document.addEventListener("visibilitychange", function () { if (!document.hidden) kick(); });

    paint();
    if (playing) kick();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var hosts = document.querySelectorAll("[data-figure=\"layers\"]");
    for (var i = 0; i < hosts.length; i++) mount(hosts[i]);
  });
})();
