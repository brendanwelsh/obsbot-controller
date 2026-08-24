// OBSBOT Controller dashboard.
// Single source of truth: GET /state (polled), POST /control (commands).
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const post = (cmd, arg) => fetch("/control", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cmd, arg }),
  }).catch(() => {});

  let toastTimer = null;
  function toast(msg, bad) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    el.classList.toggle("bad", !!bad);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
  }

  const BTN_STD = {0:"A/South",1:"B/East",2:"X/West",3:"Y/North",4:"Select",
    5:"Home",6:"Start",7:"L3",8:"R3",9:"LB",10:"RB",11:"D-Up",12:"D-Down",
    13:"D-Left",14:"D-Right"};
  const BTN_NIN = {0:"B (south)",1:"A (east)",2:"Y (west)",3:"X (north)",
    4:"Select/-",5:"Home",6:"Start/+",7:"L3",8:"R3",9:"L",10:"R",11:"D-Up",
    12:"D-Down",13:"D-Left",14:"D-Right"};
  const BTN_PS = {0:"Cross",1:"Circle",2:"Square",3:"Triangle",4:"Create",
    5:"PS",6:"Options",7:"L3",8:"R3",9:"L1",10:"R1",11:"D-Up",12:"D-Down",
    13:"D-Left",14:"D-Right"};
  const AXIS_NAMES = {0:"LStick X",1:"LStick Y",2:"RStick X",3:"RStick Y",
    4:"L2/LT",5:"R2/RT"};
  const AXIS_PS = {0:"LStick X",1:"LStick Y",2:"RStick X",3:"RStick Y",
    4:"L2",5:"R2"};
  const AXIS_NIN = {0:"LStick X",1:"LStick Y",2:"RStick X",3:"RStick Y",
    4:"ZL",5:"ZR"};
  const isPlaystation = (n) =>
    /dualsense|dualshock|playstation|\bps[45]\b|wireless controller/i.test(n || "");
  // Button/axis names follow the printing on the connected pad, so the map
  // matches what the user is actually looking at.
  function padNames(name) {
    if (isPlaystation(name)) return { btn: BTN_PS, axis: AXIS_PS };
    if (isNintendo(name)) return { btn: BTN_NIN, axis: AXIS_NIN };
    return { btn: BTN_STD, axis: AXIS_NAMES };
  }
  const ACTIONS = {
    pan:"Pan", tilt:"Tilt", zoom:"Zoom", zoom_in_trigger:"Zoom in (analog)",
    zoom_out_trigger:"Zoom out (analog)", recenter:"Reset",
    gimbal_home:"Center pan/tilt", zoom_home:"Reset zoom",
    ai_toggle:"Tracking on/off", sleep_toggle:"Sleep / wake",
    slow:"Precision (hold)", fast:"Turbo (hold)", zoom_full_in:"Zoom to max",
    zoom_full_out:"Zoom to min", speed_up:"Gimbal speed +",
    speed_down:"Gimbal speed −", preset_1:"Preset 1",
    preset_2:"Preset 2", preset_3:"Preset 3", zoom_in:"Zoom in",
    zoom_out:"Zoom out"};
  const AI_LABELS = {
    "human-normal":"person, normal", "human-auto-view":"person, auto view",
    "human-close-up":"person, close-up", "human-half-body":"upper body",
    "human-full-body":"full body", "human-headless":"headless",
    "human-lower-body":"lower body", "animal-normal":"pet",
    "animal-auto-view":"pet, auto view", "animal-close-up":"pet, close-up"};
  const isNintendo = (n) => /nintendo|switch|8bitdo|snes/i.test(n || "");

  // ---------- tabs + collapsible sections ----------
  // (tabs are hidden in the full-page layout; every panel is always visible)
  for (const h of document.querySelectorAll(".sect-h")) {
    h.onclick = () => h.closest(".sect").classList.toggle("collapsed");
  }

  // ---------- settings drawer ----------
  $("settings-btn").onclick = () => $("settings-drawer").classList.toggle("hidden");
  $("settings-close").onclick = () => $("settings-drawer").classList.add("hidden");

  // ---------- viewer scaling ----------
  const VIEW_W = 1000, VIEW_H = 836;
  function fitViewer() {
    const box = $("viewer-box"), frame = $("viewer-frame");
    if (!box || !frame || !box.clientWidth) return;
    const s = Math.min(box.clientWidth / VIEW_W, box.clientHeight / VIEW_H);
    frame.style.transform = `scale(${s})`;
  }
  window.addEventListener("resize", fitViewer);
  new ResizeObserver(fitViewer).observe($("viewer-box"));
  fitViewer();

  const viewerWin = () => $("viewer-frame").contentWindow;
  function toggleKeys() {
    try {
      const d = $("viewer-frame").contentDocument;
      d.getElementById("keys-toggle").click();
      const on = d.getElementById("keys-toggle").textContent === "Hide keys";
      $("keys-btn").classList.toggle("on", on);
      toast(on ? "Control labels shown" : "Control labels hidden");
    } catch (e) { toast("Viewer still loading", true); }
  }
  $("keys-btn").onclick = toggleKeys;
  $("keys-btn2").onclick = toggleKeys;

  // Skin: auto-matches the connected pad; this is the manual override and
  // it drives the viewer's own picker so both stay in sync.
  let skinsFilled = false;
  fetch("/skins-list").then((r) => r.json()).then((list) => {
    $("skin-select").innerHTML =
      '<option value="">Skin: auto-match controller</option>' +
      list.map((s) => `<option value="${s.id}">${s.name}</option>`).join("");
    skinsFilled = true;
    const saved = localStorage.getItem("gpv_skin");
    if (saved) $("skin-select").value = saved;
  }).catch(() => {});
  $("skin-select").onchange = () => {
    const v = $("skin-select").value;
    try {
      const d = $("viewer-frame").contentDocument;
      const sel = d.getElementById("skinsel");
      sel.value = v;
      sel.dispatchEvent(new d.defaultView.Event("change"));
      toast(v ? "Skin: " + $("skin-select").selectedOptions[0].textContent
              : "Skin follows the connected controller");
    } catch (e) { toast("Viewer still loading", true); }
  };

  // ---------- preview ----------
  const video = $("preview"), previewMsg = $("preview-msg");
  const deviceSel = $("preview-device"), previewBtn = $("preview-toggle");
  let stream = null;

  async function listCameras() {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const cams = devices.filter((d) => d.kind === "videoinput");
      deviceSel.innerHTML = cams.map((c, i) =>
        `<option value="${c.deviceId}">${c.label || "Camera " + (i + 1)}</option>`
      ).join("");
      const want = cams.find((c) => /obsbot/i.test(c.label)
                                 && !/virtual/i.test(c.label));
      if (want) deviceSel.value = want.deviceId;
    } catch (e) { /* needs permission first */ }
  }

  async function startPreview() {
    try {
      const [rw, rh] = ($("preview-res").value || "1920x1080")
        .split("x").map(Number);
      const c = { width: { ideal: rw }, height: { ideal: rh },
                  frameRate: { ideal: 30 } };
      if (deviceSel.value) c.deviceId = { exact: deviceSel.value };
      stream = await navigator.mediaDevices.getUserMedia({ video: c });
      video.srcObject = stream;
      previewMsg.classList.add("hidden");
      previewBtn.classList.add("on");
      video.onloadedmetadata = () => {
        const t = stream.getVideoTracks()[0];
        const st = t ? t.getSettings() : {};
        $("preview-info").textContent = `${video.videoWidth}x${video.videoHeight}`
          + (st.frameRate ? ` @ ${Math.round(st.frameRate)}fps` : "");
      };
      await listCameras();
    } catch (e) {
      previewMsg.classList.remove("hidden");
      previewMsg.textContent = "Preview unavailable: " + e.message;
    }
  }
  function stopPreview() {
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
    previewMsg.classList.remove("hidden");
    previewMsg.textContent = "Press ▶ to start the preview";
    previewBtn.classList.remove("on");
    $("preview-info").textContent = "";
  }
  previewBtn.onclick = () => (stream ? stopPreview() : startPreview());
  const restart = () => { if (stream) { stopPreview(); startPreview(); } };
  deviceSel.onchange = restart;
  $("preview-res").onchange = restart;
  listCameras();

  function grabFrame(quality, fullRes) {
    if (!stream || !video.videoWidth) return Promise.resolve(null);
    const c = $("grab-canvas");
    const w = fullRes ? video.videoWidth : 480;
    c.width = w;
    c.height = Math.round(w * video.videoHeight / video.videoWidth);
    c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
    return new Promise((res) => c.toBlob(res, "image/jpeg", quality || 0.8));
  }

  $("snapshot-btn").onclick = async () => {
    const blob = await grabFrame(0.95, true);
    if (!blob) return toast("Start the preview first", true);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `obsbot-${new Date().toISOString().replace(/[:.]/g, "-")}.jpg`;
    document.body.appendChild(a); a.click(); a.remove();
    toast(`Saved ${video.videoWidth}x${video.videoHeight} still`);
    setTimeout(() => URL.revokeObjectURL(url), 20000);
  };

  // ---------- gimbal pad ----------
  const joy = $("joystick"), knob = $("joy-knob");
  let joyVec = [0, 0], joyTimer = null, joyPointer = null;
  const sendMove = () => post("ui_move", joyVec);
  joy.addEventListener("pointerdown", (e) => {
    if (joyPointer !== null) return;
    joyPointer = e.pointerId;
    joy.setPointerCapture(e.pointerId);
    joy.classList.add("active");
    const r = joy.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const radius = r.width / 2 - 20;
    const move = (ev) => {
      if (ev.pointerId !== joyPointer) return;
      let dx = ev.clientX - cx, dy = ev.clientY - cy;
      const len = Math.hypot(dx, dy);
      if (len > radius) { dx *= radius / len; dy *= radius / len; }
      knob.style.transform =
        `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px))`;
      joyVec = [+(dx / radius).toFixed(3), +(dy / radius).toFixed(3)];
    };
    move(e); sendMove();
    if (joyTimer) clearInterval(joyTimer);
    joyTimer = setInterval(sendMove, 66);
    const up = (ev) => {
      if (ev.pointerId !== joyPointer) return;
      joyPointer = null;
      clearInterval(joyTimer); joyTimer = null;
      joy.classList.remove("active");
      knob.style.transform = "translate(-50%, -50%)";
      joyVec = [0, 0]; sendMove();
      joy.removeEventListener("pointermove", move);
      joy.removeEventListener("pointerup", up);
      joy.removeEventListener("pointercancel", up);
    };
    joy.addEventListener("pointermove", move);
    joy.addEventListener("pointerup", up);
    joy.addEventListener("pointercancel", up);
  });
  for (const b of document.querySelectorAll(".padarrow")) {
    const dx = +b.dataset.dx * 0.7, dy = +b.dataset.dy * 0.7;
    b.addEventListener("pointerdown", (e) => {
      e.preventDefault(); post("ui_move", [dx, dy]);
    });
    const stop = () => post("ui_move", [0, 0]);
    b.addEventListener("pointerup", stop);
    b.addEventListener("pointerleave", stop);
  }

  // ---------- zoom ----------
  function hold(el, cmd, down, up) {
    el.addEventListener("pointerdown", (e) => { e.preventDefault();
                                                post(cmd, down); });
    const stop = () => post(cmd, up);
    el.addEventListener("pointerup", stop);
    el.addEventListener("pointerleave", stop);
  }
  hold($("zoom-in-btn"), "ui_zoom", 0.8, 0);
  hold($("zoom-out-btn"), "ui_zoom", -0.8, 0);
  let zoomBusy = 0;
  $("zoom-slider").addEventListener("input", () => { zoomBusy = Date.now(); });
  $("zoom-slider").addEventListener("change", () => {
    zoomBusy = Date.now();
    post("set_zoom", parseInt($("zoom-slider").value, 10));
  });
  $("zoom-num").addEventListener("change", () => {
    const r = Math.max(1, Math.min(2, parseFloat($("zoom-num").value) || 1));
    zoomBusy = Date.now();
    post("set_zoom", Math.round((r - 1) * 100));
  });
  $("seg-fov").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    zoomBusy = Date.now();
    post("set_zoom", parseInt(b.dataset.z, 10));
    toast("Zoom: " + b.textContent.trim());
  };

  // ---------- top-level actions ----------
  $("recenter-btn").onclick = () => { post("recenter"); toast("Reset"); };
  $("reset-all-btn").onclick = () => { post("recenter"); toast("Reset"); };
  $("pt-home-btn").onclick = () => { post("gimbal_home"); toast("Centered"); };
  $("zoom-home-btn").onclick = () => { post("zoom_home"); toast("Zoom 1x"); };
  $("sleep-btn").onclick = () => post("sleep_toggle");
  let controlOn = true;
  function setControl(on) {
    controlOn = on;
    post("control_enable", on);
    toast(on ? "Camera control resumed"
             : "Control PAUSED — the app is not touching the camera", !on);
  }
  $("control-check").onchange = () => setControl($("control-check").checked);
  // Esc is the panic key: kill control instantly from anywhere on the page.
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") setControl(false);
  });
  function paintControl(on) {
    $("control-check").checked = on;
    $("control-toggle").classList.toggle("off", !on);
    $("control-label").textContent = on ? "Camera control" : "CONTROL OFF";
  }
  $("aitest-btn").onclick = () => {
    post("ai_test");
    toast("Testing tracking — stay in frame and move for 20s");
  };
  $("calibrate-btn").onclick = () => {
    post("calibrate", "start");
    calGrace = Date.now() + 2500;
    $("cal-modal").classList.remove("hidden");
    $("settings-drawer").classList.add("hidden");
  };
  $("cal-cancel").onclick = () => {
    post("calibrate", "cancel");
    $("cal-modal").classList.add("hidden");
  };
  let calGrace = 0;

  // ---------- AI tracking controls ----------
  function segSet(id, value) {
    for (const b of document.querySelectorAll(`#${id} button`)) {
      b.classList.toggle("on", value !== null && b.dataset.v === value);
    }
  }
  let lastAiMode = "human-normal";
  $("seg-track").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.v === "on") {
      post("ai_mode", lastAiMode);
      toast("Tracking on — the camera will follow you");
    } else {
      post("ai_toggle");
      toast("Tracking off — controller has full control");
    }
    // do not light the button here: the poll loop sets it from the
    // camera's own reported state, so the UI can't claim something
    // the camera didn't do.
  };
  $("seg-workmode").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    post("ai_work_mode", parseInt(b.dataset.v, 10));
    toast("AI mode " + b.dataset.v + " — watch what the camera does");
  };

  // ---------- presets ----------
  const presetsEl = $("presets");
  const bust = { 1: Date.now(), 2: Date.now(), 3: Date.now() };
  let presetKey = "";
  async function savePreset(slot) {
    await post("preset_save", slot);
    const blob = await grabFrame(0.7);
    if (blob) {
      await fetch(`/preset-thumb/${slot}`, { method: "POST", body: blob })
        .catch(() => {});
      bust[slot] = Date.now();
      presetKey = "";
      toast(`Preset ${slot} saved`);
    } else {
      toast(`Preset ${slot} saved (start preview for a thumbnail)`);
    }
  }
  function renderPresets(presets, recalling) {
    const key = JSON.stringify([presets, recalling, bust]);
    if (key === presetKey) return;
    presetKey = key;
    presetsEl.innerHTML = "";
    for (let slot = 1; slot <= 3; slot++) {
      const p = presets[String(slot)];
      const tile = document.createElement("div");
      tile.className = "preset" + (p ? "" : " empty")
                     + (recalling ? " recalling" : "");
      tile.innerHTML = (p
        ? `<img class="thumb" src="/preset-thumb/${slot}.jpg?t=${bust[slot]}"
             onerror="this.style.visibility='hidden'">`
        : `<div class="thumb none">+</div>`)
        + `<div class="meta"><div class="title">${
             p ? (p.name || "Preset " + slot) : "Preset " + slot}</div>`
        + `<div class="pose">${p ? `${p.pan}° ${p.tilt}° z${p.zoom}`
                                 : "empty"}</div></div>`;
      const save = document.createElement("button");
      save.className = "save";
      save.textContent = "SET";
      save.title = "Save the current shot here";
      save.onclick = (e) => { e.stopPropagation(); savePreset(slot); };
      tile.appendChild(save);
      tile.onclick = () => {
        if (p) { post("preset_recall", slot); toast(`Preset ${slot}`); }
        else toast(`Preset ${slot} is empty — press SET to store this shot`,
                   true);
      };
      presetsEl.appendChild(tile);
    }
  }

  // ---------- image controls ----------
  const imgGrid = $("img-grid");
  let imgBuilt = "", imgTouched = 0;
  function buildImage(image) {
    const key = Object.keys(image).join(",");
    if (key === imgBuilt) return;
    imgBuilt = key;
    imgGrid.classList.remove("muted", "small");
    imgGrid.innerHTML = "";
    for (const [name, p] of Object.entries(image)) {
      const row = document.createElement("div");
      row.className = "img-row";
      row.innerHTML =
        `<label>${name.replace(/_/g, " ")}</label>
         <input type="range" min="${p.min}" max="${p.max}"
                step="${p.step || 1}" value="${p.value}" id="img-${name}">
         <span class="val" id="imgv-${name}">${p.value}</span>` +
        (p.can_auto ? `<label class="auto"><input type="checkbox"
             id="imga-${name}" ${p.auto ? "checked" : ""}>auto</label>`
                    : `<span></span>`);
      imgGrid.appendChild(row);
      row.querySelector("input[type=range]").addEventListener("input", (e) => {
        $("imgv-" + name).textContent = e.target.value;
        imgTouched = Date.now();
        post("set_image", { prop: name, value: parseInt(e.target.value, 10) });
        const a = $("imga-" + name);
        if (a && a.checked) a.checked = false;
      });
      const auto = row.querySelector("input[type=checkbox]");
      if (auto) auto.addEventListener("change", () => {
        imgTouched = Date.now();
        post("image_auto", { prop: name, auto: auto.checked });
      });
    }
  }
  function syncImage(image) {
    if (Date.now() - imgTouched < 1500) return;
    for (const [name, p] of Object.entries(image)) {
      const s = $("img-" + name);
      if (s && document.activeElement !== s && +s.value !== p.value) {
        s.value = p.value;
        $("imgv-" + name).textContent = p.value;
      }
      const a = $("imga-" + name);
      if (a && a.checked !== p.auto) a.checked = p.auto;
    }
  }
  // ---------- measured tone calibration ----------
  // Gray-world on the brightest unsaturated pixels: a whole-frame average is
  // fooled by a strongly coloured scene, whereas near-white surfaces carry
  // the illuminant. Saturated (blown) pixels are excluded.
  function sampleFrame() {
    if (!stream || !video.videoWidth) return null;
    const c = $("grab-canvas");
    c.width = 320;
    c.height = Math.round(320 * video.videoHeight / video.videoWidth);
    const x = c.getContext("2d", { willReadFrequently: true });
    x.drawImage(video, 0, 0, c.width, c.height);
    const d = x.getImageData(0, 0, c.width, c.height).data;
    const px = [];
    let lumaSum = 0, n = 0;
    for (let i = 0; i < d.length; i += 4) {
      const r = d[i], g = d[i + 1], b = d[i + 2];
      const l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
      lumaSum += l; n++;
      if (r < 250 && g < 250 && b < 250) px.push([l, r, g, b]);
    }
    if (!px.length) return null;
    px.sort((a, z) => z[0] - a[0]);
    const top = px.slice(0, Math.max(50, Math.floor(px.length * 0.08)));
    let R = 0, G = 0, B = 0;
    for (const p of top) { R += p[1]; G += p[2]; B += p[3]; }
    return { r: R / top.length, g: G / top.length, b: B / top.length,
             meanLuma: lumaSum / n };
  }
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  $("wb-cal").onclick = async () => {
    if (!stream || !video.videoWidth)
      return toast("Start the preview first — calibration reads the image",
                   true);
    const out = $("cal-out");
    $("wb-cal").disabled = true;
    await post("image_auto", { prop: "white_balance", auto: false });
    await wait(600);
    let best = null;
    for (let k = 2800; k <= 7500; k += 400) {
      await post("set_image", { prop: "white_balance", value: k });
      await wait(750);                       // let the sensor settle
      const m = sampleFrame();
      if (!m) continue;
      const err = Math.abs(m.r / m.b - 1) + Math.abs(m.r / m.g - 1) * 0.5;
      out.textContent = `testing ${k}K … R/B ${(m.r / m.b).toFixed(2)}`;
      if (!best || err < best.err) best = { k, err, m };
    }
    if (!best) { out.textContent = "could not read the image"; }
    else {
      // refine around the winner
      for (let k = best.k - 300; k <= best.k + 300; k += 150) {
        if (k < 2000 || k > 10000) continue;
        await post("set_image", { prop: "white_balance", value: k });
        await wait(700);
        const m = sampleFrame();
        if (!m) continue;
        const err = Math.abs(m.r / m.b - 1) + Math.abs(m.r / m.g - 1) * 0.5;
        if (err < best.err) best = { k, err, m };
      }
      await post("set_image", { prop: "white_balance", value: best.k });
      out.textContent = `Neutral at ${best.k}K (R/B ${
        (best.m.r / best.m.b).toFixed(2)}). Saved.`;
      toast(`White balance set to ${best.k}K`);
    }
    $("wb-cal").disabled = false;
    imgTouched = 0;
  };

  $("exp-cal").onclick = async () => {
    if (!stream || !video.videoWidth)
      return toast("Start the preview first", true);
    const out = $("cal-out");
    $("exp-cal").disabled = true;
    const TARGET = 118;                     // mid-grey for a lit face shot
    await post("image_auto", { prop: "exposure", auto: true });
    await wait(1200);
    let m = sampleFrame();
    out.textContent = `auto exposure gives mean ${m ? m.meanLuma.toFixed(0)
      : "?"} (target ${TARGET})`;
    // auto exposure sets the base; trim with brightness so the tone lands
    let bright = 50;
    for (let i = 0; i < 6; i++) {
      m = sampleFrame();
      if (!m) break;
      const err = TARGET - m.meanLuma;
      if (Math.abs(err) < 6) break;
      bright = Math.max(0, Math.min(100, Math.round(bright + err * 0.28)));
      await post("set_image", { prop: "brightness", value: bright });
      await wait(700);
      out.textContent = `brightness ${bright} … mean ${m.meanLuma.toFixed(0)}`;
    }
    m = sampleFrame();
    out.textContent = `Brightness ${bright}, mean luma ${
      m ? m.meanLuma.toFixed(0) : "?"} (target ${TARGET}). Saved.`;
    toast("Brightness balanced");
    $("exp-cal").disabled = false;
    imgTouched = 0;
  };

  $("img-reset").onclick = () => {
    imgTouched = 0; post("image_reset");
    toast("Restored the settings from when the app started");
  };
  $("img-defaults").onclick = () => {
    imgTouched = 0; post("image_reset", "defaults");
    toast("Restored the camera's own defaults");
  };

  // ---------- controller picker ----------
  let padsKey = "";
  $("pad-select").onchange = () => {
    const v = $("pad-select").value;
    if (!v) { post("set_controller", null); toast("Using any controller"); }
    else { const p = JSON.parse(v); post("set_controller", p);
           toast("Locked to " + p.name); }
  };
  function renderPads(s) {
    const pads = (s.pads || []).filter((p) => !p.ignored);
    const key = JSON.stringify([pads, s.locked]);
    if (key === padsKey) return;
    padsKey = key;
    const lockName = s.locked
      ? (typeof s.locked === "string" ? s.locked : s.locked.name) : "";
    const list = pads.slice();
    if (lockName && !list.some((p) => p.name === lockName)) {
      list.push({ name: lockName, guid: (s.locked && s.locked.guid) || "",
                  offline: true });
    }
    $("pad-select").innerHTML = '<option value="">Any controller (auto)</option>'
      + list.map((p) => `<option value='${JSON.stringify(
          { name: p.name, guid: p.guid })}'>${p.name}${
          p.offline ? " (not connected)" : ""}</option>`).join("");
    $("pad-select").value = "";
    if (lockName) {
      for (const o of $("pad-select").options) {
        if (o.value && JSON.parse(o.value).name === lockName) {
          $("pad-select").value = o.value; break;
        }
      }
    }
  }

  // ---------- settings config ----------
  const cfgRanges = ["pan_dps", "tilt_dps", "zoom_units_per_s", "expo"];
  const cfgChecks = ["ui_invert_pan", "ui_invert_tilt", "face_swap_ab_xy",
                     "recenter_resets_zoom", "ai_on_on_exit"];
  let cfgLoaded = false, cfgTimer = null;
  function pushConfig() {
    clearTimeout(cfgTimer);
    cfgTimer = setTimeout(() => {
      const v = {};
      for (const k of cfgRanges) v[k] = parseFloat($("cfg-" + k).value);
      for (const k of cfgChecks) v[k] = $("cfg-" + k).checked;
      post("set_config", v);
    }, 250);
  }
  for (const k of cfgRanges) {
    $("cfg-" + k).addEventListener("input", () => {
      $("v-" + k).textContent = $("cfg-" + k).value;
      pushConfig();
    });
  }
  for (const k of cfgChecks) $("cfg-" + k).addEventListener("change", pushConfig);
  $("cfg-pan_dps2").addEventListener("input", () => {
    const v = parseFloat($("cfg-pan_dps2").value);
    $("cfg-pan_dps").value = v;
    $("v-pan_dps").textContent = v;
    post("set_config", { pan_dps: v, tilt_dps: Math.round(v * 0.66) });
  });

  // ---------- legend ----------
  let legendKey = "";
  const LEGEND_ORDER = ["pan", "tilt", "zoom", "zoom_out_trigger",
    "zoom_in_trigger", "gimbal_home", "zoom_home", "recenter", "ai_toggle",
    "sleep_toggle", "slow", "fast", "speed_up", "speed_down",
    "zoom_full_in", "zoom_full_out",
    "preset_1", "preset_2", "preset_3", "zoom_in", "zoom_out"];

  function renderLegend(s) {
    const key = JSON.stringify([s.mapping_axes, s.mapping_buttons,
                                s.controller, s.config
                                && s.config.face_swap_ab_xy]);
    if (key !== legendKey) {
      legendKey = key;
      const nm = padNames(s.controller);
      const lg = $("legend");
      lg.innerHTML = "";
      const rows = [];
      for (const [a, i] of Object.entries(s.mapping_axes || {}))
        rows.push({ a, key: nm.axis[i] || "axis " + i, kind: "axis", i });
      for (const [a, i] of Object.entries(s.mapping_buttons || {}))
        rows.push({ a, key: nm.btn[i] || "btn " + i, kind: "button", i });
      rows.sort((x, y) => {
        const ix = LEGEND_ORDER.indexOf(x.a), iy = LEGEND_ORDER.indexOf(y.a);
        return (ix < 0 ? 99 : ix) - (iy < 0 ? 99 : iy);
      });
      let group = "";
      for (const r of rows) {
        const g = r.kind === "axis" ? "Sticks & triggers" : "Buttons";
        if (g !== group) {
          group = g;
          const h = document.createElement("div");
          h.className = "grp";
          h.textContent = g;
          lg.appendChild(h);
        }
        const d = document.createElement("div");
        d.className = "row";
        d.dataset.kind = r.kind;
        d.dataset.idx = r.i;
        d.innerHTML = `<span class="k">${r.key}</span>` +
                      `<span class="a">${ACTIONS[r.a] || r.a}</span>`;
        lg.appendChild(d);
      }
      $("legend-note").textContent = s.connected
        ? "Rows light up as you press. Rebind in Settings."
        : "No controller connected — this is the saved map.";
    }
    // live highlight so the map doubles as a tester
    const swap = s.config && s.config.face_swap_ab_xy;
    const b = s.raw_buttons || [], ax = s.raw_axes || [];
    const dz = s.deadzone || 0.15;
    for (const row of $("legend").querySelectorAll(".row")) {
      const i = +row.dataset.idx;
      let live;
      if (row.dataset.kind === "button") {
        const j = swap && i < 4 ? [1, 0, 3, 2][i] : i;
        live = !!b[j];
      } else {
        live = i === 4 || i === 5
          ? (ax[i] ?? -1) > -0.7 : Math.abs(ax[i] || 0) > dz;
      }
      row.classList.toggle("live", live);
    }
  }

  // ---------- poll loop ----------
  const range = { pan: [-130, 130], tilt: [-90, 90], zoom: [0, 100] };
  let lastManual = null, aiSynced = false, lastAiResult = "";
  function setBar(n, v) {
    const [lo, hi] = range[n];
    $("bar-" + n).style.width = Math.round(((v - lo) / (hi - lo)) * 100) + "%";
    $("val-" + n).textContent = v;
  }

  async function loop() {
    let s = null;
    try { s = await (await fetch("/state")).json(); } catch (e) { /* offline */ }
    if (s && !s.app_error) {
      $("conn-dot").classList.add("on");
      $("camera-name").textContent = s.camera_name || "no camera";
      renderPads(s);
      const others = (s.pads || []).filter((p) => !p.ignored
                                              && p.name !== s.controller);
      $("pad-name").textContent = s.connected ? s.controller
        : (s.locked && others.length
            ? `${others[0].name} ignored — locked to ${
                typeof s.locked === "string" ? s.locked : s.locked.name}`
            : "no controller (on-screen controls work)");
      $("pad-name").style.color = (!s.connected && s.locked && others.length)
        ? "var(--red-hi)" : "";

      if (s.pan_range) range.pan = s.pan_range;
      if (s.tilt_range) range.tilt = s.tilt_range;
      if (s.zoom_range) range.zoom = s.zoom_range;
      if (s.pan != null) setBar("pan", s.pan);
      if (s.tilt != null) setBar("tilt", s.tilt);
      if (s.zoom != null) {
        setBar("zoom", s.zoom);
        if (Date.now() - zoomBusy > 900) {
          $("zoom-slider").value = s.zoom;
          if (document.activeElement !== $("zoom-num"))
            $("zoom-num").value = (1 + s.zoom / 100).toFixed(2);
        }
      }
      $("sleep-btn").classList.toggle("on", !!s.asleep);
      if (s.control_enabled !== undefined) {
        controlOn = s.control_enabled;
        paintControl(controlOn);
      }

      if (s.ai_mode) lastAiMode = s.ai_mode;
      if (!aiSynced) {
        aiSynced = true;
        if (s.config && s.config.pan_dps)
          $("cfg-pan_dps2").value = s.config.pan_dps;
      }
      // The camera's OWN reported state wins over what we asked for.
      const live = s.ai_live;
      const tracking = live ? live.tracking : !s.manual;
      segSet("seg-track", tracking ? "on" : "off");
      if (live && live.work_mode !== null && live.work_mode !== undefined)
        segSet("seg-workmode", String(live.work_mode));
      const WORK_MODES = {0:"single", 1:"group", 2:"voice", 3:"desk",
                          4:"hand", 5:"whiteboard"};
      $("ai-state").textContent = live
        ? `Camera reports: ${tracking ? "tracking" : "idle"}` +
          (live.work_mode != null
            ? `, ${WORK_MODES[live.work_mode] || "mode " + live.work_mode}`
            : "")
        : (s.manual ? "Tracking off" : "Tracking on (unconfirmed)");

      if (s.image) { buildImage(s.image); syncImage(s.image); }
      renderPresets(s.presets || {}, !!s.recalling);
      renderLegend(s);
      $("device-presets").textContent = (s.device_presets || []).length
        ? "On-camera presets: " + s.device_presets.map(
            (p) => `${p.slot}:${p.name}`).join("  ") : "";

      if (s.config && !cfgLoaded && s.config.pan_dps !== undefined) {
        cfgLoaded = true;
        for (const k of cfgRanges) {
          $("cfg-" + k).value = s.config[k];
          $("v-" + k).textContent = s.config[k];
        }
        for (const k of cfgChecks) $("cfg-" + k).checked = !!s.config[k];
      }
      if (s.ai_test_result && s.ai_test_result !== lastAiResult) {
        lastAiResult = s.ai_test_result;
        toast(s.ai_test_result, !/WORKS/.test(s.ai_test_result));
      }
      const modal = $("cal-modal");
      if (s.calibrating) {
        modal.classList.remove("hidden");
        $("cal-prompt").textContent = s.status || "...";
      } else if (!modal.classList.contains("hidden") && Date.now() > calGrace) {
        modal.classList.add("hidden");
      }
      $("status-bar").textContent = s.status || "";
    } else {
      $("conn-dot").classList.remove("on");
      $("status-bar").textContent = s && s.app_error
        ? "app error: " + s.app_error : "app offline";
    }
    setTimeout(loop, 120);
  }
  loop();
})();
