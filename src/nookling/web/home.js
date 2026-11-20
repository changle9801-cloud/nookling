// Home: the house fills the page (stage.js); beside it the family chat, the family, and the settings (settings.js):
// how much the home may do, the model connections they think with, and what it has cost.

import { budgetPanel } from "/static/budget.js";
import { letterBox } from "/static/letter.js";
import { envPanel } from "/static/envcheck.js";
import { petPanel } from "/static/petswitch.js";
import { clockPanel } from "/static/clock-settings.js";
import { chat } from "/static/chat.js";
import { connectionsPart } from "/static/connections.js";
import { costsPart } from "/static/costs.js";
import { family } from "/static/family.js";
import { activityLog } from "/static/feed.js";
import { readingPanel } from "/static/reading.js";
import { stage } from "/static/stage.js";
import { stickersSettings } from "/static/stickers.js";
import { telegramSettings } from "/static/telegram.js";
import { spireSettings } from "/static/spire.js";
import { drawingSettings } from "/static/drawing.js";
import { vectorsSettings } from "/static/vectors.js";
import { hindsightSettings } from "/static/hindsight.js";
import { helpersSettings } from "/static/helpers.js";
import { LANGUAGES, language, setLanguage, t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";

export async function home(app, signedOut) {
  const [about, health] = await Promise.all([api("GET", "/api/home"), api("GET", "/api/health")]);
  const conns = connectionsPart({ changed: () => refresh(), spent: () => showSpending() });
  const showSpending = async () => {
    await conns.load();
    await costs.refresh();
  };
  const fam = family({ owner: about.owner, connections: conns.list,
    isProgram: (c) => Boolean(conns.kindOf(c.kind).command), spent: showSpending,
    changed: () => talk.refreshChips() });
  const costs = costsPart({ names: () => fam.names(), connections: conns.list });
  const hooks = {}; // the house shows who said what, and who is thinking
  const time = clockPanel({ changed: value => hooks.clock?.(value) });
  hooks.clockShown = value => time.sync(value);
  hooks.clockTick = () => time.tick();
  const talk = chat({ family: fam.list, heard: (m) => hooks.heard?.(m), thinks: (list) => hooks.thinks?.(list) });
  const budgetBox = budgetPanel({ family: fam.list, changed: (s) => hooks.budget?.(s) });
  const reads = readingPanel();
  const log = activityLog();

  async function refresh() {
    await conns.load();
    await fam.refresh(); // a renamed or deleted connection shows on her card
    await costs.refresh();
    await budgetBox.refresh();
  }

  // 插件 (n4-takeover.md, 1) are turned on in 扩展 (pages.md, 5); each one's own settings are made here: its own
  // page, or one made from what it says it has.
  const pages = { telegram: telegramSettings, stickers: stickersSettings, spire: spireSettings, drawing: drawingSettings, vectors: vectorsSettings, hindsight: hindsightSettings, helpers: helpersSettings };
  const plugins = {
    settingsPage: (p) => (pages[p.name] ? pages[p.name]() : pluginSettings(p.name)),
    pluginsChanged: () => refresh(), // the connection kinds it brings come and go
  };

  // The settings of a plugin with no page of its own: one field for each thing it says it has.
  function pluginSettings(name) {
    const box = h("div", { class: "plugin-settings" });
    async function refresh() {
      const v = await api("GET", `/api/plugins/${name}/settings`);
      const fields = Object.entries(v).filter(([k]) => k !== "status");
      const inputs = fields.map(([k, value]) => {
        const el = typeof value === "boolean" ? h("input", { type: "checkbox", checked: value })
          : typeof value === "number" ? h("input", { type: "number", step: "any", value })
          : typeof value === "string" ? h("input", { value })
          : h("textarea", { rows: 3, value: JSON.stringify(value, null, 1) });
        return [k, value, el];
      });
      const said = h("p", { class: "small muted" });
      box.replaceChildren(...inputs.map(([k, , el]) => field(k, el)), h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: async () => {
          const body = {};
          try {
            for (const [k, value, el] of inputs) {
              body[k] = typeof value === "boolean" ? el.checked : typeof value === "number" ? Number(el.value)
                : typeof value === "string" ? el.value : JSON.parse(el.value);
            }
            await api("PUT", `/api/plugins/${name}/settings`, body);
            said.textContent = t("home.saved");
          } catch (err) { said.textContent = err.message; }
        } }, t("home.save"))), said);
    }
    return { box, refresh };
  }

  const letter = letterBox();
  const env = envPanel();
  const pet = petPanel();

  // The kinds of settings (fewer-words.md, 4). signOut: leaving the home, which stage.js knows how to do.
  const settings = (signOut) => [
    { key: "letter", icon: "edit", label: t("letter.title"), el: letter.el, shown: () => letter.refresh() },
    { key: "run", icon: "feed", label: t("settings.run"), about: t("budget.what_the_family_does"), el: budgetBox.el, shown: () => budgetBox.refresh() },
    { key: "clock", icon: "clock", label: t("clock.title"), el: time.el, shown: () => time.refresh() },
    { key: "connections", icon: "plug", label: t("settings.connections"), about: t("home.the_family_talks_and"), el: conns.el, fills: true, shown: () => conns.load(), leave: conns.leave },
    { key: "costs", icon: "coin", label: t("settings.costs"), about: t("home.every_model_call_is"), el: costs.el, shown: () => showSpending() },
    { key: "reading", icon: "book", label: t("settings.reading"), about: t("reading.the_family_finds_things") + t("reading.each_picks_what_she"), el: reads.el, fills: true, tools: reads.tools, shown: () => reads.refresh() },
    { key: "log", icon: "list", label: t("settings.log"), about: t("feed.everything_the_family_did"), el: log.el, shown: () => log.refresh() },
    { key: "pet", icon: "desktop", label: t("pet.title"), about: t("pet.about"), el: pet.el, shown: () => pet.refresh() },
    { key: "environment", icon: "terminal", label: t("env.title"), about: t("env.about"), el: env.el, shown: () => env.refresh() },
    { key: "language", icon: "language", label: t("language.title"), about: t("language.hint"), el: h("div", { class: "run-part" },
      h("select", { "aria-label": t("language.title"), onchange: (e) => setLanguage(e.target.value) },
        ...Object.entries(LANGUAGES).map(([key, name]) => h("option", { value: key, selected: key === language() }, name))),
      h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: signOut }, t("stage.sign_out"))),
      h("p", { class: "muted small" }, t("home.a_s_home_version", { a: about.owner, b: health.version, c: health.schema }))) },
  ];
  await refresh();
  talk.refreshChips();
  await stage({ app, about, talk, fam, settings, plugins, hooks, signedOut });
}
