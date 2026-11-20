// 记忆 (fewer-words.md, 5): what the family remembers, on a page of its own over the house. A card for each memory:
// what it says, whose it is, a few signs. The one picked opens on the right, with where it came from and all that
// can be done to it. The owner looks, corrects, adds, exports. The filters ask the home, one choice of each kind.

import { gallery } from "/static/gallery.js";
import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, form, h, hint, iconButton } from "/static/ui.js";

const LAYERS = [["", t("memory.all"), null], ["knowledge", t("memory.knowledge"), "memory"], ["experience", t("memory.experiences"), "feed"], ["thread", t("memory.unfinished"), "hello"]];
const STATUS = [["active", t("memory.valid")], ["stale", t("memory.stale")], ["merged", t("memory.merged")], ["closed", t("memory.turned_off")], ["", t("memory.all")]];
const LAYER_WORD = Object.fromEntries(LAYERS.slice(1).map(([v, l]) => [v, l]));
const LAYER_ICON = Object.fromEntries(LAYERS.slice(1).map(([v, , sign]) => [v, sign]));

function day(at) {
  const d = new Date(at * 1000);
  return t("memory.a_b", { a: d.getMonth() + 1, b: d.getDate() });
}

const sign = (name, word) => h("span", { class: "mem-sign", title: word, "aria-label": word }, icon(name, 14));

