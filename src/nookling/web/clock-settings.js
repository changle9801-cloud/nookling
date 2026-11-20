import { t } from "/static/i18n.js";
import { api, field, form, h } from "/static/ui.js";
import { ClockUpdates, HomeClock } from "/static/homeclock.js";

export function clockPanel({ changed = () => {}, compact = false, preview = () => {} } = {}) {
  if (compact) return clockSlider({ changed, preview });
  const el = h("div", { class: "run-part" });
  const clock = new HomeClock();
  let dirty = false, busy = false;
  const current = h("p", { class: "muted", role: "status" });
  const mode = h("select", {},
    h("option", { value: "system" }, t("clock.system")), h("option", { value: "custom" }, t("clock.custom")));
  const date = h("input", { type: "datetime-local", min: "2000-01-01T00:00", max: "2100-12-31T23:59", required: true });
  const custom = field(t("clock.date"), date, t("clock.continues"));
  const saved = h("p", { class: "muted small", role: "status" });
  const pick = () => {
    custom.hidden = mode.value !== "custom";
    date.disabled = custom.hidden;
    saved.textContent = "";
  };
  mode.onchange = () => { dirty = true; pick(); };
  date.oninput = () => { dirty = true; saved.textContent = ""; };
  function tick() {
    if (clock.snapshot) current.textContent = t("clock.current", { time: clock.date().toLocaleString(), zone: clock.snapshot.timezone || "" });
  }
  function sync(value) {
    clock.set(value);
    tick();
    if (!dirty && !busy) {
      mode.value = value.mode;
      date.value = clock.localInput();
      custom.hidden = mode.value !== "custom";
      date.disabled = custom.hidden;
    }
  }
  function show(value) {
    dirty = false;
    sync(value);
    mode.value = value.mode;
    date.value = clock.localInput();
    pick();
  }
  async function save(body) {
    if (busy) return;
    busy = true;
    const controls = [...el.querySelectorAll("input, select, button")];
    controls.forEach(control => { control.disabled = true; });
    try {
      const value = await api("PUT", "/api/clock", {
        ...body, timezone: clock.snapshot?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
      show(value);
      changed(value);
      saved.textContent = t("home.saved");
    } finally {
      busy = false;
      controls.forEach(control => { control.disabled = false; });
      date.disabled = mode.value !== "custom";
    }
  }
  const editor = form(t("home.save"),
    () => save({ mode: mode.value, local_time: date.value }), field(t("clock.source"), mode), custom);
  el.append(h("p", {}, t("clock.about")));
  el.append(current, editor);
  el.append(saved);
  return { el, sync, tick, async refresh() { show(await api("GET", "/api/clock")); } };
}

function clockSlider({ changed, preview }) {
  const clock = new HomeClock();
  let dragging = false, recovering = false;
  const el = h("div", { class: "clock-controls clock-live" });
  const mode = h("select", {},
    h("option", { value: "system" }, t("clock.system")), h("option", { value: "custom" }, t("clock.custom")));
  const date = h("input", { type: "date", min: "2000-01-01", max: "2100-12-31", required: true });
  const range = h("input", {
    type: "range", min: 0, max: 1439, step: 1, value: 720,
    "aria-label": t("clock.slider"), class: "clock-range",
  });
  const time = h("output", { class: "clock-time" });
  const phase = h("span", { class: "clock-phase" });
  const status = h("p", { class: "small muted clock-live-status", role: "status" });
  const error = h("p", { class: "error", role: "alert" });
  const hhmm = () => `${String(Math.floor(Number(range.value) / 60)).padStart(2, "0")}:${String(Number(range.value) % 60).padStart(2, "0")}`;
  const label = () => {
    time.textContent = hhmm();
    const hour = Number(range.value) / 60;
    phase.textContent = t(hour < 5 || hour >= 22 ? "clock.night" : hour < 9 ? "clock.morning" : hour < 17 ? "clock.day" : "clock.evening");
    range.setAttribute("aria-valuetext", hhmm());
    range.style.setProperty("--progress", `${Number(range.value) / 1439 * 100}%`);
  };
  const show = () => {
    if (!clock.snapshot) return;
    const local = clock.localInput(), [hours, minutes] = local.slice(11).split(":").map(Number);
    date.value = local.slice(0, 10);
    mode.value = clock.snapshot.mode;
    range.value = hours * 60 + minutes;
    label();
  };
  const updates = new ClockUpdates({
    save: body => api("PUT", "/api/clock", body),
    settled: value => {
      clock.set(value);
      if (!dragging) {
        show();
        preview(null);
        changed(value);
      }
      status.textContent = t("clock.live_saved");
    },
    failed: async err => {
      error.textContent = err.message;
      status.textContent = "";
      recovering = true;
      try {
        const value = await api("GET", "/api/clock");
        if (!updates.pending && recovering) {
          clock.set(value);
          dragging = false;
          show();
          preview(null);
          changed(value);
        }
      } catch { if (recovering && !updates.pending) preview(null); }
      finally { recovering = false; }
    },
  });
  function change(immediate = false) {
    recovering = false;
    error.textContent = "";
    if (!date.value || !date.checkValidity()) { error.textContent = t("clock.invalid"); return; }
    mode.value = "custom";
    label();
    const local = `${date.value}T${hhmm()}`;
    status.textContent = t("clock.live_updating");
    updates.put({ mode: "custom", local_time: local,
      timezone: clock.snapshot?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone }, immediate);
    preview(local);
  }
  function finish() {
    dragging = false;
    updates.flush();
    if (!updates.pending && clock.snapshot) { show(); preview(null); changed(clock.current()); }
  }
  range.addEventListener("pointerdown", () => { dragging = true; });
  range.addEventListener("input", () => change());
  range.addEventListener("change", finish);
  const released = () => { if (dragging) finish(); };
  document.addEventListener("pointerup", released);
  document.addEventListener("pointercancel", released);
  date.onchange = () => change(true);
  mode.onchange = () => {
    dragging = false;
    error.textContent = "";
    if (mode.value === "custom") change(true);
    else {
      status.textContent = t("clock.live_updating");
      updates.put({ mode: "system" }, true);
    }
  };
  el.append(h("div", { class: "clock-range-heading" }, time, phase), range,
    h("div", { class: "clock-range-ticks", "aria-hidden": true }, ...["00:00", "06:00", "12:00", "18:00", "23:59"].map(s => h("span", {}, s))),
    h("div", { class: "clock-live-fields" }, field(t("clock.calendar"), date), field(t("clock.source"), mode)),
    h("div", { class: "clock-foot" }, h("span", {}, t("clock.drag_hint")), status), error);
  label();
  return {
    el,
    sync(value) { clock.set(value); if (!dragging && !updates.pending && document.activeElement !== date && document.activeElement !== mode) show(); },
    tick() { if (!dragging && !updates.pending && document.activeElement !== date && document.activeElement !== mode) show(); },
    async refresh() { const value = await api("GET", "/api/clock"); this.sync(value); },
    flush: finish,
    dispose() {
      document.removeEventListener("pointerup", released);
      document.removeEventListener("pointercancel", released);
      updates.dispose();
    },
  };
}
