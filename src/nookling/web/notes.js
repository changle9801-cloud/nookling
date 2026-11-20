// Notes for the owner (lively.md, 13). Reading one is what everyone gets to know, so it asks first; a title and a date
// are not reading, and neither is turning past a page.
import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";

const FLIP_MS = 520;
const TWO_PAGES = matchMedia("(min-width: 720px)");
const CALM = matchMedia("(prefers-reduced-motion: reduce)");

// The note in box, once the owner has said yes; draw(note) puts it there. Already read: nothing more to ask.
export async function openNote(id, box, draw) {
  const cover = await api("GET", `/api/notes/${id}/cover`);
  const go = async () => draw(await api("POST", `/api/notes/${id}/open`));
  if (cover.read) return go();
  const ask = h("div", { class: "note-ask" }, h("p", { class: "small" }, t("notes.they_will_know", { title: cover.title })),
    h("div", { class: "row-buttons" },
      h("button", { type: "button", class: "primary", onclick: async () => { ask.remove(); await go(); } }, t("notes.open")),
      h("button", { type: "button", onclick: () => ask.remove() }, t("notes.not_now"))));
  box.append(ask);
}

// "2026-11-02T06:53", the home's own clock, as the top of a page.
function dated(when) {
  const [y, m, d, hh, mm] = when.split(/[-T:]/).map(Number);
  const day = new Date(y, m - 1, d, hh, mm);
  return { day: day.toLocaleDateString(t("notes.locale"), { month: "long", day: "numeric", weekday: "long" }),
    time: `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}` };
}

