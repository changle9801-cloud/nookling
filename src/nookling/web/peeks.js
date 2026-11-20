// What a round button shows in the side panel, for what also has a page of its own: every button opens the panel first,
// and 展开 in its head goes on to the page. What fits is read and done right here; only what needs the room goes to the
// page: a wall of cards, a 3D model, a long form.
import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, h, hint } from "/static/ui.js";

const LATEST = 20;

// A place in the panel or on the page. items: [{ icon, label, about, el, shown, tools }] are shown here, with a way back;
// [{ icon, label, onclick }] go to the page. part(): the one being looked at, if any.
export function drillPeek(items) {
  const panel = h("div", { class: "peek-drill" });
  let current = null;
  const list = () => {
    current = null;
    panel.replaceChildren(h("nav", { class: "peek-menu" }, ...items.map((x) => h("button", { type: "button", class: "peek-row",
      onclick: () => (x.el ? enter(x) : x.onclick()) },
    icon(x.icon), h("span", {}, x.label), h("span", { class: "peek-go", "aria-hidden": "true" }, "›")))));
  };
  function enter(x) {
    current = x;
    panel.replaceChildren(
      h("div", { class: "peek-part-head" },
        h("button", { type: "button", class: "peek-back", "aria-label": t("peek.back"), title: t("peek.back"), onclick: list }, "‹"),
        h("strong", {}, x.label), x.about ? hint(x.about) : null, ...(x.tools || [])),
      x.el);
    x.shown?.();
  }
  list();
  // An element is in one place at a time: back from the page, it comes back here.
  return { panel, shown: () => (current ? enter(current) : list()), part: () => current };
}

// Parts that unfold downward, right here, into small cards. parts: [{ key, icon, label, cards() }]; cards() gives the
// elements, and may take its time. part(): the key of the one opened last.
export function foldPeek(parts) {
  const panel = h("nav", { class: "peek-menu" });
  const opened = new Set();
  let last = null;
  const rows = parts.map((x) => {
    const box = h("div", { class: "peek-cards", hidden: true });
    let asked = 0; // only the latest answer counts: it may have been shut, or opened again, while it was on its way
    const fill = async () => {
      const mine = ++asked;
      if (!box.childElementCount) box.replaceChildren(h("p", { class: "muted small" }, t("peek.loading")));
      try {
        const cards = await x.cards();
        if (mine === asked) box.replaceChildren(...cards);
      } catch (err) {
        if (mine === asked) box.replaceChildren(h("p", { class: "error small" }, err.message));
      }
    };
    const row = h("button", { type: "button", class: "peek-row", "aria-expanded": "false", onclick: () => {
      const on = !opened.delete(x.key);
      if (on) {
        opened.add(x.key);
        last = x.key;
        fill();
      }
      box.hidden = !on;
      row.setAttribute("aria-expanded", String(on));
    } }, icon(x.icon), h("span", {}, x.label), h("span", { class: "peek-go", "aria-hidden": "true" }, "›"));
    panel.append(row, box);
    return { key: x.key, fill };
  });
  // Back in the panel, or back from the page: what is open is looked at again, it may have changed.
  return { panel, shown: () => { for (const r of rows) if (opened.has(r.key)) r.fill(); }, part: () => last };
}

// The latest things the family remembers. Pressing one reads the whole of it, right here.
export function memoryPeek() {
  const panel = h("div", { class: "peek-list" });
  const opened = new Set();
  async function shown() {
    const r = await api("GET", "/api/memories?status=active").catch(() => null);
    if (!r) return;
    panel.replaceChildren(
      h("h4", {}, t("peek.latest_memories")),
      ...(r.memories.length ? r.memories.slice(0, LATEST).map((m) => {
        const card = h("button", { type: "button", class: `peek-card${opened.has(m.id) ? " open" : ""}`, "aria-expanded": String(opened.has(m.id)),
          onclick: () => {
            const on = !opened.delete(m.id);
            if (on) opened.add(m.id);
            card.classList.toggle("open", on);
            card.setAttribute("aria-expanded", String(on));
          } },
        h("span", { class: "peek-who" }, h("span", { class: "dot", style: `background:${m.color}` }), h("span", { class: "small muted" }, m.name)),
        h("span", { class: "peek-text" }, m.text));
        return card;
      }) : [h("p", { class: "muted small" }, t("memory.nothing_yet_what_the"))]));
  }
  return { panel, shown };
}

// Each of the family and what she means to do today. Pressing one shows what she is into, right here; changing her is on
// the page.
export function familyPeek({ list, refresh, interests, open, add }) {
  const panel = h("div", { class: "peek-list" });
  const opened = new Set();
  function draw() {
    const family = list();
    panel.replaceChildren(...(family.length ? family.map((m) => {
      const more = h("div", { class: "peek-more", hidden: !opened.has(m.id) }, interests(m),
        h("button", { type: "button", onclick: () => open(m.id) }, t("peek.edit_her")));
      const head = h("button", { type: "button", class: "peek-head", "aria-expanded": String(opened.has(m.id)),
        onclick: () => {
          const on = !opened.delete(m.id);
          if (on) opened.add(m.id);
          more.hidden = !on;
          head.setAttribute("aria-expanded", String(on));
        } },
      h("span", { class: "peek-who" }, h("span", { class: "dot", style: `background:${m.color}` }), h("strong", {}, m.name)),
      m.plan ? h("span", { class: "peek-text small muted" }, m.plan) : null);
      return h("div", { class: "peek-person" }, head, more);
    }) : [h("p", { class: "muted small" }, t("family.nobody_lives_here_yet")),
      add ? h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: add }, `＋ ${t("family.add_a_family_member")}`)) : null]));
  }
  async function shown() {
    draw(); // what is known at once; the latest as soon as it comes
    await refresh().catch(() => {});
    draw();
  }
  return { panel, shown };
}
