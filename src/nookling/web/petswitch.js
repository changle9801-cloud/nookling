// 设置 → 桌面小人 (lively.md, 119): open or close the small one on the desktop, and whom she shows, without going
// to a command line. She shows on the computer the home runs on (desktop_pet.py); the switch says so when this page
// is on another device. The switch stays as it was left: on, she comes back when the home starts again.
// And what can be done to her when she is clicked (lively.md, 120, 121): ticked ones show, each with a picture and a
// name the owner may change; the owner may add their own, a name, a picture and words she is told were sent.

import { toggle } from "/static/gallery.js";
import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";

const WAIT = 1500; // ms between looks while she is opening or closing
const LOOKS = 14; // ...and how many, before the switch just says how it is

// A button's picture: the owner's, or the home's own sign.
function face(item) {
  return item.icon
    ? h("img", { src: `/api/pet/icons/${encodeURIComponent(item.icon)}`, alt: "", style: "width: 22px; height: 22px; object-fit: contain" })
    : h("span", { style: "font-size: 18px; line-height: 1" }, item.emoji || "💬");
}

// Ask for a picture, keep it at home; its name, or null if none was chosen.
function pickIcon() {
  return new Promise((done, fail) => {
    const input = h("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp" });
    input.addEventListener("change", async () => {
      const file = input.files?.[0];
      if (!file) return done(null);
      const r = await fetch("/api/pet/icons", { method: "POST", headers: { "Content-Type": file.type || "application/octet-stream" }, body: file });
      const got = await r.json().catch(() => ({}));
      if (!r.ok) return fail(new Error(got.detail || t("pet.icon_failed")));
      done(got.icon);
    });
    input.click();
  });
}