// What was written at a piece of furniture, as a notebook; null if it isn't for writing at.
export async function notesCard(pieceId, close) {
  const r = await api("GET", `/api/pieces/${pieceId}/notes`);
  if (!r.writes) return null;
  const notes = [...r.notes].reverse(); // a notebook fills from the front
  const texts = new Map(); // id -> the note, once opened
  const pair = () => TWO_PAGES.matches;
  const left = (i) => (pair() ? i - (i % 2) : i); // two pages show from an even one
  let at = left(Math.max(0, notes.length - 1)); // it falls open at the latest
  let flipping = false;

  const written = (n, body) => {
    const note = texts.get(n.id);
    body.replaceChildren(
      note.image ? h("img", { class: "nb-image", src: `/api/images/${note.image}`, alt: note.title }) : "",
      h("p", { class: "nb-text" }, note.text));
  };
  const open = async (n, body) => {
    try {
      if (!texts.has(n.id)) texts.set(n.id, await api("POST", `/api/notes/${n.id}/open`));
      n.read = true;
      if (body.isConnected) written(n, body);
    } catch (err) {
      body.replaceChildren(h("p", { class: "error small" }, err.message));
    }
  };
  // Not read yet: its date and title, and the question. Turning past it asks nothing and tells no one.
  const page = (n, index) => {
    const body = h("div", { class: "nb-body" });
    const { day, time } = dated(n.when);
    if (texts.has(n.id)) written(n, body);
    else if (n.read) queueMicrotask(() => open(n, body));
    else {
      body.append(h("div", { class: "nb-ask" }, h("p", {}, t("notes.they_will_know", { title: n.title })),
        h("button", { type: "button", class: "primary", onclick: () => open(n, body) }, t("notes.open")),
        h("p", { class: "muted small" }, t("notes.turning_is_not_reading"))));
    }
    return h("article", { class: "nb-page" },
      h("header", { class: "nb-date" }, h("span", {}, day), h("span", { class: "nb-time" }, time)),
      h("h3", { class: "nb-title" }, n.title),
      body,
      h("footer", { class: "nb-foot" }, h("span", {}, r.owner ? "" : n.name), h("span", {}, String(index + 1))));
  };
  const blank = () => h("article", { class: "nb-page nb-blank" });
  const pageAt = (i) => (notes[i] ? page(notes[i], i) : blank());

  const pages = h("div", { class: "nb-pages" });
  const place = h("span", { class: "muted small", "aria-live": "polite" });
  const back = h("button", { type: "button", class: "nb-turn", "aria-label": t("notes.turn_back"), onclick: () => turn(-1) }, "‹");
  const on = h("button", { type: "button", class: "nb-turn", "aria-label": t("notes.turn_on"), onclick: () => turn(1) }, "›");
  const shownCount = () => (pair() ? 2 : 1);
  const settle = () => {
    back.disabled = at <= 0;
    on.disabled = at + shownCount() >= notes.length;
    place.textContent = t("notes.page_of", { a: at + 1, n: notes.length });
  };
  const draw = () => {
    at = left(Math.min(at, Math.max(0, notes.length - 1)));
    pages.classList.toggle("two", pair());
    pages.replaceChildren(pageAt(at), ...(pair() ? [pageAt(at + 1)] : []));
    settle();
  };
  const face = (el, side) => h("div", { class: `nb-face ${side}` }, el);
  // A leaf lifts off one side and lands on the other; what it uncovers is already there.
  function turn(by) {
    const step = shownCount() * by, next = at + step;
    if (flipping || next < 0 || next >= notes.length) return;
    if (CALM.matches) { at = next; draw(); return; }
    flipping = true;
    const two = pair(), slots = [...pages.children];
    let leaf;
    if (two && by > 0) {
      leaf = h("div", { class: "nb-leaf half up" }, face(pageAt(at + 1), "front"), face(pageAt(next), "rear"));
      slots[1].replaceWith(pageAt(next + 1));
    } else if (two) {
      leaf = h("div", { class: "nb-leaf half" }, face(pageAt(next + 1), "front"), face(pageAt(at), "rear"));
      slots[0].replaceWith(pageAt(next));
    } else if (by > 0) {
      leaf = h("div", { class: "nb-leaf whole up" }, face(pageAt(at), "front"), face(blank(), "rear"));
      slots[0].replaceWith(pageAt(next));
    } else {
      leaf = h("div", { class: "nb-leaf whole" }, face(pageAt(next), "front"), face(blank(), "rear"));
    }
    pages.append(leaf);
    leaf.getBoundingClientRect(); // from where it starts
    leaf.classList.toggle("up"); // on: flat over the right side; off: turned over to the left
    at = next;
    settle();
    setTimeout(() => { flipping = false; draw(); }, FLIP_MS);
  }

  let startX = null;
  pages.addEventListener("pointerdown", (e) => { startX = e.pointerType === "touch" ? e.clientX : null; });
  pages.addEventListener("pointerup", (e) => {
    if (startX !== null && Math.abs(e.clientX - startX) > 40) turn(e.clientX < startX ? 1 : -1);
    startX = null;
  });

  const shut = () => { removeEventListener("keydown", key); TWO_PAGES.removeEventListener("change", draw); close(); };
  function key(e) {
    if (e.key === "Escape") shut();
    else if (e.key === "ArrowLeft") turn(-1);
    else if (e.key === "ArrowRight") turn(1);
  }
  addEventListener("keydown", key);
  TWO_PAGES.addEventListener("change", draw);

  const whose = r.owner ? t("notes.whose", { a: r.owner }) : t("notes.on_a", { a: r.name });
  const closeBtn = h("button", { type: "button", class: "nb-close", "aria-label": t("notes.close"), onclick: shut }, "×");
  const shell = h("div", { class: "nb-shell", role: "dialog", "aria-modal": "true", "aria-label": whose,
    onclick: (e) => { if (e.target === shell) shut(); } });
  const opened = () => {
    shell.replaceChildren(h("div", { class: "nb-book" }, closeBtn, pages,
      h("div", { class: "nb-nav" }, back, place, on)));
    draw();
    closeBtn.focus();
  };
  shell.append(h("div", { class: "nb-closed" }, closeBtn,
    h("button", { type: "button", class: "nb-cover", disabled: !notes.length, onclick: opened },
      h("span", { class: "nb-cover-name" }, whose),
      h("span", { class: "nb-cover-room" }, r.room),
      h("span", { class: "nb-cover-count" }, notes.length ? t("notes.pages", { n: notes.length }) : t("notes.none")),
      notes.length ? h("span", { class: "nb-cover-open" }, t("notes.open_book")) : "")));
  return shell;
}
