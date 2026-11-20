// 帮手's own page (plug-points.md, 4): who may ask the helper, which connection it thinks with, how long and how
// many steps it gets, whether it may read web pages, how many a day; and asking it now for someone.

import { t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";

export function helpersSettings() {
  const box = h("div", { class: "helpers" });

  async function refresh() {
    const [s, fam] = await Promise.all([api("GET", "/api/plugins/helpers/settings"), api("GET", "/api/members")]);
    const said = h("p", { class: "small muted" });
    const who = fam.members.map((m) => h("label", { class: "check small" },
      h("input", { type: "checkbox", value: m.id, checked: s.members.includes(m.id) }), ` ${m.name}`,
      s.members.includes(m.id) ? h("span", { class: "muted" }, t("helpers.asked_a_times_today", { a: s.today[m.id] ?? 0 })) : null));
    const brain = h("select", {}, ...s.brains.map((c) => h("option", { value: c.id, selected: c.id === s.brain }, `${c.name}（${c.model}）`)));
    const num = (v, max) => h("input", { type: "number", min: 1, max, value: v, style: "width: 6em" });
    const minutes = num(s.minutes, 30), steps = num(s.steps, 40), perDay = num(s.per_day, 10);
    const web = h("input", { type: "checkbox", checked: s.web });
    const save = h("button", { type: "button", class: "primary", onclick: async () => {
      try {
        await api("PUT", "/api/plugins/helpers/settings", {
          members: who.map((l) => l.querySelector("input")).filter((i) => i.checked).map((i) => i.value),
          brain: brain.value ? Number(brain.value) : null, minutes: minutes.value, steps: steps.value,
          per_day: perDay.value, web: web.checked,
        });
        said.textContent = t("helpers.saved");
        await refresh();
      } catch (err) { said.textContent = err.message; }
    } }, t("helpers.save"));

    const able = fam.members.filter((m) => s.members.includes(m.id));
    const pick = h("select", {}, ...able.map((m) => h("option", { value: m.id }, m.name)));
    const topic = h("input", { placeholder: t("helpers.what_the_helper_should") });
    const now = able.length && s.brains.length
      ? h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("helpers.now_let")), pick, topic,
        h("button", { type: "button", onclick: async (e) => {
          try {
            await api("POST", "/api/helpers/start", { member: pick.value, topic: topic.value });
            e.target.textContent = t("helpers.asked_it_ll_be");
          } catch (err) { alert(err.message); }
        } }, t("helpers.ask_the_helper")))
      : h("p", { class: "muted small" }, t("helpers.pick_who_may_ask"));

    box.replaceChildren(...[
      h("p", { class: "muted small" }, t("helpers.the_helper_can_only")),
      h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("helpers.who_may_ask")), ...who),
      s.brains.length
        ? field(t("helpers.the_helper_s_connection"), brain, t("helpers.an_api_connection_openai"))
        : h("p", { class: "bad small" }, t("helpers.no_api_connection_yet")),
      h("div", { class: "row-buttons" }, field(t("helpers.longest_run_minutes"), minutes), field(t("helpers.steps_at_most"), steps), field(t("helpers.times_per_member_per"), perDay)),
      h("label", { class: "check small" }, web, t("helpers.the_helper_may_read")),
      h("div", { class: "row-buttons" }, save), said,
      h("h4", {}, t("helpers.now")), now,
    ].filter(Boolean));
  }

  return { box, refresh };
}
