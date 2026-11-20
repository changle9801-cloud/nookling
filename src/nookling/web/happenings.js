// 事件 (lively.md, 66, 73, 77, 78): what happens in the home, added by the owner. Opened out, a tab for each kind
// (more as more kinds come), each opening on small cards, one for each thing, that open to all of it (lively.md, 106). 猫猫: one card keeps the cats' models and actions, as the family's are kept; the
// other starts 猫猫上门 (a model, the words it comes with) and has a card for each cat there is, and what has
// happened with them. 天气: a card for each kind of weather: whether it is falling, whether it also comes by
// itself, how long to let it fall now, and what has happened with it. The side panel has the same, shorter.
// Nothing here asks a model.
import { t } from "/static/i18n.js";
import { toggle } from "/static/gallery.js";
import { catStage } from "/static/catstage.js";
import { catThumb } from "/static/thumbs.js";
import { api, h, hint, meter, problem } from "/static/ui.js";
import { withZipsOpened } from "/static/unzip.js";

const LENGTHS = [30, 60, 120]; // minutes of weather the owner can ask for
const SHOWN = 8; // lines of a group's record shown before 「更多」

function when(at) {
  return new Date(at * 1000).toLocaleString(t("notes.locale"), { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const long = (minutes) => (minutes % 60 ? t("happen.minutes", { a: minutes }) : t("happen.hours", { a: minutes / 60 }));

// A model or a batch of actions goes up as it is, a .glb.
async function send(path, file) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "model/gltf-binary" }, body: file });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(problem(data.detail));
  return data;
}

// The picture of one of the cats' models: drawn once in this page (thumbs.js), kept at home after.
function face(model) {
  const img = h("img", { class: "happen-face", alt: "", draggable: "false" });
  catThumb(model).then((src) => { if (src) img.src = src; });
  return img;
}

// The words a cat comes with by default: by what the owner calls its model (the server says the same).
function defaultText(model) {
  const name = (model?.name || "").replace(/\.glb$/i, "");
  if (!/[一-鿿]/.test(name)) return t("happen.text_default");
  return t("happen.text_named", { name: name.replace(/^一只/, "") });
}

