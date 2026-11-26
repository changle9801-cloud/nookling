// 设置 → 运行 (fewer-words.md, 4): how much the home may do on its own: three cards, taking effect when picked. How
// much of today is gone, in big numbers. The numbers it is measured against are folded away under 「改预算」.

import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, field, form, h, hint, meter } from "/static/ui.js";

const MODES = [
  ["offline", "moon", t("budget.offline"), t("budget.while_you_re_away")],
  ["semi", "sunset", t("budget.semi_offline"), t("budget.while_you_re_away_2")],
  ["always", "sun", t("budget.always_on"), t("budget.always_as_the_budget")],
];
const SIGN = { USD: "$", CNY: "¥" };

function money(v, cur) {
  return `${SIGN[cur] || ""}${(v || 0).toFixed(v > 0 && v < 0.1 ? 3 : 2)}`;
}

// family(): the members, for their shares. changed(status): told after a save.
export function budgetPanel({ family, changed = () => {} }) {
  const el = h("div", { class: "run-part" });
  let unfolded = false;

  function tile(label, big, of, used, total) {
    return h("div", { class: "tile" }, h("span", { class: "muted small" }, label),
      h("div", {}, h("strong", { class: "big-number" }, big), of ? h("span", { class: "muted small" }, ` ${of}`) : null),
      total != null ? meter(used, total) : null);
  }

  function show(s) {
    const cur = s.currency;
    const used = s.background;
    const said = h("p", { class: "error small", role: "alert" });
    const pick = async (value) => {
      try {
        const saved = await api("PUT", "/api/budget", { mode: value });
        show(saved);
        changed(saved);
      } catch (err) {
        show(s); // the card goes back
        el.querySelector(".error").textContent = err.message;
      }
    };
    const modes = h("div", { class: "mode-cards", role: "radiogroup", "aria-label": t("budget.run_mode") }, ...MODES.map(([value, sign, label, about]) =>
      h("label", { class: `mode-card${s.mode === value ? " on" : ""}` },
        h("input", { type: "radio", name: "mode", value, checked: s.mode === value, onchange: () => pick(value) }),
        icon(sign, 26), h("span", {}, label, hint(about)))));
    const today = h("div", { class: "tiles three" },
      tile(t("budget.today_background"), money(used.cost, cur), `/ ${s.daily == null ? t("budget.no_limit") : money(s.daily, cur)}`, used.cost, s.daily),
      tile(t("budget.today_calls"), String(used.calls), `/ ${s.calls ?? t("budget.no_limit")}`, used.calls, s.calls),
      tile(t("budget.today_chat"), money(s.owner.cost, cur), s.chat != null ? `/ ${money(s.chat, cur)}` : `· ${t("budget.a_calls", { a: s.owner.calls })}`, s.owner.cost, s.chat));

    const daily = h("input", { type: "number", min: 0, step: "0.01", value: s.daily, placeholder: t("budget.no_limit") });
    const currency = h("select", {}, ...Object.keys(SIGN).map((c) => h("option", { value: c, selected: c === cur }, c === "USD" ? t("budget.us_dollars") : t("budget.yuan"))));
    const rate = h("input", { type: "number", min: 0.01, step: "0.01", value: s.rate });
    const calls = h("input", { type: "number", min: 0, step: 1, value: s.calls, placeholder: t("budget.no_limit") });
    const chat = h("input", { type: "number", min: 0, step: "0.01", value: s.chat ?? "", placeholder: t("budget.no_limit") });
    const energy = h("input", { type: "number", min: 0, step: 10, value: s.energy ?? "", placeholder: t("budget.no_limit") }); // (lively.md, 93)
    // Each one's own energy, beside what she has used of it today and, where she costs money, about what a day of it
    // costs at what her calls have cost lately (lively.md, 125). Empty: the family's number above.
    const each = s.each || {};
    const energies = family().filter((m) => each[m.id]).map((m) => {
      const e = each[m.id];
      const input = h("input", { type: "number", min: 0, step: 10, value: e.own ? e.of : "",
        placeholder: t("budget.energy_same", { a: energy.value || t("budget.no_limit") }) });
      const cost = h("span", { class: "muted small" });
      const today = h("span", { class: "muted small" });
      const redo = () => {
        const n = input.value !== "" ? Number(input.value) : energy.value !== "" ? Number(energy.value) : null;
        input.placeholder = t("budget.energy_same", { a: energy.value || t("budget.no_limit") });
        today.textContent = t("budget.energy_today", { a: n == null ? e.used : `${e.used} / ${n}` });
        cost.textContent = !e.priced ? t("budget.energy_free")
          : e.per_call == null ? t("budget.energy_no_price")
          : n == null ? t("budget.energy_per_call", { a: money(e.per_call, e.currency) })
          : t("budget.energy_money", { a: money(e.per_call * n, e.currency) });
      };
      input.addEventListener("input", redo);
      energy.addEventListener("input", redo);
      redo();
      return [m, input, h("div", { class: "energy-row" }, h("span", {}, m.name), input, h("div", { class: "energy-says" }, today, cost))];
    });
    const shares = family().map((m) => [m, h("input", {
      type: "number", min: 0, max: 100, step: 5, value: s.shares[m.id] != null ? Math.round(s.shares[m.id] * 100) : "",
      placeholder: t("budget.shared"),
    })]);
    const change = h("details", { class: "shelf", open: unfolded, ontoggle: (e) => { unfolded = e.target.open; } },
      h("summary", {}, t("budget.change_budget")),
      form(t("budget.save"), async () => {
        const saved = await api("PUT", "/api/budget", {
          daily: daily.value, currency: currency.value, rate: rate.value, calls: calls.value, chat: chat.value, energy: energy.value,
          energy_of: Object.fromEntries(energies.filter(([, input]) => input.value !== "").map(([m, input]) => [m.id, Number(input.value)])),
          shares: Object.fromEntries(shares.filter(([, input]) => input.value !== "").map(([m, input]) => [m.id, Number(input.value) / 100])),
        });
        show(saved);
        changed(saved);
      },
      h("div", { class: "two" }, field(t("budget.background_budget_per_day"), daily, t("budget.daily_hint")), field(t("budget.currency"), currency, t("budget.prices_in_the_other"))),
      h("div", { class: "two" }, field(t("budget.rate_yuan_per_us"), rate), field(t("budget.background_calls_per_day"), calls, t("budget.local_models_cost_nothing"))),
      h("div", { class: "two" }, field(t("budget.chat_budget_per_day"), chat, t("budget.for_chats_you_start")), field(t("budget.energy_per_day"), energy, t("budget.energy_hint"))),
      energies.length ? h("div", { class: "field" }, h("span", {}, t("budget.energy_each"), hint(t("budget.energy_each_hint"))),
        h("div", { class: "energy-rows" }, ...energies.map(([, , row]) => row))) : null,
      shares.length ? h("div", { class: "field" }, h("span", {}, t("budget.share_per_member"), hint(t("budget.empty_means_everyone_shares"))),
        h("div", { class: "shares" }, ...shares.map(([m, input]) => h("label", {}, h("span", { class: "small" }, m.name), input)))) : null));
    el.replaceChildren(...[modes, said, today,
      s.stopped ? h("p", { class: "error small" }, t("budget.background_paused_a", { a: s.stopped })) : null,
      s.chat_stopped ? h("p", { class: "error small" }, t("budget.chat_paused_a", { a: s.chat_stopped })) : null,
      change].filter(Boolean));
  }

  async function refresh() {
    show(await api("GET", "/api/budget"));
  }

  return { el, refresh };
}
