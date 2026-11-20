// The one layout of 模型管理 and 扩展 (pages.md, 1): filters on the left, every card in the middle, and the one
// picked opened on the right. The filters only make the cards fewer; with none chosen, all of them show. On a
// phone the filters are a row along the top and what is opened covers the page.
//
//   const g = gallery({ groups, flags, card, open, add });
//   g.show(items);  // again whenever they change; what is open stays open if it is still there
//
// items: [{ id, name, groups: [group ids], ... }]. groups: [{ id, label, icon }], chosen any number at once; an
// item shows when it is in one of them. flags: [{ id, label, icon, test(item) }], each narrowing on its own.
// Either may be a function giving the list, for what is only known once the items are loaded.
// card(item): its face (a picture and a name; the gallery makes it clickable). open(item): what goes on the
// right. add: { label, icon, onclick }, or a function giving it or nothing: a first card that adds one (uploading a
// model). wall(item): whether it shows on the wall (it can still be opened). filters: false, for a list
// too short to need any. side: an element of its own in place of the filters (what is shown is then its business:
// give ``show`` only what should be on the wall). none: what to say when there are no cards. canLeave(): asked before what is open on the
// right gives way to something else (false: it stays).
//
// Folders (2026-11-10): an item with ``children`` (items too) is a folder. Its card opens it: the wall then shows its
// children under a row that leads back, and what is opened on the right is the folder itself (its own switch and
// words), until one of them is picked. ``inside`` (an item of the folder): a first card there that adds one.

import { t } from "/static/i18n.js";
import { h } from "/static/ui.js";

// A switch that slides left and right (on, off), for turning something on: a plugin, a tool. ``onchange(on)``
// may be async; if it throws or gives back false (the owner said no when asked), the switch goes back.
export function toggle({ on = false, label = "", onchange }) {
  const el = h("button", { type: "button", role: "switch", class: "switch", title: label, "aria-label": label },
    h("span", { class: "switch-knob", "aria-hidden": "true" }));
  const set = (value) => {
    el.setAttribute("aria-checked", String(value));
    el.dataset.state = value ? t("switch.on") : t("switch.off");
  };
  set(on);
  el.addEventListener("click", async (e) => {
    e.stopPropagation(); // a switch on a card does not open the card
    if (el.disabled) return;
    const want = el.getAttribute("aria-checked") !== "true";
    set(want);
    el.disabled = true;
    try {
      if ((await onchange?.(want)) === false) set(!want);
    } catch (err) {
      set(!want);
      throw err;
    } finally {
      el.disabled = false;
    }
  });
  el.set = set;
  return el;
}

// A card made small for the side panel: pressing it does ``go`` (opens it on the page, where there is room for it).
export function smallCard(face, go) {
  face.classList.add("gal-card");
  face.tabIndex = 0;
  face.addEventListener("click", go);
  face.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === face) go(); });
  return face;
}

// The first of them, that adds one.
export function smallAdd(text, onclick) {
  return h("button", { type: "button", class: "gal-card gal-add", title: text, "aria-label": text, onclick },
    h("span", { class: "gal-add-icon", "aria-hidden": "true" }, "＋"), h("span", { class: "gal-name" }, text));
}

function label(icon, text, count) {
  return [icon ? h("span", { class: "gal-icon", "aria-hidden": "true" }, icon) : null,
    h("span", { class: "gal-label" }, text),
    count != null ? h("span", { class: "gal-count" }, String(count)) : null];
}

