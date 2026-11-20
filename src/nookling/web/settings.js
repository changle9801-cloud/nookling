// 设置 (fewer-words.md, 4): a page of its own over the house. The kinds of settings down the left (a row along the
// top on a phone), one shown at a time; the one looked at last comes back next time.
//
// parts: [{ key, icon, label, about, el, tools, shown(), leave() }]. about: what its ⓘ says. tools: buttons beside
// its name. shown(): it has just come into view. leave(): asked before it goes out of view (false: it stays).

import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { h, hint } from "/static/ui.js";

const LAST = "nookling.settings";

function remembered() {
  try {
    return localStorage.getItem(LAST);
  } catch {
    return null; // a private window: just for now
  }
}

function remember(key) {
  try {
    localStorage.setItem(LAST, key);
  } catch {
    /* a private window: just for now */
  }
}

export function settingsPage(parts) {
  const body = h("div", { class: "set-part" });
  const nav = h("nav", { class: "set-nav", "aria-label": t("stage.settings") });
  const layer = h("div", { class: "model-page set-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("stage.settings")),
      h("button", { type: "button", class: "mp-close", onclick: () => close() }, t("gallery.close"))),
    h("div", { class: "set-body" }, nav, body));
  document.body.append(layer);
  let current = parts.find((p) => p.key === remembered()) || parts[0];

  const buttons = parts.map((p) => h("button", { type: "button", class: "set-tab", onclick: () => go(p) }, icon(p.icon), h("span", {}, p.label)));
  nav.replaceChildren(...buttons);

  function show(p) {
    current = p;
    remember(p.key);
    parts.forEach((x, i) => buttons[i].classList.toggle("on", x === p));
    body.replaceChildren(
      h("div", { class: "set-head" }, h("h2", {}, p.label, p.about ? hint(p.about) : null), ...(p.tools || [])),
      h("div", { class: `set-content${p.fills ? " fills" : ""}` }, p.el));
    p.shown?.();
  }

  function go(p) {
    if (p !== current && current.leave?.() !== false) show(p);
  }

  function close() {
    if (current.leave?.() !== false) {
      layer.hidden = true;
      document.dispatchEvent(new Event("page-closed")); // what the side panel lent it goes back
    }
  }

  return {
    open(key) {
      layer.hidden = false;
      show(parts.find((p) => p.key === key) || current);
    },
  };
}
