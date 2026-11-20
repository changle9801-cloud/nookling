// Small helpers every page uses: building elements, talking to the API, form fields.

import { has, t } from "/static/i18n.js";
import { icon } from "/static/icons.js";

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v ?? "";
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}

export async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(problem(data.detail)), { status: res.status });
  return data;
}

// What went wrong, in the owner's language: the server says a code and the Chinese (pages.md, 6); a code with
// no words here, or a plain message from before codes, is shown as the server said it.
export function problem(detail) {
  if (typeof detail === "string") return detail;
  if (detail?.code && has(`error.${detail.code}`)) return t(`error.${detail.code}`, detail);
  return detail?.message || t("error.generic");
}

// How much of something is used: a bar. total 0: full; no total: empty.
export function meter(used, total) {
  const pct = total == null ? 0 : total > 0 ? Math.min(100, (used / total) * 100) : 100;
  return h("span", { class: "meter", "aria-hidden": "true" }, h("span", { style: `width:${pct}%` }));
}

// A button with only an icon; the words are in the hover and for screen readers (fewer-words.md, 1).
export function iconButton(name, label, onclick, cls = "") {
  return h("button", { type: "button", class: `icon-btn ${cls}`.trim(), title: label, "aria-label": label, onclick }, icon(name));
}

// A small ⓘ with words behind it: on hover and keyboard focus, and on a tap, since a phone has no hover (nor any
// ``title``). The words go on the page itself, so a panel that scrolls does not cut them off.
let showing = null; // { pop, from }

function hideHint() {
  showing?.pop.remove();
  showing = null;
}

function showHint(from, words) {
  hideHint();
  const pop = h("div", { class: "hint-pop", role: "tooltip" }, words);
  document.body.append(pop);
  const at = from.getBoundingClientRect(), size = pop.getBoundingClientRect();
  pop.style.left = `${Math.max(8, Math.min(at.left + at.width / 2 - size.width / 2, innerWidth - size.width - 8))}px`;
  pop.style.top = `${at.bottom + 6 + size.height > innerHeight ? Math.max(8, at.top - 6 - size.height) : at.bottom + 6}px`;
  showing = { pop, from };
  // The page around it may be drawn anew while it shows.
  const watch = () => {
    if (showing?.from !== from) return;
    if (from.isConnected) requestAnimationFrame(watch);
    else hideHint();
  };
  requestAnimationFrame(watch);
}

addEventListener("pointerdown", (e) => { if (showing && !showing.from.contains(e.target)) hideHint(); }, true);
addEventListener("scroll", hideHint, true);
addEventListener("keydown", (e) => { if (e.key === "Escape") hideHint(); });

export function hint(words) {
  const el = h("button", { type: "button", class: "hint", "aria-label": words }, icon("info", 15));
  el.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") showHint(el, words); });
  el.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hideHint(); });
  el.addEventListener("focus", () => { if (el.matches(":focus-visible")) showHint(el, words); });
  el.addEventListener("blur", hideHint);
  el.addEventListener("click", (e) => {
    e.preventDefault(); // inside a <summary> or a form, it neither opens the one nor sends the other
    e.stopPropagation();
    if (e.pointerType === "mouse") return; // already showing
    if (showing?.from === el) hideHint();
    else showHint(el, words);
  });
  return el;
}

// note: words behind an ⓘ beside the label; an element, shown under the box as it is.
export function field(label, input, note) {
  return h("label", { class: "field" }, h("span", {}, label, note && typeof note === "string" ? hint(note) : null), input,
    note instanceof Node ? note : null);
}

// A form that sends, shows what went wrong, and does not send twice. A last array argument: more buttons
// beside the submit one.
export function form(button, send, ...fields) {
  const error = h("p", { class: "error", role: "alert" });
  const submit = h("button", { class: "primary", type: "submit" }, button);
  const extra = fields.at(-1) instanceof Array ? fields.pop() : [];
  return h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      error.textContent = "";
      submit.disabled = true;
      try {
        await send();
      } catch (err) {
        error.textContent = err.message;
      } finally {
        submit.disabled = false;
      }
    },
  }, ...fields, error, h("div", { class: "actions" }, submit, ...extra));
}