// family(): the members, for choosing whose memories to look at.
export function memoryPanel({ family }) {
  const want = { member: "", layer: "", status: "active" };
  let rows = [];
  let feltOnly = false; // only those she said a feeling about (her own word, kept with the memory)
  let fadedOnly = false; // only those that have faded: still hers, no longer coming to mind by themselves
  let marked = { felt: 0, faded: 0 }; // how many of what is chosen carry a feeling / have faded, as the home counts
  let unsaved = false;
  let editing = null; // the memory to open with its words in a box

  const leaveOk = () => {
    if (unsaved && !confirm(t("family.unsaved"))) return false;
    unsaved = false;
    return true;
  };

  const search = h("input", { type: "search", class: "gal-search", placeholder: t("gallery.search"), "aria-label": t("gallery.search"), oninput: () => draw() });
  const whoBox = h("div", { class: "gal-groups" });
  const layerBox = h("div", { class: "gal-groups" });
  const statusBox = h("div", { class: "gal-groups" });
  const feltBox = h("div", { class: "gal-groups" });
  const side = h("div", { class: "mem-side" }, search, whoBox, layerBox, statusBox, feltBox);

  const gal = gallery({
    side,
    card,
    open: (it) => details(it.m),
    add: { label: t("memory.write_one"), icon: "＋", onclick: () => { if (leaveOk()) gal.openWith(adding()); } },
    none: t("memory.nothing_yet_what_the"),
    canLeave: leaveOk,
  });
  const tidyBtn = iconButton("tidy", t("memory.tidying_2"), () => {
    if (!leaveOk()) return;
    gal.openWith(tidyBox);
    refreshTidy();
  });
  const layer = h("div", { class: "model-page mem-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("stage.memory"), hint(t("memory.what_the_family_remembers"))),
      h("div", { class: "head-buttons" }, tidyBtn,
        h("a", { class: "icon-btn", href: "/api/memories/export", download: "", title: t("memory.export_all"), "aria-label": t("memory.export_all") }, icon("download"))),
      h("button", { type: "button", class: "mp-close", onclick: () => { if (leaveOk()) { gal.close(); layer.hidden = true; } } }, t("gallery.close"))),
    h("div", { class: "mp-gallery" }, gal.el));
  document.body.append(layer);

  function chip(on, content, onclick) {
    return h("button", { type: "button", class: `gal-chip${on ? " on" : ""}`, "aria-pressed": String(on), onclick }, ...content);
  }

  // One choice of each kind: the home does the choosing.
  function filters() {
    const choose = (key, value) => () => {
      want[key] = value;
      refresh();
    };
    const people = family();
    if (want.member && want.member !== "family" && !people.some((m) => m.id === want.member)) want.member = "";
    whoBox.replaceChildren(
      chip(want.member === "", [h("span", { class: "gal-label" }, t("memory.everyone_s"))], choose("member", "")),
      chip(want.member === "family", [icon("family", 15), h("span", { class: "gal-label" }, t("memory.the_family_s"))], choose("member", "family")),
      ...people.map((m) => chip(want.member === m.id, [h("span", { class: "dot", style: `background:${m.color}` }), h("span", { class: "gal-label" }, m.name)], choose("member", m.id))));
    layerBox.replaceChildren(...LAYERS.map(([v, word, name]) => chip(want.layer === v, [name ? icon(name, 15) : null, h("span", { class: "gal-label" }, word)].filter(Boolean), choose("layer", v))));
    statusBox.replaceChildren(...STATUS.map(([v, word]) => chip(want.status === v, [h("span", { class: "gal-label" }, word)], choose("status", v))));
    // The home does this choosing too, and the counting: what carries a feeling or has faded is mostly old, and
    // the page is only handed the newest few hundred.
    feltBox.replaceChildren(
      // Each with a dot in the colour its cards are bordered with: the two choices are the key to the colours.
      chip(feltOnly, [h("span", { class: "dot felt" }), h("span", { class: "gal-label" }, t("memory.with_a_feeling", { a: marked.felt }))], () => { feltOnly = !feltOnly; refresh(); }),
      chip(fadedOnly, [h("span", { class: "dot dim" }), h("span", { class: "gal-label" }, t("memory.faded_ones", { a: marked.faded }))], () => { fadedOnly = !fadedOnly; refresh(); }));
  }

  async function act(m, body) {
    try {
      await api("PUT", `/api/memories/${m.id}`, body);
      await refresh();
    } catch (err) { alert(err.message); }
  }

  async function remove(m) {
    if (!confirm(t("memory.delete_this_memory_it"))) return;
    await api("DELETE", `/api/memories/${m.id}`);
    await refresh();
  }

  const pinned = (m) => Boolean(m.pinned);
  const pinBtn = (m) => iconButton("pin", pinned(m) ? t("memory.not_always") : t("memory.always"), (e) => { e.stopPropagation(); act(m, { pinned: !pinned(m) }); }, pinned(m) ? "on" : "");
  const statusBtn = (m) => (m.status === "active"
    ? iconButton("stale", m.layer === "thread" ? t("memory.turn_off") : t("memory.stale_2"), (e) => { e.stopPropagation(); act(m, { status: m.layer === "thread" ? "closed" : "stale" }); })
    : iconButton("undo", t("memory.restore"), (e) => { e.stopPropagation(); act(m, { status: "active" }); }));
  const removeBtn = (m) => iconButton("trash", t("memory.delete"), (e) => { e.stopPropagation(); remove(m); }, "danger");
  // A faded one made clear again, as if it had just come to mind.
  const clearBtn = (m) => (m.faded ? iconButton("undo", t("memory.make_clear"), (e) => { e.stopPropagation(); act(m, { faded: false }); }) : null);

  function card({ m }) {
    // Seen at a glance: a border in the feeling's colour when she said how it felt, with the word itself on
    // the card; a dashed grey one, and paler, when it has faded.
    const marks = `${m.felt ? " felt" : ""}${m.faded ? " dim" : ""}${m.status !== "active" || m.faded ? " faded" : ""}`;
    return h("div", { class: `mem-card${marks}` },
      h("p", { class: "mem-text" }, m.text),
      m.felt ? h("p", { class: "mem-felt", title: t("memory.how_it_felt") }, t("memory.felt_a", { a: m.felt })) : null,
      h("div", { class: "mem-foot" },
        h("span", { class: "dot", style: `background:${m.color}` }), h("span", { class: "small muted mem-name" }, m.name),
        sign(LAYER_ICON[m.layer], LAYER_WORD[m.layer]),
        m.scope === "family" ? sign("family", t("memory.the_family_s")) : null,
        pinned(m) ? sign("pin", t("memory.always")) : null,
        m.faded ? h("span", { class: "tag", title: t("memory.faded_what") }, t("memory.faded")) : null),
      // Only for a mouse: on a phone these are in what the card opens.
      h("div", { class: "mem-actions" },
        iconButton("edit", t("memory.edit"), (e) => {
          e.stopPropagation();
          if (gal.picked === m.id) return startEdit?.();
          editing = m.id;
          gal.select(m.id);
        }),
        pinBtn(m), statusBtn(m), removeBtn(m)));
  }

  let startEdit = null;

  function details(m) {
    unsaved = false;
    const words = h("p", { class: "mem-full" }, m.text);
    const edit = () => {
      const box = h("textarea", { rows: 6, maxlength: 300, value: m.text, oninput: () => { unsaved = true; } });
      words.replaceWith(h("div", { class: "memory-edit" }, box, h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => { unsaved = false; act(m, { text: box.value }); } }, t("memory.save")),
        h("button", { type: "button", onclick: () => { unsaved = false; gal.select(m.id); } }, t("memory.cancel")))));
      box.focus();
    };
    startEdit = edit;
    const facts = [t("memory.noted_a", { a: day(m.created) }), m.source_words,
      m.felt ? t("memory.felt_a", { a: m.felt }) : "",
      m.faded ? t("memory.faded_on_a", { a: day(m.faded) }) : "",
      m.quote ? t("memory.in_your_words_a", { a: m.quote }) : "",
      m.took_in ? t("memory.merged_from_a", { a: m.took_in }) : "",
      m.merged_into ? t("memory.merged_into_a", { a: m.merged_into }) : "",
      m.uses ? t("memory.remembered_a_times_last", { a: m.uses, b: day(m.used) }) : t("memory.not_remembered_yet"),
      m.due ? t("memory.due_to_come_up", { a: day(m.due) }) : ""].filter(Boolean);
    const box = h("div", { class: "fam-details" },
      h("div", { class: "mem-head" }, h("span", { class: "dot", style: `background:${m.color}` }), h("strong", {}, m.name),
        h("span", { class: "tag" }, LAYER_WORD[m.layer]),
        h("span", { class: "tag" }, m.scope === "family" ? t("memory.the_family_s") : t("memory.her_own")),
        pinned(m) ? h("span", { class: "tag pin" }, t("memory.always")) : null,
        m.faded ? h("span", { class: "tag" }, t("memory.faded")) : null),
      words,
      h("div", { class: "row-buttons" }, iconButton("edit", t("memory.edit"), edit), pinBtn(m), statusBtn(m), clearBtn(m),
        m.member ? iconButton(m.scope === "family" ? "lock" : "family", m.scope === "family" ? t("memory.only_she_knows") : t("memory.the_family_knows"),
          () => act(m, { scope: m.scope === "family" ? "private" : "family" })) : null,
        removeBtn(m)),
      h("ul", { class: "mem-facts small muted" }, ...facts.map((f) => h("li", {}, f))));
    if (editing === m.id) {
      editing = null;
      setTimeout(edit);
    }
    return box;
  }

  function adding() {
    const text = h("textarea", { rows: 4, maxlength: 300, required: true, placeholder: t("memory.write_down_something_they") });
    const forWhom = h("select", {}, h("option", { value: "" }, t("memory.the_whole_family_remembers")),
      ...family().map((m) => h("option", { value: m.id }, t("memory.only_a_knows", { a: m.name }))));
    const kind = h("select", {}, ...LAYERS.slice(1).map(([v, l]) => h("option", { value: v }, l)));
    const always = h("input", { type: "checkbox" });
    setTimeout(() => text.focus());
    return h("div", { class: "fam-details" }, h("h3", {}, t("memory.write_one")),
      form(t("memory.note_it"), async () => {
        await api("POST", "/api/memories", { text: text.value, member: forWhom.value, layer: kind.value, pinned: always.checked });
        gal.close();
        await refresh();
      }, text, forWhom, kind, h("label", { class: "check" }, always, t("memory.always_2"))));
  }

  // 整理: which model reads quiet chats and private talks afterwards, and how the last time went.
  const conn = h("select");
  const model = h("input", { type: "text", maxlength: 200 });
  const lastTidy = h("p", { class: "muted small" });
  const tidyNow = h("button", { type: "button" }, t("memory.tidy_now"));

  function showTidy(tidy) {
    conn.replaceChildren(h("option", { value: "" }, t("memory.the_first_connection")), ...tidy.connections.map((c) => h("option", { value: c.id }, c.name)));
    conn.value = tidy.connection_id ?? "";
    model.value = tidy.model;
    model.placeholder = tidy.uses ? t("memory.leave_empty_for_a", { a: tidy.uses.model }) : t("memory.add_a_model_connection");
    const l = tidy.last;
    lastTidy.textContent = !l ? t("memory.not_tidied_yet_it")
      : [l.at ? t("memory.last_tidied_a_b", { a: day(l.at), b: new Date(l.at * 1000).toTimeString().slice(0, 5) }) : "",
        l.what ? (l.merged != null ? t("memory.a_merged_b_marked", { a: l.what, b: l.merged, c: l.stale }) : t("memory.a_noted_b", { a: l.what, b: l.added })) : "", l.error, l.waiting ? t("memory.waiting_a", { a: l.waiting }) : ""].filter(Boolean).join(" · ");
  }

  async function refreshTidy() {
    try { showTidy(await api("GET", "/api/tidy")); } catch { /* the list still shows */ }
  }

  tidyNow.addEventListener("click", async () => {
    tidyNow.disabled = true;
    tidyNow.textContent = t("memory.tidying");
    try {
      showTidy(await api("POST", "/api/tidy/now"));
      refresh();
    } catch (err) { alert(err.message); }
    tidyNow.disabled = false;
    tidyNow.textContent = t("memory.tidy_now");
  });

  const tidyBox = h("div", { class: "fam-details" }, h("h3", {}, t("memory.tidying_2"), hint(t("memory.after_10_quiet_minutes"))),
    form(t("memory.save"), async () => showTidy(await api("PUT", "/api/tidy", { connection_id: conn.value || null, model: model.value })),
      conn, model, [tidyNow]),
    lastTidy);

  // What the home gave back, those matching the search; what is open is shown anew unless it is being typed in.
  function draw() {
    const q = search.value.trim().toLowerCase();
    // (The two marks are chosen by the home; checked here as well for a home not yet restarted onto that.)
    const shown = rows.filter((m) => (!feltOnly || m.felt) && (!fadedOnly || m.faded) && (!q || m.text.toLowerCase().includes(q) || (m.felt || "").toLowerCase().includes(q)));
    gal.show(shown.map((m) => ({ id: m.id, name: m.text, m })));
    if (gal.picked != null && !unsaved) gal.select(gal.picked);
  }

  async function refresh() {
    filters();
    const q = new URLSearchParams(want);
    if (feltOnly) q.set("felt", "true");
    if (fadedOnly) q.set("faded", "true");
    const got = await api("GET", `/api/memories?${q}`);
    rows = got.memories;
    marked = got.marked || { felt: rows.filter((m) => m.felt).length, faded: rows.filter((m) => m.faded).length };
    filters(); // how many carry a feeling or have faded is known now
    draw();
  }

  return {
    open() {
      layer.hidden = false;
      refresh();
    },
    refresh,
    showing: () => !layer.hidden,
  };
}
