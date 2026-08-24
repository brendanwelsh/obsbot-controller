// GPV-exact controller renderer.
//
// Reproduces gamepadviewer.com's DOM (data-name attributes, class hooks) and
// runtime behavior (`pressed` classes, inline trigger opacity, margin-driven
// stick travel with 3D tilt) so GamepadViewer custom CSS skins work verbatim.
// Input is this app's /state JSON (SDL joystick order), translated to the
// W3C standard-gamepad layout GPV expects.
(function () {
  "use strict";

  const TEMPLATE = `
<div class="triggers">
  <span class="trigger left" data-name="button-left-shoulder-bottom"></span>
  <span class="trigger right" data-name="button-right-shoulder-bottom"></span>
  <span class="trigger-button left" data-name="button-left-shoulder-bottom-digital"></span>
  <span class="trigger-button right" data-name="button-right-shoulder-bottom-digital"></span>
  <span class="clear"></span>
</div>
<div class="bumpers">
  <span class="bumper left" data-name="button-left-shoulder-top"></span>
  <span class="bumper right" data-name="button-right-shoulder-top"></span>
  <span class="clear"></span>
</div>
<div class="touchpad" data-name="touch-pad"></div>
<div class="quadrant p0"></div>
<div class="meta" data-name="button-meta"></div>
<div class="arrows">
  <span class="back" data-name="button-select"></span>
  <span class="start" data-name="button-start"></span>
  <span class="clear"></span>
</div>
<div class="abxy">
  <span class="button a" data-name="button-1"></span>
  <span class="button b" data-name="button-2"></span>
  <span class="button x" data-name="button-3"></span>
  <span class="button y" data-name="button-4"></span>
</div>
<div class="sticks">
  <span class="stick left" data-name="stick-1"></span>
  <span class="stick right" data-name="stick-2"></span>
</div>
<div class="wheels">
  <span class="wheel left" data-name="stick-1-wheel"></span>
  <span class="wheel right" data-name="stick-2-wheel"></span>
</div>
<div class="dpad">
  <span class="face up" data-name="button-dpad-top"></span>
  <span class="face down" data-name="button-dpad-bottom"></span>
  <span class="face left" data-name="button-dpad-left"></span>
  <span class="face right" data-name="button-dpad-right"></span>
</div>
<div class="fstick" data-name="arcade-stick"></div>`;

  // data-name -> SDL raw button index
  const BUTTON_MAP = {
    "button-1": 0, "button-2": 1, "button-3": 2, "button-4": 3,
    "button-left-shoulder-top": 9, "button-right-shoulder-top": 10,
    "button-select": 4, "button-start": 6, "button-meta": 5,
    "stick-1": 7, "stick-2": 8,
    "button-dpad-top": 11, "button-dpad-bottom": 12,
    "button-dpad-left": 13, "button-dpad-right": 14,
    "touch-pad": 15,
  };
  const STICK_OFFSET = 22;   // px, GPV default (soffset)
  const STICK_TILT = 22;     // deg, GPV default curve
  const STICK_DEADZONE = 0.25;
  const trig = (v) => Math.max(0, Math.min(1, ((v === undefined ? -1 : v) + 1) / 2));

  function Renderer(container) {
    this.root = document.createElement("div");
    this.root.className = "controller custom disconnected";
    this.root.innerHTML = TEMPLATE;
    container.appendChild(this.root);
    this.container = container;
    this.els = {};
    this.root.querySelectorAll("[data-name]").forEach((el) => {
      this.els[el.getAttribute("data-name")] = el;
    });
    this.link = document.createElement("link");
    this.link.rel = "stylesheet";
    this.link.id = "skin-css";
    document.head.appendChild(this.link);
    window.addEventListener("resize", () => this.fit());
  }

  Renderer.prototype.setSkin = function (cssUrl, done, onError) {
    const self = this;
    this.link.onload = function () {
      // double rAF: let layout settle before measuring for fit
      requestAnimationFrame(() => requestAnimationFrame(() => {
        self.fit();
        if (done) done();
      }));
    };
    this.link.onerror = function () {
      if (onError) onError(cssUrl);
    };
    if (this.link.href !== new URL(cssUrl, location.href).href) {
      this.link.href = cssUrl;   // in-place swap, no navigation
    } else if (done) {
      this.fit();
      done();
    }
  };

  Renderer.prototype.fit = function () {
    // GPV base centers .controller with translate(-50%,-50%); fold the
    // fit-to-frame scale into that same transform.
    const c = this.root;
    const box = this.container.getBoundingClientRect();
    c.style.transform = "translate(-50%, -50%)";
    const w = c.offsetWidth || 1;
    const h = c.offsetHeight || 1;
    let scale = Math.min(box.width / w, box.height / h);
    if (!isFinite(scale) || scale <= 0) scale = 1;
    // Never upscale here: the embedding page scales the whole virtual
    // viewport, and upscaling twice softens raster (PNG) skins.
    scale = Math.min(scale, 1);
    c.style.transform = `translate(-50%, -50%) scale(${scale})`;
  };

  // Nintendo-layout pads report the face buttons in a different order than
  // the positional convention skins are drawn against.
  function applyFaceSwap(buttons, swap) {
    if (!swap || buttons.length < 4) return buttons;
    const out = buttons.slice();
    out[0] = buttons[1]; out[1] = buttons[0];
    out[2] = buttons[3]; out[3] = buttons[2];
    return out;
  }
  window.gpvFaceSwap = applyFaceSwap;

  Renderer.prototype.update = function (state) {
    const b = applyFaceSwap(state.raw_buttons || [],
                            state.config && state.config.face_swap_ab_xy);
    const a = state.raw_axes || [];
    this.root.classList.toggle("disconnected", !state.connected);
    for (const [name, idx] of Object.entries(BUTTON_MAP)) {
      const el = this.els[name];
      if (el) el.classList.toggle("pressed", !!b[idx]);
    }
    // analog triggers: inline opacity = value (GPV behavior)
    const lt = trig(a[4]), rt = trig(a[5]);
    this.els["button-left-shoulder-bottom"].style.opacity = lt;
    this.els["button-right-shoulder-bottom"].style.opacity = rt;
    this.els["button-left-shoulder-bottom-digital"]
      .classList.toggle("pressed", lt > 0.1);
    this.els["button-right-shoulder-bottom-digital"]
      .classList.toggle("pressed", rt > 0.1);
    // sticks: margin travel + 3D tilt (GPV behavior)
    this._stick("stick-1", a[0] || 0, a[1] || 0);
    this._stick("stick-2", a[2] || 0, a[3] || 0);
  };

  Renderer.prototype._stick = function (name, x, y) {
    const el = this.els[name];
    if (!el) return;
    if (Math.hypot(x, y) < STICK_DEADZONE) { x = 0; y = 0; }
    el.style.marginLeft = Math.round(x * STICK_OFFSET) + "px";
    el.style.marginTop = Math.round(y * STICK_OFFSET) + "px";
    el.style.transform =
      `rotateX(${-y * STICK_TILT}deg) rotateY(${x * STICK_TILT}deg)`;
  };

  // action-label support: resolve the DOM element an input maps to
  const SDL_TO_NAME = {};
  for (const [name, idx] of Object.entries(BUTTON_MAP)) SDL_TO_NAME[idx] = name;
  const AXIS_TO_NAME = {
    0: "stick-1", 1: "stick-1", 2: "stick-2", 3: "stick-2",
    4: "button-left-shoulder-bottom", 5: "button-right-shoulder-bottom",
  };

  Renderer.prototype.elementForButton = function (sdlIndex) {
    return this.els[SDL_TO_NAME[sdlIndex]] || null;
  };
  Renderer.prototype.elementForAxis = function (axisIndex) {
    return this.els[AXIS_TO_NAME[axisIndex]] || null;
  };
  Renderer.prototype.controllerEl = function () {
    return this.root;
  };

  window.GPVRenderer = Renderer;
})();