export function gallery({ groups = [], flags = [], card, open, add = null, wall = () => true, filters = true, side = null, none = "", canLeave = () => true, top = null }) {
  let items = [];
  let picked = null;
  let inside = null; // the folder open on the wall
  const chosen = new Set();
  const flagsOn = new Set();

  const search = h("input", { type: "search", class: "gal-search", placeholder: t("gallery.search"),
    "aria-label": t("gallery.search"), oninput: () => draw() });
  const groupBox = h("div", { class: "gal-groups", role: "group", "aria-label": t("gallery.filters") });
  const flagBox = h("div", { class: "gal-flags" });
  const grid = h("div", { class: "gal-grid" });
  const crumbs = h("div", { class: "gal-crumbs", hidden: true }); // inside a folder: the way back
  const body = h("div", { class: "gal-drawer-body" });
  const drawer = h("aside", { class: "gal-drawer" },
    h("button", { type: "button", class: "gal-close", title: t("gallery.close"), "aria-label": t("gallery.close"),
      onclick: () => close() }, "✕"),
    body);
  const root = h("div", { class: `gal${filters ? "" : " no-filters"}` },
    filters ? h("nav", { class: "gal-filters" }, ...(side ? [side] : [search, groupBox, flagBox])) : null,
    h("div", { class: "gal-main" }, top, crumbs, grid), // top: something above the cards (对外's switches)
    drawer);

  function chip(on, content, onclick, title) {
    return h("button", { type: "button", class: `gal-chip${on ? " on" : ""}`, "aria-pressed": String(on), title,
      onclick }, ...content);
  }

  const every = () => items.flatMap((it) => [it, ...(it.children || [])]);
  const folderOf = (id) => items.find((it) => it.id === id && it.children)
    || items.find((it) => (it.children || []).some((c) => c.id === id));

  function face(it) {
    const el = card(it);
    el.classList.add("gal-card");
    if (it.children) el.classList.add("gal-folder");
    if (it.id === picked) el.classList.add("on");
    el.tabIndex = 0;
    el.addEventListener("click", () => { if (it.id !== picked) select(it.id); });
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === el && it.id !== picked) select(it.id); });
    return el;
  }

  function addCard(adding) {
    return h("button", { type: "button", class: "gal-card gal-add", title: adding.label, "aria-label": adding.label,
      onclick: adding.onclick }, h("span", { class: "gal-add-icon", "aria-hidden": "true" }, adding.icon || "＋"),
    h("span", { class: "gal-name" }, adding.label));
  }

  function drawFolder(folder) {
    const kids = folder.children;
    crumbs.hidden = false;
    crumbs.replaceChildren(
      h("button", { type: "button", class: "gal-back", onclick: () => leave() }, `‹ ${t("gallery.back")}`),
      h("span", { class: "gal-crumb" }, folder.name),
      h("span", { class: "muted small" }, t("gallery.in_folder", { n: kids.length })));
    grid.replaceChildren(
      ...[folder.inside ? addCard(folder.inside) : null, ...kids.map(face),
        kids.length ? null : h("p", { class: "gal-none muted" }, folder.empty || t("gallery.none"))].filter(Boolean));
  }

  // Back out of the folder to the whole wall.
  function leave() {
    inside = null;
    if (picked != null && canLeave()) shut();
    else draw();
  }

  function shown() {
    const q = search.value.trim().toLowerCase();
    const flagList = typeof flags === "function" ? flags() : flags;
    return items.filter((it) => wall(it) && (!chosen.size || (it.groups || []).some((g) => chosen.has(g)))
      && flagList.every((f) => !flagsOn.has(f.id) || f.test(it))
      && (!q || String(it.name || "").toLowerCase().includes(q)));
  }

  function draw() {
    const groupList = typeof groups === "function" ? groups() : groups;
    const flagList = typeof flags === "function" ? flags() : flags;
    const counts = {};
    for (const it of items) for (const g of it.groups || []) counts[g] = (counts[g] || 0) + 1;
    groupBox.replaceChildren(
      chip(!chosen.size, label("", t("gallery.all"), items.length), () => { chosen.clear(); draw(); }),
      ...groupList.filter((g) => counts[g.id]).map((g) => chip(chosen.has(g.id), label(g.icon, g.label, counts[g.id]),
        () => { chosen.has(g.id) ? chosen.delete(g.id) : chosen.add(g.id); draw(); }, g.label)));
    flagBox.replaceChildren(...flagList.map((f) => chip(flagsOn.has(f.id), label(f.icon, f.label),
      () => { flagsOn.has(f.id) ? flagsOn.delete(f.id) : flagsOn.add(f.id); draw(); }, f.label)));
    const folder = inside && items.find((it) => it.id === inside && it.children);
    if (folder) return drawFolder(folder);
    inside = null;
    crumbs.hidden = true;
    const list = shown();
    const adding = typeof add === "function" ? add() : add;
    grid.replaceChildren(...[
      adding ? addCard(adding) : null,
      ...list.map(face),
      list.length ? null : h("p", { class: "gal-none muted" }, none || t("gallery.none")),
    ].filter(Boolean));
  }

  function select(id) {
    const it = every().find((x) => x.id === id);
    if (!it) return shut();
    if (id !== picked && !canLeave()) return;
    inside = folderOf(id)?.id ?? null;
    picked = id;
    body.replaceChildren(open(it));
    root.classList.add("open");
    for (const el of grid.querySelectorAll(".gal-card")) el.classList.remove("on");
    draw();
  }

  // Something that is not one of the cards on the right (a model being uploaded).
  function openWith(content) {
    picked = null;
    body.replaceChildren(content);
    root.classList.add("open");
    draw();
  }

  function close() {
    if (canLeave()) shut();
  }

  function shut() {
    picked = null;
    root.classList.remove("open");
    body.replaceChildren();
    draw();
  }

  return {
    el: root,
    show(list) {
      items = list;
      if (picked != null && !every().some((x) => x.id === picked)) shut();
      else draw();
    },
    leave,
    select,
    openWith,
    close,
    get picked() {
      return picked;
    },
  };
}
