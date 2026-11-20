// 设置 → 连接 (fewer-words.md, 4): the model connections the family thinks with, a card each: which way it runs, its
// name and model, this month's money and today's calls against its own limits (red when one is reached). The one
// picked opens on the right: trying it, and its settings.

import { gallery } from "/static/gallery.js";
import { has, t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, field, form, h, iconButton, meter } from "/static/ui.js";

const SIGN = { USD: "$", CNY: "¥" };
const EFFORTS = [["", t("home.default")], ["low", "low"], ["medium", "medium"], ["high", "high"], ["xhigh", "xhigh"], ["max", "max"]];

export function money(value, currency) {
  if (value == null) return "—";
  const sign = SIGN[currency] || `${currency} `;
  return `${sign}${value < 0.01 && value > 0 ? value.toFixed(4) : value.toFixed(2)}`;
}

export function tokens(n) {
  return n >= 10000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

// The starting points and kinds the home knows, in the owner's language: the server names them in Chinese, and a
// plugin's own kind keeps its own words unless there are words for it here (conn_kind.<id>…, conn_preset.<id>).
function localize(state) {
  const word = (key, said) => (has(key) ? t(key) : said);
  for (const p of state.presets) p.label = word(`conn_preset.${p.id}`, p.label);
  for (const k of state.kinds) {
    const at = `conn_kind.${k.id}`;
    k.label = word(at, k.label);
    if (k.hint) k.hint = word(`${at}.hint`, k.hint);
    if (k.model_hint) k.model_hint = word(`${at}.model_hint`, k.model_hint);
    k.form = (k.form || []).map((f) => ({
      ...f,
      label: word(`${at}.${f.key}`, f.label),
      hint: f.hint && word(`${at}.${f.key}.hint`, f.hint),
      choices: f.choices && f.choices.map(([v, label]) => [v, word(`${at}.${f.key}.${v}`, label)]),
    }));
  }
  return state;
}

// changed(): a connection was added, changed or deleted (load everything that shows them). spent(): a call was made.
export function connectionsPart({ changed, spent }) {
  let state = { connections: [], kinds: [], presets: [], claude_prices: {} };
  let unsaved = false;
  let justSaved = false;
  const kindOf = (id) => state.kinds.find((k) => k.id === id) || { id, label: id, on: false };
  const leaveOk = () => {
    if (unsaved && !confirm(t("family.unsaved"))) return false;
    unsaved = false;
    return true;
  };

  const gal = gallery({
    filters: false,
    card,
    open: (it) => details(it.c),
    add: { label: t("home.add_a_connection"), icon: "＋", onclick: () => { if (leaveOk()) gal.openWith(details(null)); } },
    none: t("home.no_connections_yet_the"),
    canLeave: leaveOk,
  });

  async function load() {
    state = localize(await api("GET", "/api/connections"));
    gal.show(state.connections.map((c) => ({ id: c.id, name: c.name, c })));
  }

  function card({ c }) {
    const k = kindOf(c.kind);
    const use = c.use || { month: 0, today_calls: 0 };
    const monthFull = c.limit_month != null && use.month >= c.limit_month;
    const callsFull = c.limit_calls != null && use.today_calls >= c.limit_calls;
    const trouble = monthFull || callsFull ? t("home.limit_reached") : k.on ? "" : t("home.a_is_off", { a: k.plugin || t("ext.tab.plugins") });
    return h("div", { class: "conn-card", title: c.name },
      h("div", { class: "conn-top" }, h("span", { class: "conn-sign" }, icon(k.command ? "terminal" : "plug", 20)),
        h("div", { class: "conn-name" }, h("span", { class: "gal-name" }, c.name),
          h("span", { class: "small muted" }, c.model || (k.command ? t("home.default_model") : "")))),
      k.command ? null : h("div", { class: `conn-use small${monthFull ? " bad" : ""}` },
        c.limit_month != null ? t("home.month_of", { a: money(use.month, c.currency), b: money(c.limit_month, c.currency) })
          : t("home.month_spent", { a: money(use.month, c.currency) }),
        c.limit_month != null ? meter(use.month, c.limit_month) : null),
      h("div", { class: `conn-use small${callsFull ? " bad" : " muted"}` },
        c.limit_calls != null ? t("home.calls_of", { a: use.today_calls, b: c.limit_calls }) : t("home.calls_today", { a: use.today_calls }),
        c.limit_calls != null ? meter(use.today_calls, c.limit_calls) : null),
      trouble ? h("span", { class: "ext-dot", title: trouble, "aria-label": trouble }) : null);
  }

  // Its name, what it is, trying it and deleting it.
  function head(c) {
    const result = h("p", { class: "result", hidden: true });
    const tryBtn = iconButton("try", t("home.try_it"), async () => {
      tryBtn.disabled = true;
      result.hidden = false;
      result.className = "result";
      result.textContent = t("home.asking_it");
      try {
        const r = await api("POST", `/api/connections/${c.id}/try`);
        const used = r.usage.input_tokens + r.usage.cache_read_tokens + r.usage.cache_write_tokens + r.usage.output_tokens;
        result.textContent = t("home.a_b_c_tokens", { a: r.text, b: r.model, c: tokens(used), d: money(r.cost, c.currency), e: (r.ms / 1000).toFixed(1) });
        result.classList.add("ok");
      } catch (err) {
        result.textContent = err.message;
        result.classList.add("bad");
      } finally {
        tryBtn.disabled = false;
        await spent();
      }
    });
    const k = kindOf(c.kind);
    const prices = k.command ? (k.subscription ? t("home.subscription_not_charged_by")
      : t("home.runs_on_this_computer"))
      : c.price_in != null && c.price_out != null
        ? t("home.in_a_out_b", { a: money(c.price_in, c.currency), b: money(c.price_out, c.currency) }) : t("home.no_prices_tokens_are");
    return [h("div", { class: "fam-head" },
      h("span", { class: "conn-sign big" }, icon(k.command ? "terminal" : "plug", 26)),
      h("div", { class: "fam-who" },
        h("h3", {}, c.name, k.risky ? h("span", { class: "tag warn", title: t("home.the_nook_doesn_t") }, t("home.can_t_make_sure")) : null),
        h("p", { class: "small muted" }, [k.label, c.effort && t("home.thinking_a", { a: c.effort }),
          k.command ? (c.command ? t("home.program_a", { a: c.command }) : "") : c.key_hint ? `key ${c.key_hint}` : t("home.no_key"),
          k.on ? "" : t("home.a_is_off", { a: k.plugin || t("ext.tab.plugins") })].filter(Boolean).join(" · ")),
        h("p", { class: "small muted" }, prices)),
      h("div", { class: "head-buttons" }, tryBtn, iconButton("trash", t("home.delete"), async () => {
        if (!confirm(t("home.delete_a_the_family", { a: c.name }))) return;
        await api("DELETE", `/api/connections/${c.id}`);
        unsaved = false;
        await changed();
      }, "quiet-danger"))), result];
  }

  function details(c) {
    const isNew = !c;
    unsaved = false;
    c ??= { kind: "openai", base_url: "", model: "", effort: "", currency: "USD" };
    const input = (props) => h("input", props);
    const preset = h("select", {}, h("option", { value: "" }, t("home.pick_a_starting_point")),
      ...state.presets.map((p) => h("option", { value: p.id }, p.label)));
    const name = input({ value: c.name, maxlength: 30, required: true });
    const kind = h("select", {}, ...state.kinds.filter((k) => k.on || k.id === c.kind)
      .map((k) => h("option", { value: k.id }, k.label)));
    kind.value = c.kind;
    const program = input({ value: c.command || "", placeholder: t("home.leave_empty_to_look") });
    const baseUrl = input({ value: c.base_url, placeholder: "https://…/v1" });
    const key = input({ type: "password", autocomplete: "off",
      placeholder: isNew ? t("home.local_models_need_none") : c.key_hint ? t("home.saved_a_leave_empty", { a: c.key_hint }) : t("home.no_key") });
    const clearKey = h("input", { type: "checkbox" });
    const model = input({ value: c.model, required: true, autocomplete: "off", placeholder: t("home.like_deepseek_chat") });
    // The listed models in a menu of our own: a datalist only shows the ones matching what's already in the box,
    // so with a model filled in there was nothing else to pick. Opened, it shows them all; typing narrows it.
    let modelList = [];
    let lit = -1;
    const menu = h("div", { class: "model-menu", role: "listbox", hidden: true });
    const pick = (m) => {
      model.value = m;
      menu.hidden = true;
      model.dispatchEvent(new Event("change"));
    };
    const showMenu = (all) => {
      const q = all ? "" : model.value.trim().toLowerCase();
      const shown = modelList.filter((m) => m.toLowerCase().includes(q));
      lit = shown.indexOf(model.value.trim());
      menu.replaceChildren(...shown.map((m, i) => h("div", {
        role: "option", class: i === lit ? "lit" : "", "aria-selected": m === model.value.trim() ? "true" : "false",
        onmousedown: (e) => { e.preventDefault(); pick(m); },
      }, m)));
      menu.hidden = !shown.length;
    };
    model.addEventListener("click", () => { if (modelList.length) showMenu(menu.hidden); });
    model.addEventListener("input", () => { if (modelList.length) showMenu(false); });
    model.addEventListener("blur", () => { menu.hidden = true; });
    model.addEventListener("keydown", (e) => {
      if (!modelList.length) return;
      const items = [...menu.children];
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (menu.hidden) { showMenu(true); return; }
        lit = (lit + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((el, i) => el.classList.toggle("lit", i === lit));
        items[lit]?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter" && !menu.hidden && items[lit]) {
        e.preventDefault();
        pick(items[lit].textContent);
      } else if (e.key === "Escape" && !menu.hidden) {
        e.preventDefault();
        menu.hidden = true;
      }
    });
    const modelBox = h("div", { class: "model-pick" }, model, menu);
    const listNote = h("small", { class: "muted" });
    const effort = h("select", {}, ...EFFORTS.map(([v, label]) => h("option", { value: v }, label)));
    effort.value = c.effort || "";
    const priceIn = input({ value: c.price_in ?? "", inputmode: "decimal", placeholder: t("home.leave_empty_if_unsure") });
    const priceOut = input({ value: c.price_out ?? "", inputmode: "decimal" });
    const priceCached = input({ value: c.price_cached ?? "", inputmode: "decimal", placeholder: t("home.same_as_input") });
    const currency = h("select", {}, h("option", { value: "USD" }, t("home.us_dollars")), h("option", { value: "CNY" }, t("home.yuan")));
    currency.value = c.currency;
    const limitMonth = input({ value: c.limit_month ?? "", inputmode: "decimal", placeholder: t("budget.no_limit") });
    const limitCalls = input({ value: c.limit_calls ?? "", inputmode: "numeric", placeholder: t("budget.no_limit") });
    const limitDay = input({ value: c.limit_day ?? "", inputmode: "numeric", placeholder: "1" });

    const claudePrices = () => {
      const p = state.claude_prices[model.value.trim()];
      if (kind.value !== "anthropic" || !p || priceIn.value || priceOut.value) return;
      [priceIn.value, priceOut.value, priceCached.value] = [p[0], p[1], p[2] ?? ""];
      currency.value = "USD";
    };
    model.addEventListener("change", claudePrices);
    preset.addEventListener("change", () => {
      const p = state.presets.find((x) => x.id === preset.value);
      if (!p) return;
      kind.value = p.kind;
      shape();
      baseUrl.value = p.base_url;
      currency.value = p.currency || "USD";
      model.value = p.model || "";
      if (!name.value) name.value = p.label.replace(/\s*[（(].*$/, "");
      claudePrices();
    });
    const listModels = h("button", {
      type: "button",
      onclick: async () => {
        listNote.textContent = t("home.asking");
        try {
          const r = await api("POST", "/api/connections/models",
            { id: c.id, kind: kind.value, base_url: baseUrl.value, api_key: key.value });
          modelList = r.models;
          listNote.textContent = r.models.length ? t("home.a_found_pick_one", { a: r.models.length }) : t("home.it_lists_no_models");
          if (r.models.length) { model.focus(); showMenu(true); }
        } catch (err) {
          listNote.textContent = err.message;
        }
      },
    }, t("home.list_models"));

    // A kind's own settings (another command-line agent: its arguments, how the prompt goes in and the answer
    // comes out), and the owner's word that they know its tools can't be made sure to be off.
    let saved = {};
    try { saved = JSON.parse(c.options || "{}"); } catch { saved = {}; }
    const ownBox = h("div", { class: "kind-own" });
    let own = {};
    const risk = h("input", { type: "checkbox" });
    const riskBox = h("label", { class: "check small warn-box" }, risk,
      t("home.i_know_the_nook"));
    const ownFields = (k) => {
      own = {};
      ownBox.replaceChildren(...(k.form || []).map((f) => {
        const value = saved[f.key];
        const el = f.type === "lines" ? h("textarea", { rows: 3 }, (value || []).join("\n"))
          : f.choices ? h("select", {}, ...f.choices.map(([v, label]) => h("option", { value: v, selected: v === value }, label)))
            : h("input", { value: value || "" });
        own[f.key] = el;
        return field(f.label, el, f.hint || "");
      }));
    };
    const body = () => ({ name: name.value, kind: kind.value, base_url: baseUrl.value, api_key: key.value,
      clear_key: clearKey.checked, model: model.value, effort: effort.value, price_in: priceIn.value,
      price_out: priceOut.value, price_cached: priceCached.value, currency: currency.value, command: program.value,
      limit_month: limitMonth.value, limit_day: limitDay.value, limit_calls: limitCalls.value,
      options: Object.fromEntries(Object.entries(own).map(([k, el]) => [k, el.value])), confirm_risk: risk.checked });
    // A CLI subscription runs a program here: no address, key or prices; where the program is, if not on PATH.
    const apiParts = [];
    const cliParts = [];
    const apiOnly = (el) => (apiParts.push(el), el);
    const cliOnly = (el) => (cliParts.push(el), el);
    const cliNote = h("small", { class: "muted" });
    const shape = () => {
      const k = kindOf(kind.value);
      for (const el of apiParts) el.hidden = !!k.command;
      for (const el of cliParts) el.hidden = !k.command;
      baseUrl.required = false;
      model.required = !k.command;
      model.placeholder = k.command ? (k.model_hint || "") : t("home.like_deepseek_chat");
      cliNote.textContent = !k.command ? "" : k.risky ? t("home.a_sentence", { a: k.hint })
        : t("home.a_only_for_talking", { a: k.hint });
      ownFields(k);
      riskBox.hidden = !(isNew && k.risky);
    };
    kind.addEventListener("change", shape);

    const note = justSaved ? h("span", { class: "small muted" }, t("family.saved")) : null;
    justSaved = false;
    const sheet = form(t("home.save"), async () => {
      const done = await api(isNew ? "POST" : "PUT", isNew ? "/api/connections" : `/api/connections/${c.id}`, body());
      unsaved = false;
      justSaved = true;
      await changed();
      gal.select(isNew ? done.id : c.id);
    },
    h("h4", {}, t("home.group.link")),
    isNew ? apiOnly(field(t("home.where_from"), preset, t("home.picking_one_fills_in"))) : null,
    field(t("home.name"), name),
    field(t("home.kind"), kind),
    apiOnly(field(t("home.address"), baseUrl, t("home.leave_empty_for_claude"))),
    apiOnly(field("API key", key, t("home.kept_only_in_this"))),
    !isNew && c.key_hint ? apiOnly(h("label", { class: "check" }, clearKey, t("home.clear_the_saved_key"))) : null,
    cliOnly(field(t("home.where_the_program_is"), program, t("home.its_full_path_if"))),
    cliOnly(cliNote),
    ownBox, riskBox,
    h("h4", {}, t("home.group.model")),
    h("div", { class: "with-button" }, field(t("home.model"), modelBox), listModels),
    listNote,
    field(t("home.thinking_effort"), effort, t("home.only_for_models_that")),
    apiOnly(h("h4", {}, t("home.group.price"))),
    apiOnly(h("div", { class: "prices" },
      field(t("home.input_price"), priceIn, t("home.prices_per_million_tokens")), field(t("home.output_price"), priceOut), field(t("home.cache_reads"), priceCached), field(t("home.currency"), currency))),
    h("h4", {}, t("home.group.limit")),
    apiOnly(field(t("home.limit_month"), limitMonth, t("home.limit_month_hint"))),
    apiOnly(field(t("home.limit_day"), limitDay, t("home.limit_day_hint"))),
    field(t("home.limit_calls"), limitCalls, t("home.limit_calls_hint")),
    note ? [note] : []);
    sheet.addEventListener("input", () => { unsaved = true; note?.remove(); });
    shape();
    if (isNew) setTimeout(() => name.focus());
    return h("div", { class: "fam-details" }, ...(isNew ? [h("h3", {}, t("home.add_a_connection"))] : head(c)), sheet);
  }

  return { el: gal.el, load, list: () => state.connections, kindOf, leave: leaveOk };
}
