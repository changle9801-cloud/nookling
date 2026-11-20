// 家人 (fewer-words.md, 3): a page of its own over the house. A card for each one: her picture, her name, a few
// signs (which way she thinks, where she is, whether she is asleep). The one picked opens on the right: her role
// card and the rest in four parts, one shown at a time, all saved together.

import { gallery, toggle } from "/static/gallery.js";
import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { memberFace } from "/static/thumbs.js";
import { api, field, form, h, hint, iconButton } from "/static/ui.js";

const ACTIVITY = [["low", t("family.quiet")], ["normal", t("family.average")], ["high", t("family.lively")]];
const COLORS = ["#d9822b", "#3f8f8a", "#c0504d", "#4a73c9", "#8a5cc2", "#5d9b48"];
const PARTS = [["who", "user"], ["talk", "hello"], ["day", "moon"], ["mind", "plug"]];

function money(value, currency) {
  if (value == null) return t("family.no_price");
  return `${currency === "CNY" ? "¥" : "$"}${value < 0.01 && value > 0 ? value.toFixed(4) : value.toFixed(2)}`;
}

// owner: the owner's name; connections(): the connections as last loaded; isProgram(connection): a program on this
// computer, not an API; spent(): reload the spending panel; changed(): the family was reloaded (the chat's @ chips
// follow it).
export function family({ owner, connections, isProgram, spent, changed }) {
  let members = [];
  let figs = []; // the family's models (figures.py), to pick hers from
  let where = {};
  let rooms = [];
  let seenWhere = "";
  let part = "who"; // the part shown: the same one from one member to the next
  let unsaved = false;
  const openPanels = new Set(); // "member id:panel": the panels the owner opened (lively.md, 110), kept as drawn again
  let justSaved = false;

  // What was typed is not thrown away by a stray click on another card.
  const leaveOk = () => {
    if (unsaved && !confirm(t("family.unsaved"))) return false;
    unsaved = false;
    return true;
  };
  const items = () => members.map((m) => ({ id: m.id, name: m.name, member: m }));
  // Her model in 模型管理 (the one she has opened, or the models when she has none).
  const openModels = (m) => document.dispatchEvent(new CustomEvent("open-models",
    { detail: { tab: "people", kind: m?.figure ? `fig:${m.figure}` : null } }));

  const gal = gallery({
    filters: false,
    card,
    open: (it) => details(it.member),
    add: { label: t("family.add_a_family_member"), icon: "＋", onclick: () => { if (leaveOk()) gal.openWith(details(null)); } },
    none: t("family.nobody_lives_here_yet"),
    canLeave: leaveOk,
  });
  const layer = h("div", { class: "model-page fam-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("family.family"), hint(t("family.the_ai_family_who"))),
      h("button", { type: "button", class: "mp-close", onclick: () => { if (leaveOk()) { gal.close(); layer.hidden = true; } } }, t("gallery.close"))),
    h("div", { class: "mp-gallery" }, gal.el));
  document.body.append(layer);

  async function refresh() {
    [members, figs] = await Promise.all([api("GET", "/api/members").then((r) => r.members),
      api("GET", "/api/figures").then((r) => r.figures).catch(() => [])]);
    gal.show(items());
    changed?.();
  }

  // Where everyone is, as the house says: the cards show it, and are drawn again only when it changes.
  function whereabouts(places, roomList) {
    where = places || {};
    rooms = roomList || [];
    const now = JSON.stringify(members.map((m) => [m.id, where[m.id]?.room, where[m.id]?.why, where[m.id]?.pose, where[m.id]?.doing]));
    if (now !== seenWhere) {
      seenWhere = now;
      if (!layer.hidden) gal.show(items());
    }
  }

  function card({ member: m }) {
    const spot = where[m.id];
    const away = !m.at_home || spot?.pose === "out";
    const room = rooms.find((r) => r.id === spot?.room);
    const conn = connections().find((c) => c.id === m.connection_id);
    const thinks = conn ? t("family.thinks_with_a_b", { a: m.connection, b: m.runs_on }) : "";
    return h("div", { class: `fam-card${away ? " off" : ""}`, title: m.name }, memberFace(m),
      h("span", { class: "gal-name" }, m.name),
      h("span", { class: "fam-signs small muted" },
        conn ? h("span", { title: thinks, "aria-label": thinks }, icon(isProgram(conn) ? "terminal" : "plug", 15)) : null,
        spot?.why === "sleep" ? h("span", { title: t("family.asleep"), "aria-label": t("family.asleep") }, icon("moon", 15)) : null,
        away ? h("span", {}, t("family.away")) : room ? h("span", {}, room.name) : null),
      spot?.doing && !away ? h("span", { class: "small fam-doing", title: spot.doing }, spot.doing) : null,
      m.connection ? null : h("span", { class: "ext-dot", title: t("family.no_model_connection_yet"), "aria-label": t("family.no_model_connection_yet") }));
  }

  // Her picture, her name, saying hello and letting her go.
  function head(m) {
    const result = h("p", { class: "result", hidden: true });
    const hello = iconButton("hello", t("family.say_hello"), async () => {
      hello.disabled = true;
      result.hidden = false;
      result.className = "result";
      result.textContent = t("family.a_is_thinking", { a: m.name });
      try {
        const r = await api("POST", `/api/members/${m.id}/hello`);
        const conn = connections().find((c) => c.name === m.connection);
        result.textContent = `${m.name}：${r.text}`;
        result.append(h("span", { class: "muted" }, t("family.a_b_c_s", { a: r.model, b: money(r.cost, conn?.currency), c: (r.ms / 1000).toFixed(1) })));
        result.classList.add("ok");
      } catch (err) {
        result.textContent = err.message;
        result.classList.add("bad");
      } finally {
        hello.disabled = false;
        spent();
      }
    });
    const leave = iconButton("trash", t("family.delete"), async () => {
      if (!confirm(t("family.let_a_leave_this", { a: m.name }))) return;
      await api("DELETE", `/api/members/${m.id}`);
      unsaved = false;
      await refresh();
    }, "quiet-danger");
    return [h("div", { class: "fam-head" },
      h("button", { type: "button", class: "fam-face", title: t("family.change_in_models"), "aria-label": t("family.change_in_models"), onclick: () => openModels(m) },
        memberFace(m), h("span", { class: "fam-face-mark" }, icon("models", 14))),
      h("div", { class: "fam-who" }, h("h3", {}, m.name), m.tagline ? h("p", { class: "small muted" }, m.tagline) : null),
      h("div", { class: "head-buttons" }, hello, leave)),
    // What she is doing and means to do (lively.md, 110): across the page under her name, two lines each until
    // clicked; a day's plan ran to a paragraph in a column a few characters wide.
    where[m.id]?.doing || m.plan ? h("div", { class: "fam-now" },
      ...[[where[m.id]?.doing, "", "family.now"], [m.plan, " plan", "family.plan"]].filter(([text]) => text).map(([text, cls, key]) =>
        h("div", { class: "fam-now-line clamped", title: t("family.now_more"), onclick: (e) => e.currentTarget.classList.toggle("clamped") },
          h("span", { class: `fam-now-sign${cls}` }, t(key)), text))) : null,
    interestsOf(m), changedHerself(m), result];
  }

  // What she has changed of her own card. What the owner wrote was where she started; any change can be put back.
  function changedHerself(m) {
    const changes = m.card_changes || [];
    if (!changes.length) return null;
    const back = async (c) => {
      if (unsaved && !confirm(t("family.card_back_unsaved"))) return;
      await api("POST", `/api/members/${m.id}/card-changes/${c.id}/undo`).catch((e) => alert(e.message));
      unsaved = false;
      await refresh();
      gal.openWith(details(members.find((x) => x.id === m.id)));  // the form too: saving it must not bring her words back
    };
    return h("details", { class: "fam-panel p-changes fam-changes" },
      h("summary", {}, h("span", { class: "fam-panel-sign", "aria-hidden": "true" }, "✏️"), t("family.card_changes", { a: changes.length })),
      ...changes.map((c) => h("div", { class: "fam-item" },
        h("strong", {}, c.label), " ",
        h("span", { class: "small muted" }, new Date(c.at * 1000).toLocaleString()),
        c.why ? h("div", { class: "small" }, c.why) : null,
        h("div", { class: "small muted fam-card-text" }, t("family.card_before"), c.before || t("family.card_empty")),
        h("div", { class: "small fam-card-text" }, t("family.card_after"), c.after || t("family.card_empty")),
        c.undone ? h("span", { class: "small muted" }, t("family.card_put_back"))
          : h("button", { type: "button", class: "link", onclick: () => back(c) }, t("family.card_put_it_back")))));
  }

  // What she is on about lately, and the kinds of thing she is into: added up from what she leaves after using
  // something. Each its own panel (lively.md, 57): what she follows, her tags, what is on her mind, what she has
  // learnt; each thing in it a small card, the words that matter first and the numbers after, small.
  function interestsOf(m) {
    const { following = [], tags = [], start = [] } = m.taste || {};
    const { open = [], closed = [] } = m.cares || {};
    const skills = m.skills || [];
    const { held = [], once = [], dropped = [] } = m.views || {};
    if (![following, tags, start, open, closed, skills, held, once].some((x) => x.length)) return h("p", { class: "small muted fam-interests" }, t("family.no_interests_yet"));
    const since = (at) => {
      const hours = (Date.now() / 1000 - at) / 3600;
      return hours < 1 ? t("family.care_just_now") : hours < 24 ? t("family.care_hours_ago", { a: Math.round(hours) }) : t("family.care_days_ago", { a: Math.round(hours / 24) });
    };
    const ended = (x) => x.status !== "settled" ? t(`family.care_${x.status}`)
      : x.kind && x.kind !== "wonder" ? x.answer : t("family.care_settled", { a: x.answer });
    const kind = (x) => x.kind && x.kind !== "wonder" ? t(`family.care_kind_${x.kind}`) : "";
    const most = Math.max(1, ...tags.map((x) => x.score));
    const how = (x) => x.tired ? ["tired", t("family.tired")] : x.new ? ["new", t("family.new_tag")] : [x.trend, t(`family.trend_${x.trend}`)];
    // Each panel folded (lively.md, 110): its name, how many, and the first few beside it; open, all of it.
    const panel = (cls, sign, title, n, preview, ...body) => {
      const key = `${m.id}:${cls}`;
      return h("details", { class: `fam-panel ${cls}`, open: openPanels.has(key),
        ontoggle: (e) => { if (e.target.open) openPanels.add(key); else openPanels.delete(key); } },
      h("summary", {}, h("span", { class: "fam-panel-sign", "aria-hidden": "true" }, sign), title,
        n ? h("span", { class: "fam-count" }, String(n)) : null,
        preview.length ? h("span", { class: "fam-preview" }, preview.join("、")) : null), ...body);
    };
    const short = (text, most = 14) => (text.length > most ? `${text.slice(0, most)}…` : text);
    return h("div", { class: "fam-panels fam-interests" },
      following.length ? panel("p-following", "👀", t("family.following"), following.length, following.slice(0, 3).map((x) => short(x.thing)),
        ...following.map((x) => h("div", { class: "fam-item" },
          h("div", { class: "fam-item-top" }, h("strong", {}, x.thing),
            h("span", { class: "fam-pill" }, x.days > 1 ? t("family.times_over_days", { a: x.days, b: x.times }) : t("family.times", { a: x.times }))),
          x.words ? h("div", { class: "fam-quote" }, x.words) : null))) : null,
      tags.length || start.length ? panel("p-tags", "🏷️", t("family.tags"), tags.length, tags.slice(0, 4).map((x) => x.tag),
        ...tags.map((x) => {
          const [state, said] = how(x);
          return h("div", { class: "fam-tag", title: t("family.tag_score", { a: x.score, b: x.times }) },
            h("span", { class: "fam-tag-name" }, x.tag),
            h("span", { class: "fam-tag-bar" }, h("span", { class: x.tired ? "tired" : "", style: `width:${Math.max(4, (x.score / most) * 100)}%` })),
            h("span", { class: `fam-pill fam-how-${state}` }, said));
        }),
        start.length ? h("div", { class: "fam-start" }, h("span", { class: "small muted" }, t("family.start_likes_label")),
          ...start.map((x) => h("span", { class: "fam-chip" }, x.name))) : null) : null,
      open.length || closed.length ? panel("p-cares", "💭", t("family.cares"), open.length, open.slice(0, 2).map((x) => short(x.text)),
        ...open.map((x) => h("div", { class: "fam-item" },
          h("div", { class: "fam-item-top" }, h("strong", {}, x.text), kind(x) ? h("span", { class: "fam-pill" }, kind(x)) : null),
          h("div", { class: "fam-meta" }, [since(x.at), x.tries ? t("family.care_tries", { a: x.tries }) : "", t("family.care_pull", { a: Math.round(x.pull * 100) })].filter(Boolean).join(" · ")))),
        closed.length ? h("details", { class: "fam-closed" }, h("summary", { class: "small muted" }, t("family.cares_closed", { a: closed.length })),
          ...closed.map((x) => h("div", { class: "fam-item done" }, h("span", {}, `${kind(x) ? `${kind(x)} ` : ""}${x.text}`),
            h("span", { class: "fam-meta" }, ` → ${ended(x)}`)))) : null) : null,
      skills.length ? panel("p-skills", "🛠️", t("family.skills"), skills.length, skills.slice(0, 3).map((x) => short(x.what)),
        ...skills.map((x) => h("div", { class: "fam-item" },
          h("div", { class: "fam-item-top" }, h("strong", {}, x.what), x.tried ? null : h("span", { class: "fam-pill" }, t("family.skill_heard", { a: x.taught_by }))),
          x.how ? h("div", { class: "fam-meta" }, x.how) : null))) : null,
      // What she has said she thinks (lively.md, 69): hers once said on two occasions; said once, dimmed.
      held.length || once.length ? panel("p-views", "🗣️", t("family.views"), held.length, [...held, ...once].slice(0, 2).map((x) => short(x.about)),
        ...[...held, ...once].map((x) => h("div", { class: `fam-item${x.status === "held" ? "" : " once"}` },
          h("div", { class: "fam-item-top" }, h("strong", {}, x.about),
            h("span", { class: "fam-pill" }, x.status === "held" ? t("family.view_said", { a: x.said }) : t("family.view_once"))),
          h("div", { class: "fam-quote" }, x.text), h("div", { class: "fam-meta" }, since(x.last)))),
        dropped.length ? h("details", { class: "fam-closed" }, h("summary", { class: "small muted" }, t("family.views_dropped", { a: dropped.length })),
          ...dropped.map((x) => h("div", { class: "fam-item done" }, h("span", {}, `${x.about}：${x.text}`),
            x.why ? h("span", { class: "fam-meta" }, ` → ${x.why}`) : null))) : null) : null);
  }

  function details(m) {
    const isNew = !m;
    m ??= { color: COLORS[members.length % COLORS.length], activity: "normal", at_home: true, aliases: [] };
    unsaved = false;
    const conns = connections();
    const input = (props) => h("input", props);
    const area = (value, rows, placeholder) => h("textarea", { value, rows, placeholder });
    const name = input({ value: m.name, maxlength: 20, required: true });
    const ownerCalls = input({ value: m.owner_calls, maxlength: 20, placeholder: t("family.leave_empty_to_call") });
    const callsOwner = input({ value: m.calls_owner, maxlength: 20, placeholder: owner });
    const aliases = input({ value: (m.aliases || []).join("，"), placeholder: t("family.comma_separated_8_at") });
    const tagline = input({ value: m.tagline, maxlength: 120, placeholder: t("family.one_line_about_her") });
    const persona = area(m.persona, 7, t("family.who_she_is_her"));
    const style = area(m.style, 5, t("family.how_long_she_talks"));
    const relationships = area(m.relationships, 3, t("family.how_she_relates_to"));
    const examples = area(m.examples, 7, t("family.one_thing_she_d"));
    const interests = input({ value: m.interests, placeholder: t("family.comma_separated_like_astronomy") });
    const appearance = area(m.appearance, 3, t("family.what_she_looks_like"));
    // Her model: one of the library's, or none (the simple figure); several of the family may share one.
    const look = h("select", {}, h("option", { value: "" }, t("family.figure_none")),
      ...figs.map((f) => h("option", { value: f.id }, f.names.length && !f.members.includes(m.id)
        ? t("family.figure_shared", { name: f.name, names: f.names.join("、") }) : f.name)));
    look.value = m.figure || "";
    const lookBox = h("div", { class: "row-buttons" }, look,
      h("button", { type: "button", class: "link", onclick: () => openModels(null) }, t("family.figure_add")));
    const color = input({ type: "color", value: m.color });
    const activity = h("select", {}, ...ACTIVITY.map(([v, label]) => h("option", { value: v }, label)));
    const sleep = input({ value: m.sleep || "", maxlength: 11, placeholder: t("family.like_23_30_07") });
    activity.value = m.activity;
    const atHome = toggle({ on: m.at_home, label: t("family.at_home"), onchange: () => { unsaved = true; } });
    const conn = h("select", {}, h("option", { value: "" }, t("family.not_now")),
      ...conns.map((c) => h("option", { value: c.id }, `${c.name}（${c.model}）`)));
    conn.value = m.connection_id ?? (isNew && conns.length ? conns[0].id : "");
    const model = input({ value: m.model, maxlength: 100 });
    const modelHint = () => {
      const c = conns.find((x) => String(x.id) === conn.value);
      model.placeholder = c ? t("family.leave_empty_for_the", { a: c.model }) : t("family.pick_a_connection_first");
    };
    conn.addEventListener("change", modelHint);
    modelHint();

    const body = () => ({ name: name.value, owner_calls: ownerCalls.value, calls_owner: callsOwner.value,
      aliases: aliases.value, tagline: tagline.value, persona: persona.value, style: style.value,
      relationships: relationships.value, examples: examples.value, interests: interests.value,
      appearance: appearance.value, color: color.value, activity: activity.value, at_home: atHome.getAttribute("aria-checked") === "true",
      sleep: sleep.value,
      connection_id: conn.value || null, model: model.value });

    const boxes = {
      who: [field(t("family.name"), name), field(t("family.one_line_about_her_2"), tagline), field(t("family.who_she_is"), persona),
        field(t("family.interests"), interests, t("family.she_ll_look_for")), field(t("family.looks"), appearance),
        field(t("family.figure"), lookBox, t("family.figure_hint")),
        field(t("family.relationships"), relationships), field(t("family.colour"), color, t("family.for_her_bubbles_and"))],
      talk: [h("div", { class: "two" }, field(t("family.you_call_her"), ownerCalls), field(t("family.she_calls_you"), callsOwner)),
        field(t("family.other_names"), aliases, t("family.these_names_in_the")), field(t("family.how_she_talks"), style),
        field(t("family.how_she_sounds"), examples, t("family.for_her_tone_she"))],
      day: [h("div", { class: "fam-row" }, h("span", {}, t("family.at_home").trim()), atHome),
        field(t("family.sleeping_hours"), sleep, t("family.your_time_asleep_she")), field(t("family.how_lively"), activity)],
      mind: [field(t("family.which_connection_she_thinks"), conn, t("family.changing_it_doesn_t")), field(t("family.model"), model)],
    };
    const parts = Object.fromEntries(Object.entries(boxes).map(([key, fields]) => [key, h("div", { class: "fam-part" }, ...fields)]));
    const draft = isNew ? drafter({ name, callsOwner, fill: { tagline, persona, style, relationships, examples, interests, appearance } }) : null;
    const tabs = PARTS.map(([key, sign]) => h("button", { type: "button", class: "fam-tab", "data-part": key, onclick: () => showPart(key) },
      icon(sign), t(`family.part.${key}`)));
    function showPart(key) {
      part = key;
      for (const [k, el] of Object.entries(parts)) el.hidden = k !== key;
      for (const tab of tabs) tab.classList.toggle("on", tab.dataset.part === key);
      if (draft) draft.hidden = key !== "who";
    }

    const saved = justSaved ? h("span", { class: "small muted" }, t("family.saved")) : null;
    justSaved = false;
    const sheet = form(t("family.save"), async () => {
      const done = await api(isNew ? "POST" : "PUT", isNew ? "/api/members" : `/api/members/${m.id}`, body());
      if (look.value !== (m.figure || "")) await api("PUT", `/api/members/${done.id}/figure`, { figure: look.value || null });
      unsaved = false;
      justSaved = true;
      await refresh();
      gal.select(isNew ? done.id : m.id);
    }, ...Object.values(parts), saved ? [saved] : []);
    sheet.addEventListener("input", () => { unsaved = true; saved?.remove(); });
    // A box that must be filled but is in a part not showing: the browser says nothing about it. Go and show it.
    sheet.addEventListener("invalid", (e) => {
      const box = e.target.closest(".fam-part");
      const key = Object.entries(parts).find(([, el]) => el === box)?.[0];
      if (key && key !== part) {
        showPart(key);
        setTimeout(() => e.target.reportValidity());
      }
    }, true);
    showPart(isNew ? "who" : part); // someone new starts with her name
    if (isNew) setTimeout(() => name.focus());
    return h("div", { class: "fam-details" },
      ...(isNew ? [h("h3", {}, t("family.add_a_family_member"))] : head(m)),
      h("div", { class: "fam-tabs" }, ...tabs), draft, sheet);
  }

  // "Let a model draft it": a few answers in, the card's fields filled in for the owner to edit.
  function drafter({ name, callsOwner, fill }) {
    const conns = connections();
    const about = h("textarea", { rows: 2, placeholder: t("family.like_a_quiet_night") });
    const likes = h("input", { placeholder: t("family.like_stars_coffee_old") });
    const voice = h("input", { placeholder: t("family.like_speaks_slowly_like") });
    const conn = h("select", {}, ...conns.map((c) => h("option", { value: c.id }, `${c.name}（${c.model}）`)));
    const note = h("small", { class: "muted" });
    const go = h("button", {
      type: "button",
      disabled: !conns.length,
      onclick: async () => {
        go.disabled = true;
        note.textContent = t("family.writing");
        try {
          const card = await api("POST", "/api/members/draft", { connection_id: conn.value, answers: {
            name: name.value, about: about.value, calls_owner: callsOwner.value, likes: likes.value, voice: voice.value } });
          for (const [key, el] of Object.entries(fill)) if (card[key]) el.value = card[key];
          unsaved = true;
          note.textContent = t("family.done_filled_in_below");
        } catch (err) {
          note.textContent = err.message;
        } finally {
          go.disabled = false;
          spent();
        }
      },
    }, t("family.write_one_for_me"));
    return h("details", { class: "drafter" },
      h("summary", {}, t("family.not_sure_what_to"), hint(t("family.her_name_and_she"))),
      field(t("family.what_kind_of_person"), about),
      h("div", { class: "two" }, field(t("family.what_she_likes"), likes), field(t("family.what_her_voice_feels"), voice)),
      conns.length ? h("div", { class: "with-button" }, field(t("family.draft_with_which_connection"), conn), go)
        : h("p", { class: "muted small" }, t("family.add_a_model_connection")),
      note);
  }

  return {
    open(id) {
      layer.hidden = false;
      gal.show(items());
      if (id) gal.select(id);
    },
    // Straight to the form for someone new (the panel's empty family has no gallery tile to press).
    add() {
      layer.hidden = false;
      gal.show(items());
      gal.openWith(details(null));
    },
    refresh,
    whereabouts,
    list: () => members,
    interests: interestsOf,
    names: () => Object.fromEntries(members.map((m) => [m.id, m.name])),
  };
}