// ``sky(kind)``: told what is falling now (rain, snow, or nothing) each time the list comes back, for the house to draw.
// ``cats(list)``: told of every cat the home has a model of, for the house to draw.
export function happeningsPage({ sky, cats } = {}) {
  const body = h("div", { class: "happen-body" });
  const peek = h("div", { class: "happen-peek" }); // the same, shorter, in the side panel
  const TABS = [["cat", "🐈", t("happen.cats")], ["weather", "🌦️", t("happen.weather")]];
  let tab = "cat";
  try {
    tab = TABS.some(([id]) => id === localStorage.getItem("happen.tab")) ? localStorage.getItem("happen.tab") : tab;
  } catch { /* the first tab, then */ }
  const tabs = Object.fromEntries(TABS.map(([id, icon, label]) => [id, h("button", { type: "button", role: "tab",
    onclick: () => {
      tab = id;
      opened.part = ""; // a tab opens on its small cards
      try { localStorage.setItem("happen.tab", id); } catch { /* remembered for this page only */ }
      if (last) draw(last);
    } }, `${icon} ${label}`)]));
  const layer = h("div", { class: "model-page happen-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("happen.title"), hint(t("happen.about"))),
      h("div", { class: "mp-tabs", role: "tablist" }, ...Object.values(tabs)),
      h("button", { type: "button", class: "mp-close", onclick: () => { layer.hidden = true; } }, t("gallery.close"))),
    body);
  document.body.append(layer);
  const trouble = {}; // by what it was about: why it could not be done, shown until something else is done
  let due = 0; // the timer that asks again when a cat is to go on to something else (lively.md, 71)
  let last = null; // what the home last said
  const draft = { model: "", text: "", typed: false }; // 猫猫上门 as the owner is filling it in
  const minutesOf = {}; // by kind of weather: how long the owner would let it fall
  const opened = { record: {}, part: "", act: "", actor: "", pick: "", more: {} };
  const stage = catStage(); // the cats' actions played (lively.md, 106), kept across drawing again // what the owner opened, kept across drawing again

  // Something the owner asked for here: what came of it is drawn; why it could not be is said where it was asked.
  async function tried(about, doing) {
    try {
      const came = await doing();
      for (const key of Object.keys(trouble)) delete trouble[key]; // done: what went wrong before is past
      draw(came);
      return true;
    } catch (err) {
      trouble[about] = err.message;
      if (last) draw(last);
      return false;
    }
  }

  const failed = (about) => (trouble[about] ? h("p", { class: "error small" }, trouble[about]) : null);
  const ofGroup = (r, group) => r.happenings.filter((x) => x.group === group);
  const panel = (cls, icon, title, about, ...inside) => h("section", { class: `happen-group ${cls}` },
    h("header", { class: "happen-group-head" },
      h("span", { class: "happen-group-icon", "aria-hidden": "true" }, icon),
      h("h2", {}, title, about ? hint(about) : null)),
    ...inside);

  // ---- 猫猫: the cats' models and actions; 猫猫上门 and the cats there are ----

  // ---- the cats' actions, each one to be seen played (lively.md, 106), as the family's are on the model page ----

  // Every action there is: in the models' own files and in the batches put in apart, each with the models that
  // have it in their file and the batches it came in.
  function allActions(r) {
    const found = new Map();
    const at = (name) => found.get(name) || found.set(name, { name, models: [], batches: [] }).get(name);
    for (const m of r.models) for (const n of m.own || []) at(n).models.push(m);
    for (const b of r.actions) for (const n of b.clips || []) at(n).batches.push(b);
    const uses = r.action_uses || {};
    const used = (a) => (uses[a.name] || []).length > 0;
    return [...found.values()].sort((a, b) => used(b) - used(a) || a.name.localeCompare(b.name));
  }

  const actFile = (m) => `/api/happenings/cats/${m.id}/file`;
  const batchFile = (b) => `/api/happenings/cat-actions/${b.id}/file`;

  function actionCard(r, a) {
    const uses = (r.action_uses || {})[a.name] || [];
    return h("button", { type: "button", class: `happen-act${opened.act === a.name ? " chosen" : ""}${uses.length ? "" : " unused"}`,
      "aria-pressed": String(opened.act === a.name), onclick: () => { opened.act = a.name; draw(r); } },
    h("span", { class: "happen-act-icon", "aria-hidden": "true" }, "🎬"),
    h("span", { class: "happen-act-name" }, a.name),
    h("span", { class: "muted small" }, uses.length ? uses.join("、") : t("happen.act_unused")));
  }

  // The one picked: a cat doing it, which of the models does it, what the home has a cat do with it, where it is from.
  function actionView(r, a) {
    const uses = (r.action_uses || {})[a.name] || [];
    const doers = a.models.length ? a.models : r.models; // one put in apart: any model, if its bones match
    const actor = doers.find((m) => m.id === opened.actor) || doers[0];
    const note = h("p", { class: "muted small" }, actor ? t("happen.act_loading") : t("happen.models_none"));
    if (actor) {
      stage.show(actFile(actor), r.actions.map(batchFile), a.name)
        .then((ok) => { note.textContent = ok ? t("happen.act_on", { a: actor.name }) : t("happen.act_missing"); })
        .catch(() => { note.textContent = t("happen.act_missing"); });
    }
    return h("div", { class: "happen-act-view" },
      actor ? stage.el : null,
      doers.length > 1 ? h("div", { class: "happen-actors" }, ...doers.map((m) => h("button", { type: "button",
        class: `happen-actor${m === actor ? " chosen" : ""}`, "aria-pressed": String(m === actor), title: m.name,
        onclick: () => { opened.actor = m.id; draw(r); } }, face(m), h("span", { class: "small" }, m.name)))) : null,
      note,
      h("strong", {}, `🎬 ${a.name}`),
      h("p", { class: "small" }, uses.length ? t("happen.act_used", { a: uses.join("、") }) : t("happen.act_unused_about")),
      h("p", { class: "muted small" }, [
        a.models.length ? t(a.models.length === r.models.length ? "happen.act_in_every" : "happen.act_in_some", { a: a.models.length }) : "",
        ...a.batches.map((b) => t("happen.act_in_batch", { a: b.name }))].filter(Boolean).join("；")),
      actor ? h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => stage.again() }, t("happen.act_again"))) : null);
  }

  function actionsList(r) {
    const all = allActions(r);
    if (!all.length) return h("p", { class: "muted small" }, t("happen.known_none"));
    const picked = all.find((a) => a.name === opened.act) || all[0];
    opened.act = picked.name;
    return h("div", { class: "happen-acts" },
      h("div", { class: "happen-act-grid" }, ...all.map((a) => actionCard(r, a))),
      actionView(r, picked));
  }

  function modelsCard(r) {
    const modelIn = h("input", { type: "file", accept: ".glb,.zip,model/gltf-binary,application/zip", multiple: true, hidden: true, onchange: async () => {
      const files = await withZipsOpened([...modelIn.files]).catch(() => []); // a .zip of them too (lively.md, 109)
      modelIn.value = "";
      for (const file of files) {
        if (!await tried("models", () => send(`/api/happenings/cats?name=${encodeURIComponent(file.name.replace(/\.glb$/i, ""))}`, file))) break;
      }
    } });
    const actionsIn = h("input", { type: "file", accept: ".glb,.zip,model/gltf-binary,application/zip", multiple: true, hidden: true, onchange: async () => {
      const files = await withZipsOpened([...actionsIn.files]).catch(() => []);
      actionsIn.value = "";
      for (const file of files) {
        if (!await tried("models", () => send(`/api/happenings/cat-actions?name=${encodeURIComponent(file.name)}`, file))) break;
      }
    } });
    const one = (m) => {
      const name = h("input", { type: "text", maxlength: 60, value: m.name, "aria-label": t("happen.model_name") });
      return h("article", { class: "happen-model-card" }, face(m),
        h("div", { class: "happen-model-text" },
          h("label", { class: "small happen-look" }, h("span", {}, t("happen.model_name")), name),
          h("span", { class: "muted small" }, m.own ? t("happen.model_acts", { a: m.own.length })
            : m.does.length ? t("happen.model_does", { a: m.does.join("、") }) : t("happen.model_still")),
          h("div", { class: "row-buttons" },
            h("button", { type: "button", onclick: () => tried("models", () => api("PATCH", `/api/happenings/cats/${m.id}`, { name: name.value })) }, t("happen.look_save")),
            h("button", { type: "button", onclick: () => tried("models", () => api("DELETE", `/api/happenings/cats/${m.id}`)) }, t("happen.model_remove")))));
    };
    const batch = (b) => h("li", {},
      h("span", {}, b.name), " ",
      h("span", { class: "muted small" }, t("happen.actions_count", { a: b.count })), " ",
      b.does.length ? h("span", { class: "muted small" }, t("happen.model_does", { a: b.does.join("、") })) : null, " ",
      h("button", { type: "button", class: "small", onclick: () => tried("models", () => api("DELETE", `/api/happenings/cat-actions/${b.id}`)) }, t("happen.model_remove")));
    return panel("happen-models-card", "🧶", t("happen.card_models"), "",
      h("h3", { class: "happen-sub" }, t("happen.models"), hint(t("happen.models_about"))),
      r.models.length ? h("div", { class: "happen-models" }, ...r.models.map(one)) : h("p", { class: "muted small" }, t("happen.models_none")),
      h("div", { class: "row-buttons" }, modelIn, h("button", { type: "button", onclick: () => modelIn.click() }, t("happen.model_add"))),
      h("h3", { class: "happen-sub" }, t("happen.actions"), hint(t("happen.actions_about"))),
      r.models.some((m) => m.own) ? actionsList(r) : null,
      h("h3", { class: "happen-sub" }, t("happen.batches")),
      r.actions.length ? h("ul", { class: "happen-batches" }, ...r.actions.map(batch)) : h("p", { class: "muted small" }, t("happen.actions_none")),
      h("div", { class: "row-buttons" }, actionsIn, h("button", { type: "button", onclick: () => actionsIn.click() }, t("happen.actions_add"))),
      failed("models"));
  }

  function visitCard(r) {
    const kind = r.kinds.find((k) => k.id === "cat");
    let form = h("p", { class: "muted small" }, t("happen.no_models"));
    if (r.models.length) {
      const chosen = r.models.find((m) => m.id === draft.model) || r.models[0];
      draft.model = chosen.id;
      if (!draft.typed) {
        draft.text = defaultText(chosen);
      }
      const text = h("input", { type: "text", maxlength: 30, value: draft.text, "aria-label": t("happen.text"),
        oninput: () => { draft.text = text.value; draft.typed = true; } });
      const go = h("button", { type: "button", class: "primary", disabled: Boolean(kind?.cannot), onclick: async () => {
        const said = { kind: "cat", model: draft.model, text: draft.text }; // read now; how it looks is theirs to say (lively.md, 107)
        if (await tried("visit", () => api("POST", "/api/happenings", said))) draft.typed = false; // ready for the next
      } }, t("happen.add_ok"));
      form = h("div", { class: "happen-form" },
        h("p", { class: "small" }, t("happen.pick_model")),
        h("div", { class: "happen-models pick" }, ...r.models.map((m) =>
          h("button", { type: "button", class: `happen-model${draft.model === m.id ? " chosen" : ""}`, "aria-pressed": String(draft.model === m.id),
            onclick: () => { draft.model = m.id; draft.typed = false; draw(r); } },
          face(m), h("span", { class: "small" }, m.name)))),
        h("label", { class: "small happen-look" }, h("span", {}, t("happen.text")), text),
        h("p", { class: "muted small" }, t("happen.look_theirs")),
        h("div", { class: "row-buttons" }, go));
    }
    const cats = ofGroup(r, "animal").filter((x) => x.shows);
    return panel("happen-visit-card", "🐈", t("happen.card_visit"), kind?.about || "",
      kind?.cannot ? h("p", { class: "error small" }, kind.cannot) : null,
      form,
      failed("visit"),
      h("h3", { class: "happen-sub" }, t("happen.cats_now")),
      cats.length ? h("div", { class: "happen-list" }, ...cats.map((x) => card(r, x))) : h("p", { class: "muted small" }, t("happen.no_cats")),
      h("h3", { class: "happen-sub" }, t("happen.log")),
      record(r.log.filter((x) => x.group === "animal"), "animal"));
  }

  // ---- 天气: a card for each kind ----

  function weatherCard(r, x) {
    const minutes = minutesOf[x.id] || 60;
    const fall = h("button", { type: "button", class: "primary",
      onclick: () => tried(x.id, () => api("POST", "/api/happenings", { kind: x.id, minutes })) }, t("happen.fall_now"));
    const stop = h("button", { type: "button", onclick: () => tried(x.id, () => api("POST", `/api/happenings/${x.id}/stop`)) }, t("happen.stop"));
    return panel(`happen-weather-card${x.going ? " going" : ""}`, x.icon, x.title, "",
      h("div", { class: "happen-row" },
        x.going ? h("span", { class: "tag ok" }, t("happen.going")) : h("span", { class: "tag" }, t("happen.not_falling")),
        x.now ? h("span", { class: "happen-now" }, x.now) : null,
        h("label", { class: "happen-auto small" }, h("span", { class: "muted" }, t("happen.auto")),
          toggle({ on: x.on, label: t("happen.switch", { a: x.title }),
            onchange: (on) => tried(x.id, () => api("POST", `/api/happenings/${x.id}`, { on })) }))),
      h("p", { class: "muted small" }, x.about),
      x.facts.length ? h("ul", { class: "happen-facts small" }, ...x.facts.map((f) => h("li", {}, f))) : null,
      x.going ? h("div", { class: "row-buttons" }, stop) : h("div", { class: "happen-row" },
        h("span", { class: "small" }, t("happen.how_long")),
        ...LENGTHS.map((m) => h("button", { type: "button", class: minutes === m ? "chosen" : "", "aria-pressed": String(minutes === m),
          onclick: () => { minutesOf[x.id] = m; draw(r); } }, long(m))),
        fall),
      failed(x.id),
      h("h3", { class: "happen-sub" }, t("happen.log")),
      record(r.log.filter((row) => row.id === x.id), x.id));
  }

  // ---- what there is: a card each ----

  // How hungry a cat is, and how much it likes the home against the mark it stays at (lively.md, 79).
  function gauges(x) {
    if (x.weather || x.liking === undefined) return null;
    const row = (label, value, total, cls, words) => h("div", { class: `happen-gauge ${cls}` },
      h("span", { class: "small" }, label), meter(value, total), h("span", { class: "small muted" }, words));
    return h("div", { class: "happen-gauges" },
      x.hunger === null || x.hunger === undefined ? null
        : row(t("house.hunger"), x.hunger, 100, x.hunger >= 70 ? "hungry" : "", String(x.hunger)),
      x.lives ? null : row(t("happen.liking"), x.liking, x.mark, x.liking >= x.mark ? "enough" : "",
        x.liking >= x.mark ? t("happen.liking_enough", { a: x.liking }) : t("happen.liking_to", { a: x.liking, b: x.mark })));
  }

  // Which of the models a cat is, seen as a picture (lively.md, 106: by name alone the owner could not tell them
  // apart), and changed by picking another picture; ``short``: in the side panel, only seen.
  function catModel(r, x, short = false) {
    const picking = opened.pick === x.id;
    const now = x.model ? r.models.find((m) => m.id === x.model.id) || x.model : null;
    const none = () => h("span", { class: "happen-face happen-face-none", "aria-hidden": "true" }, "—");
    const to = (id) => { opened.pick = ""; tried(x.id, () => api("POST", `/api/happenings/${x.id}/model`, { model: id })); };
    return h("div", { class: "happen-cat-model" },
      h("div", { class: "happen-cat-model-now" },
        now ? face(now) : none(),
        h("div", { class: "happen-model-text" },
          h("span", { class: "small muted" }, t("happen.cat_model")),
          h("strong", {}, now ? now.name : t("happen.no_model")),
          short ? null : h("div", { class: "row-buttons" }, h("button", { type: "button", class: "small", "aria-expanded": String(picking),
            onclick: () => { opened.pick = picking ? "" : x.id; draw(r); } }, t(picking ? "happen.pick_close" : "happen.pick_other"))))),
      picking && !short ? h("div", { class: "happen-models pick happen-cat-pick" },
        ...r.models.map((m) => h("button", { type: "button", class: `happen-model${m.id === now?.id ? " chosen" : ""}`,
          "aria-pressed": String(m.id === now?.id), onclick: () => to(m.id) }, face(m), h("span", { class: "small" }, m.name))),
        h("button", { type: "button", class: `happen-model${now ? "" : " chosen"}`, "aria-pressed": String(!now), onclick: () => to("") },
          none(), h("span", { class: "small" }, t("happen.no_model")))) : null);
  }

  // What a cat's model can do. How it looks is not the owner's to write (lively.md, 107): they see it and say.
  function ofTheCat(r, x) {
    return h("div", { class: "happen-own" },
      x.model ? h("p", { class: "muted small" }, x.model.does.length ? t("happen.model_does", { a: x.model.does.join("、") }) : t("happen.model_still"))
        : h("p", { class: "muted small" }, t("happen.model_none")));
  }

  const folded = (key, ...inside) => h("details", { class: "happen-more", open: Boolean(opened.more[key]),
    ontoggle: (e) => { opened.more[key] = e.target.open; } }, h("summary", { class: "small" }, t("happen.cat_more")), ...inside);

  function card(r, x, short = false) {
    const buttons = x.weather
      ? [x.going ? h("button", { type: "button", onclick: () => tried(x.id, () => api("POST", `/api/happenings/${x.id}/stop`)) }, t("happen.stop")) : null]
      : [x.lives ? null : h("button", { type: "button", disabled: Boolean(x.cannot) || x.going, onclick: () => tried(x.id, () => api("POST", `/api/happenings/${x.id}/now`)) }, t("happen.come_now")),
        h("button", { type: "button", onclick: () => tried(x.id, () => api("POST", `/api/happenings/${x.id}/lives`, { on: !x.lives })) }, t(x.lives ? "happen.unlive" : "happen.live")),
        h("button", { type: "button", onclick: () => { if (window.confirm(t("happen.dismiss_sure"))) tried(x.id, () => api("DELETE", `/api/happenings/${x.id}`)); } }, t("happen.dismiss"))];
    return h("article", { class: `happen-card${x.going ? " going" : ""}` },
      h("header", { class: "happen-head" },
        h("span", { class: "happen-icon", "aria-hidden": "true" }, x.icon),
        h("strong", {}, x.title),
        x.weather ? h("label", { class: "happen-auto small" }, h("span", { class: "muted" }, t("happen.auto")),
          toggle({ on: x.on, label: t("happen.switch", { a: x.title }),
            onchange: (on) => tried(x.id, () => api("POST", `/api/happenings/${x.id}`, { on })) }))
          : x.lives ? h("span", { class: "tag ok" }, t("happen.at_home")) : null),
      x.now ? h("p", { class: "happen-now" }, x.weather ? h("span", { class: "tag ok" }, t("happen.going")) : null, " ", x.now) : null,
      !x.weather && x.event && x.event !== x.title ? h("p", { class: "muted small" }, x.event) : null,
      gauges(x),
      x.weather ? null : catModel(r, x, short),
      x.cannot ? h("p", { class: "error small" }, x.cannot) : null,
      x.weather ? (x.facts.length ? h("ul", { class: "happen-facts small" }, ...x.facts.map((f) => h("li", {}, f))) : null)
        // What is long (how a visit goes, all that is known of it, its look) folds away (lively.md, 106), in the
        // side panel as on the page, each kept open or shut by itself.
        : folded(short ? `peek:${x.id}` : x.id,
          x.facts.length ? h("ul", { class: "happen-facts small" }, ...x.facts.map((f) => h("li", {}, f))) : null,
          short ? null : ofTheCat(r, x),
          short ? null : h("p", { class: "muted small" }, x.about)),
      failed(x.id),
      !short && buttons.some(Boolean) ? h("div", { class: "row-buttons" }, ...buttons) : null);
  }

  // ---- a group's record ----

  function record(rows, group, few = false) {
    if (!rows.length) return h("p", { class: "muted small" }, t("happen.nothing_yet"));
    const all = opened.record[group] && !few;
    const list = h("ul", { class: "happen-log" }, ...rows.slice(0, all ? rows.length : few ? 3 : SHOWN).map((x) =>
      h("li", {}, h("span", { class: "muted small" }, when(x.at)), " ", x.what)));
    if (few || rows.length <= SHOWN) return list;
    return h("div", { class: "happen-record" }, list,
      h("button", { type: "button", class: "small", onclick: () => { opened.record[group] = !all; draw(last); } }, t(all ? "happen.less" : "happen.more")));
  }

  // ---- the tabs ----

  // 猫猫 opens on small cards, one for each thing kept here (lively.md, 106): the models kept, and each kind of
  // event (only 猫猫上门 for now). A card opened shows all of it, with a way back.
  const PARTS = {
    models: { icon: "🧶", title: () => t("happen.card_models"), big: modelsCard,
      line: (r) => {
        if (!r.models.length) return t("happen.tile_models_none");
        const head = r.actions.length ? t("happen.tile_models", { a: r.models.length, b: r.actions.length }) : t("happen.tile_models_only", { a: r.models.length });
        const all = allActions(r).length;
        return all ? `${head} · ${t("happen.tile_known", { a: all })}` : head;
      },
      faces: (r) => r.models },
    visit: { icon: "🐈", title: () => t("happen.card_visit"), big: visitCard,
      line: (r) => {
        const cats = ofGroup(r, "animal").filter((x) => x.shows);
        return cats.length ? t("happen.tile_visit", { a: cats.length, b: cats.map((x) => x.title).join("、") }) : t("happen.tile_visit_none");
      },
      faces: (r) => ofGroup(r, "animal").filter((x) => x.shows && x.model).map((x) => x.model) },
  };

  // 天气 the same: a small card for each kind of weather, whether it is falling and whether it also comes by itself.
  const weatherParts = (r) => Object.fromEntries(ofGroup(r, "weather").map((x) => [x.id, {
    icon: x.icon, title: () => x.title, big: (rr) => weatherCard(rr, ofGroup(rr, "weather").find((y) => y.id === x.id) || x),
    line: () => [x.going ? (x.now || t("happen.going")) : t("happen.not_falling"), x.on ? t("happen.tile_auto") : ""].filter(Boolean).join(" · "),
    faces: () => [], going: x.going }]));

  function tile(r, id, part) {
    const faces = part.faces(r).slice(0, 4);
    return h("button", { type: "button", class: `happen-tile happen-tile-${id}${part.going ? " going" : ""}`, onclick: () => { opened.part = id; draw(r); } },
      h("span", { class: "happen-group-icon", "aria-hidden": "true" }, part.icon),
      h("strong", {}, part.title()),
      h("span", { class: "muted small" }, part.line(r)),
      faces.length ? h("span", { class: "happen-tile-faces" }, ...faces.map(face)) : null);
  }

  function shown(r) {
    for (const [id, button] of Object.entries(tabs)) {
      button.classList.toggle("on", id === tab);
      button.setAttribute("aria-selected", String(id === tab));
    }
    const parts = tab === "weather" ? weatherParts(r) : PARTS;
    const part = parts[opened.part];
    if (part) {
      return h("div", { class: "happen-tab happen-cards" },
        h("div", { class: "row-buttons" }, h("button", { type: "button", class: "happen-back", onclick: () => { opened.part = ""; draw(r); } }, t("happen.back"))),
        part.big(r));
    }
    return h("div", { class: "happen-tab happen-tiles" }, ...Object.entries(parts).map(([id, p]) => tile(r, id, p)));
  }

  // The side panel: each group's cards, short, and the last few things that happened in it.
  function peekGroup(r, g) {
    const cards = ofGroup(r, g.id).filter((x) => x.shows);
    return h("section", { class: "happen-peek-group" },
      h("h3", {}, `${g.icon} ${g.title}`),
      ...cards.map((x) => card(r, x, true)),
      cards.length ? null : h("p", { class: "muted small" }, t(g.id === "animal" ? "happen.no_cats" : "happen.no_weather")),
      record(r.log.filter((x) => x.group === g.id), g.id, true));
  }

  // ``asked``: the owner did something here and this is what came of it. A list that came by itself is not
  // drawn over a line the owner is in the middle of writing.
  function draw(r, asked = true) {
    last = r;
    sky?.(r.enabled ? r.sky : "");
    cats?.(r.enabled ? r.cats || [] : []);
    clearTimeout(due);
    const soonest = Math.min(...(r.enabled ? r.cats || [] : []).filter((c) => c.there && c.doing).map((c) => c.doing.until - c.now));
    if (Number.isFinite(soonest)) due = setTimeout(refresh, Math.max(2, soonest + 1) * 1000);
    const writing = document.activeElement;
    if (!asked && writing?.matches?.("input[type=text]") && (peek.contains(writing) || body.contains(writing))) return;
    if (!r.enabled) {
      peek.replaceChildren(h("p", { class: "muted" }, t("happen.plugin_off")));
      body.replaceChildren(h("section", {}, h("p", { class: "muted" }, t("happen.plugin_off"))));
      return;
    }
    peek.replaceChildren(
      h("div", { class: "row-buttons" }, h("button", { type: "button", class: "primary", onclick: () => { layer.hidden = false; draw(r); } }, t("happen.open"))),
      ...r.groups.map((g) => peekGroup(r, g)));
    body.replaceChildren(shown(r));
  }

  async function refresh() {
    const r = await api("GET", "/api/happenings").catch(() => null);
    if (r) draw(r, false);
  }

  return {
    open() {
      layer.hidden = false;
      refresh();
    },
    refresh,
    panel: peek,
  };
}
