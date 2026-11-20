// 设置 → 阅读 (fewer-words.md, 4): the feeds the family reads from, a card each. The app fetches them every hour;
// nothing here costs money.

import { gallery } from "/static/gallery.js";
import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, form, h, iconButton } from "/static/ui.js";

function ago(at) {
  if (!at) return t("reading.not_fetched_yet");
  const m = Math.round((Date.now() / 1000 - at) / 60);
  return m < 1 ? t("reading.just_fetched") : m < 60 ? t("reading.fetched_a_min_ago", { a: m }) : t("reading.fetched_a_h_ago", { a: Math.round(m / 60) });
}

export function readingPanel() {
  let latest = [];

  const gal = gallery({
    filters: false,
    card: ({ f }) => h("div", { class: "conn-card", title: f.title || f.url },
      h("div", { class: "conn-top" }, h("span", { class: "conn-sign" }, icon("book", 20)),
        h("div", { class: "conn-name" }, h("span", { class: "gal-name" }, f.title || f.url),
          h("span", { class: "small muted" }, t("reading.a_articles_b", { a: f.items, b: ago(f.fetched) })))),
      f.error ? h("span", { class: "ext-dot", title: t("reading.last_fetch_failed_a", { a: f.error }), "aria-label": t("reading.last_fetch_failed_a", { a: f.error }) }) : null),
    open: ({ f }) => details(f),
    add: { label: t("reading.add_a_feed"), icon: "＋", onclick: () => gal.openWith(adding()) },
    none: t("reading.no_feeds_yet"),
  });

  function show(r) {
    latest = r.items;
    gal.show(r.feeds.map((f) => ({ id: f.id, name: f.title || f.url, f })));
  }

  function details(f) {
    const mine = latest.filter((i) => i.feed_title === f.title);
    return h("div", { class: "fam-details" },
      h("div", { class: "fam-head" }, h("span", { class: "conn-sign big" }, icon("book", 26)),
        h("div", { class: "fam-who" }, h("h3", {}, f.title || f.url),
          h("p", { class: "small muted" }, t("reading.a_articles_b", { a: f.items, b: ago(f.fetched) }))),
        h("div", { class: "head-buttons" }, iconButton("trash", t("reading.delete"), async () => show(await api("DELETE", `/api/reading/${f.id}`)), "danger"))),
      f.error ? h("p", { class: "error small" }, t("reading.last_fetch_failed_a", { a: f.error })) : null,
      h("p", { class: "small" }, h("a", { href: f.url, target: "_blank", rel: "noopener noreferrer" }, f.url)),
      mine.length ? h("h4", {}, t("reading.latest_articles")) : null,
      mine.length ? h("ul", { class: "small" }, ...mine.map((i) => h("li", {}, h("a", { href: i.url, target: "_blank", rel: "noopener noreferrer" }, i.title)))) : null);
  }

  function adding() {
    const url = h("input", { type: "url", placeholder: "https://example.com/feed.xml", required: true });
    setTimeout(() => url.focus());
    return h("div", { class: "fam-details" }, h("h3", {}, t("reading.add_a_feed")),
      form(t("reading.add_a_feed"), async () => {
        show(await api("POST", "/api/reading", { url: url.value }));
        gal.close();
      }, h("label", { class: "field" }, h("span", {}, t("reading.feed_address")), url)));
  }

  const fetchNow = iconButton("refresh", t("reading.fetch_now"), async () => {
    fetchNow.disabled = true;
    try { show(await api("POST", "/api/reading/refresh")); } finally { fetchNow.disabled = false; }
  });

  async function refresh() {
    show(await api("GET", "/api/reading"));
  }

  return { el: gal.el, refresh, tools: [fetchNow] };
}
