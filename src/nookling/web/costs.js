// 设置 → 花费 (fewer-words.md, 4): today and the last seven days in big numbers, each connection's month as a bar,
// and every call, folded away.

import { money, tokens } from "/static/connections.js";
import { t } from "/static/i18n.js";
import { api, h, meter } from "/static/ui.js";

const PURPOSES = { test: t("home.testing_the_connection"), draft: t("home.drafting_a_role_card"), chat: t("home.chat"), life: t("home.daily_life"), reading: t("home.reading"), memory: t("home.tidying_memories"), look: t("home.looking_at_a_picture"), draw: t("home.drawing"), helper: t("home.helper") };

function when(at) {
  const d = new Date(at * 1000);
  const time = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? time : `${d.getMonth() + 1}-${d.getDate()} ${time}`;
}

// names(): the members' names by id. connections(): the connections as last loaded, with this month's use.
export function costsPart({ names, connections }) {
  const el = h("div", { class: "run-part" });
  let unfolded = false;

  function tile(label, totals) {
    return h("div", { class: "tile" }, h("span", { class: "muted small" }, label),
      ...(totals.by_currency.length ? totals.by_currency.map((r) => h("div", {},
        h("strong", { class: "big-number" }, money(r.cost, r.currency)),
        h("div", { class: "muted small" },
          t("home.a_calls_b_tokens", { a: r.calls, b: tokens(r.input_tokens + r.output_tokens) }).replace(/^ · /, "")
          + (r.background_cost ? t("home.a_of_it_in", { a: money(r.background_cost, r.currency) }) : "")
          + (r.unpriced ? t("home.a_calls_without_prices", { a: r.unpriced }) : "")))) : [h("strong", { class: "big-number" }, t("home.nothing_spent_yet"))]));
  }

  // This month, a bar for each connection that has been used: of its limit if it has one, else of the most any
  // connection in that currency has spent.
  function bars() {
    const used = connections().filter((c) => c.use?.month || c.use?.today_calls);
    const most = {};
    for (const c of used) most[c.currency] = Math.max(most[c.currency] || 0, c.use.month);
    return used.length ? h("div", { class: "cost-bars" }, ...used.map((c) => h("div", { class: "cost-bar" },
      h("span", { class: "small" }, c.name),
      meter(c.use.month, c.limit_month ?? most[c.currency]),
      h("span", { class: "small muted" }, c.use.month ? money(c.use.month, c.currency) : t("home.calls_today", { a: c.use.today_calls }))))) : null;
  }

  function calls(s) {
    const members = names();
    const rows = s.recent.map((r) => h("tr", { class: r.ok ? "" : "failed", title: r.error || "" },
      h("td", {}, when(r.at)),
      h("td", {}, r.connection, h("span", { class: "muted" }, ` · ${r.model}`)),
      h("td", {}, PURPOSES[r.purpose] || r.purpose, r.member ? ` · ${members[r.member] || t("home.someone_gone")}` : "",
        r.by_owner ? "" : h("span", { class: "muted" }, t("home.background"))),
      h("td", { class: "num" }, `${tokens(r.input_tokens + r.cache_read_tokens + r.cache_write_tokens)} / ${tokens(r.output_tokens)}`),
      h("td", { class: "num" }, money(r.cost, r.currency)),
      h("td", {}, r.ok ? "✓" : h("span", { class: "bad" }, `✗ ${r.error}`))));
    if (!rows.length) return h("p", { class: "muted" }, t("home.no_model_calls_yet"));
    return h("details", { class: "shelf", open: unfolded, ontoggle: (e) => { unfolded = e.target.open; } },
      h("summary", {}, t("home.every_call")),
      h("div", { class: "table-wrap" }, h("table", {},
        h("thead", {}, h("tr", {}, ...[t("home.time"), t("home.connection_model"), t("home.what_who"), t("home.tokens_in_out"), t("home.cost"), ""].map((w) => h("th", {}, w)))),
        h("tbody", {}, ...rows))));
  }

  async function refresh() {
    const s = await api("GET", "/api/ledger");
    el.replaceChildren(...[h("div", { class: "tiles" }, tile(t("home.today"), s.today), tile(t("home.last_7_days"), s.week)),
      bars(), calls(s)].filter(Boolean));
  }

  return { el, refresh };
}