export function petPanel() {
  const el = h("div", { class: "run-part" });
  const trouble = h("p", { class: "error small" });
  let looking = null;

  function status(r) {
    return r.running ? t("pet.there") : r.on ? t("pet.opening") : t("pet.off");
  }

  function draw(r, family) {
    const said = h("span", { class: "muted small" }, status(r));
    const sw = toggle({
      on: r.on,
      label: t("pet.switch"),
      onchange: async (on) => {
        trouble.textContent = "";
        try {
          const now = await api("PUT", "/api/pet", { on });
          said.textContent = status(now);
          follow(on);
        } catch (e) {
          trouble.textContent = e.message;
          return false;
        }
      },
    });
    sw.disabled = !r.available && !r.on;
    const who = h("select", { "aria-label": t("pet.shows"), onchange: async (e) => {
      trouble.textContent = "";
      try {
        await api("PUT", "/api/pet", { member: e.target.value });
      } catch (err) {
        trouble.textContent = err.message;
      }
    } }, ...family.map((m) => h("option", { value: m.id, selected: m.id === r.member }, m.name)));
    if (!r.member && family.length) who.value = family[0].id;
    // What can be done to her when she is clicked (lively.md, 120, 121), as a list the owner edits; every change is
    // kept at once and reaches her on the desktop.
    const list = (r.items || []).map((i) => ({ ...i }));
    const acts = h("div", { class: "pet-acts" });
    const save = async () => {
      trouble.textContent = "";
      try {
        const now = await api("PUT", "/api/pet", { items: list });
        list.splice(0, list.length, ...(now.items || []).map((i) => ({ ...i })));
      } catch (err) {
        trouble.textContent = err.message;
      }
      drawActs();
    };
    const square = "width: 34px; height: 34px; padding: 0; flex: 0 0 auto; display: grid; place-items: center; border-radius: 50%";
    const iconButton = (item) => h("button", { type: "button", class: "pet-icon", style: square, title: t("pet.icon_pick"), "aria-label": t("pet.icon_pick"),
      onclick: async () => {
        try {
          const got = await pickIcon();
          if (got) { item.icon = got; await save(); }
        } catch (err) {
          trouble.textContent = err.message;
        }
      } }, face(item));
    const row = "display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 4px 0";
    // The page's own fields fill their line; here they sit side by side.
    const tick = "width: auto; flex: 0 0 auto; margin: 0";
    const short = "width: 7em; flex: 0 0 auto; min-width: 0";
    const long = "width: auto; flex: 1 1 12em; min-width: 8em";
    function drawActs() {
      acts.replaceChildren(
        ...list.map((item) => h("div", { style: row },
          h("input", { type: "checkbox", style: tick, checked: item.on, "aria-label": item.label, onchange: (e) => { item.on = e.target.checked; save(); } }),
          iconButton(item),
          item.icon ? h("button", { type: "button", class: "small", style: "flex: 0 0 auto; padding: 2px 6px", title: t("pet.icon_clear"), onclick: () => { item.icon = ""; save(); } }, "×") : null,
          h("input", { type: "text", style: short, value: item.label, maxlength: 12, "aria-label": t("pet.name"),
            onchange: (e) => { item.label = e.target.value; save(); } }),
          item.builtin ? null : h("input", { type: "text", style: long, value: item.text, maxlength: 200, "aria-label": t("pet.words"),
            placeholder: t("pet.words"), onchange: (e) => { item.text = e.target.value; save(); } }),
          item.builtin ? null : h("button", { type: "button", class: "small", style: "flex: 0 0 auto", onclick: () => { list.splice(list.indexOf(item), 1); save(); } }, t("pet.remove")))),
        addRow());
    }
    // One of the owner's own: a name, a picture, the words.
    function addRow() {
      const fresh = { id: "", label: "", text: "", icon: "", emoji: "💬", builtin: false, on: true };
      const name = h("input", { type: "text", style: short, maxlength: 12, placeholder: t("pet.name"), "aria-label": t("pet.name") });
      const words = h("input", { type: "text", style: long, maxlength: 200, placeholder: t("pet.words"), "aria-label": t("pet.words") });
      const pic = h("button", { type: "button", class: "pet-icon", style: square, title: t("pet.icon_pick"), "aria-label": t("pet.icon_pick"), onclick: async () => {
        try {
          const got = await pickIcon();
          if (got) { fresh.icon = got; pic.replaceChildren(face(fresh)); }
        } catch (err) {
          trouble.textContent = err.message;
        }
      } }, face(fresh));
      return h("div", { style: `${row}; margin-top: 10px` }, h("span", { class: "small muted", style: "flex: 0 0 100%" }, t("pet.custom")), pic, name, words,
        h("button", { type: "button", style: "flex: 0 0 auto", onclick: () => {
          if (!words.value.trim()) { trouble.textContent = t("pet.words_needed"); return; }
          list.push({ ...fresh, label: name.value, text: words.value });
          save();
        } }, t("pet.add")));
    }
    drawActs();
    el.replaceChildren(...[
      r.available ? null : h("p", { class: "small" }, t("pet.not_installed")),
      h("div", { class: "row-buttons" }, sw, h("span", {}, t("pet.switch")), said),
      h("label", { class: "row-buttons small" }, h("span", {}, t("pet.shows")), who),
      h("div", {}, h("p", { class: "small" }, t("pet.acts")), acts, h("p", { class: "small muted" }, t("pet.acts_hint"), " ", t("pet.custom_hint"))),
      r.here ? null : h("p", { class: "small muted" }, t("pet.not_here")),
      h("p", { class: "small muted" }, t("pet.kept")),
      trouble].filter(Boolean));
  }

  // After turning it on or off: look again until she is there (or gone), or a while has passed.
  function follow(on) {
    clearTimeout(looking);
    let left = LOOKS;
    const look = async () => {
      const r = await api("GET", "/api/pet").catch(() => null);
      if (!r || el.isConnected === false) return;
      const span = el.querySelector(".row-buttons .muted");
      if (span) span.textContent = status(r);
      if (r.running !== on && --left > 0) looking = setTimeout(look, WAIT);
    };
    looking = setTimeout(look, WAIT);
  }

  async function refresh() {
    trouble.textContent = "";
    try {
      const [r, fam] = await Promise.all([api("GET", "/api/pet"), api("GET", "/api/members").catch(() => ({ members: [] }))]);
      draw(r, fam.members || []);
    } catch (e) {
      trouble.textContent = e.message; // a home not yet restarted on this has no switch to read
      el.replaceChildren(trouble);
    }
  }

  return { el, refresh };
}
