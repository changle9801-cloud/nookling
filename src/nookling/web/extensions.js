// 扩展 (extensions.md, pages.md 5): a page of its own over the house, like 模型管理. 插件 and 工具来源 are
// galleries: a card each with its picture, its name, one line and a switch that slides; what is picked opened
// on the right (all it says, what it brings, its own settings). 总览: what is wrong anywhere first, then what each of
// the family can reach. The engines (plug-points.md, 5: which way each swappable step is done) have no tab of their own
// since 2026-11-10: each is chosen where it belongs, 想起来 in the 记忆 folder, 画笔 on 画画, 看图 on the Telegram
// bridge, 读网页 on the reading list.

import { artButtons, cover } from "/static/cards.js";
import { gallery, smallCard, toggle } from "/static/gallery.js";
import { language, t } from "/static/i18n.js";
import { sendArt, sourcesGallery } from "/static/tools.js";
import { api, h, hint } from "/static/ui.js";

// Plugins kept together in a folder (2026-11-10): the ways of remembering, which the 想起来 engine picks between.
const FOLDERS = { memory: { plugins: ["vectors", "hindsight"], art: "/static/art/memory.svg", engine: "recall" } };
// Where each other engine is chosen: the plugin it goes with (the reading list's is on 对外).
const ENGINE_AT = { brush: "drawing", look: "telegram" };

// What a plugin brings, each as a sign (pages.md, 5); the words are in the hover and the filters.
const BRINGS = { connection: "🔌", bridge: "🌉", chat: "💬", activity: "🎲", thing: "🌱", engine: "⚙️" };

// A plugin's words in the owner's language, when it brings them; its own (Chinese) otherwise.
function said(p, key) {
  return p.i18n?.[language()]?.[key] || p[key];
}

// settingsPage(plugin): {box, refresh} for its own settings; pluginsChanged(): a plugin went on or off (the
// connection kinds it brings come and go).
export function extensionsPage({ settingsPage, pluginsChanged = async () => {} }) {
  let plugins = [];

  const pluginGal = gallery({
    filters: false, // only the cards (2026-11-09)
    card: (it) => (it.folder ? folderCard(it) : it.home ? homeCard(it) : pluginCard(it)),
    open: (it) => (it.folder ? folderDetails(it) : it.home ? homeDetails(it) : pluginDetails(it.p)),
  });

  // ---- the engines, each where it belongs ----

  let engineKinds = []; // /api/engines: each kind, its options, which is chosen
  const kindOf = (kind) => engineKinds.find((k) => k.kind === kind);
  async function loadEngines(given = null) {
    engineKinds = (given || await api("GET", "/api/engines").catch(() => ({ kinds: engineKinds }))).kinds;
  }
  // The option a plugin brings for that kind, if it brings one.
  const optionOf = (k, p) => k?.options.find((o) => o.plugin && o.plugin === p.title);
  async function choose(kind, engine) {
    try {
      await loadEngines(await api("PUT", "/api/engines", { kind, engine }));
      await refreshPlugins();
      loadReach().catch(() => {});
      peekAgain();
    } catch (err) {
      alert(err.message);
    }
  }
  // Use this plugin's way: switched on first when it is off (its option only exists while it is on).
  async function useIt(kind, p) {
    if (!p.on && !(await switchPlugin(p, true))) return;
    await loadEngines();
    const o = optionOf(kindOf(kind), p);
    if (o) await choose(kind, o.id);
  }
  // Which way a step is done, where its plugin or place is: one line when only the home's own way exists.
  function engineBox(kind) {
    const k = kindOf(kind);
    if (!k) return null;
    const box = h("div", { class: "engine-box" }, h("h4", {}, t("ext.engine_title", { label: k.label }), hint(k.about)));
    if (k.options.length === 1) {
      const o = k.options[0];
      box.append(h("p", { class: "small muted" }, t("ext.engine_only", { label: o.label, about: o.about, where: o.where })));
    } else {
      box.append(...k.options.map((o) => h("label", { class: "check engine-option" },
        h("input", { type: "radio", name: `engine-${k.kind}`, checked: o.id === k.chosen, onchange: () => choose(k.kind, o.id) }),
        h("span", {}, h("strong", {}, ` ${o.label}`),
          h("span", { class: `tag ${o.local ? "ok" : "warn"}`, title: t("ext.engine_where") }, o.where),
          h("span", { class: "muted small engine-about" }, o.about)))));
    }
    if (k.picked_gone) box.append(h("p", { class: "small bad" }, t("ext.engine_gone")));
    if (k.trouble) box.append(h("p", { class: "small muted" }, troubleLine(k)));
    return box;
  }
  const troubleLine = (k) => t("ext.engine_trouble", { when: new Date(k.trouble.at * 1000).toLocaleString(),
    name: k.options.find((o) => o.id === k.trouble.engine)?.label || k.trouble.engine, why: k.trouble.error });
  const peekAgain = () => document.dispatchEvent(new Event("peek-changed")); // the side panel shows the change
  // 对外 (reach.py, 2026-11-10): what she can reach out there, each a card before the tool sources: 断网, the reading
  // list (a folder, a card a feed), the sayings.
  let reach = null;
  const reachIntro = h("p", { class: "muted small reach-intro" });
  async function loadReach(view = null) {
    reach = view || (await api("GET", "/api/reach"));
    if (!engineKinds.length) await loadEngines();
    reachIntro.textContent = `${t("reach.intro")} ${reach.offline ? t("reach.tools_offline") : t("reach.tools_about", { n: reach.tools_on })}`;
    sources.redraw();
  }
  async function putReach(body) {
    try {
      await loadReach(await api("PUT", "/api/reach", body));
      peekAgain();
    } catch (err) {
      alert(err.message);
      return false;
    }
  }
  const reachSwitch = (key, title) => toggle({ on: reach[key], label: t("ext.switch", { name: title }), onchange: (on) => putReach({ [key]: on }) });
  const outOff = (key) => key !== "offline" && reach.offline;
  function reachCard(it) {
    const off = !reach[it.key] || outOff(it.key);
    return h("div", { class: `ext-card${it.key === "offline" ? (reach.offline ? " alarm" : " off") : off ? " off" : ""}` },
      cover(`/static/art/${it.art}.svg`, it.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, it.name), reachSwitch(it.key, it.name)),
      h("span", { class: "small muted ext-tagline" }, it.line()),
      it.children ? h("span", { class: "ext-count", title: t("reach.feeds_on", { on: it.children.filter((c) => c.feed.on).length, n: it.children.length }) },
        `📁 ${it.children.filter((c) => c.feed.on).length}/${it.children.length}`) : null);
  }
  function reachDetails(it) {
    return h("div", { class: "ext-details" },
      cover(`/static/art/${it.art}.svg`, it.name),
      h("div", { class: "ext-card-head" }, h("h3", {}, it.name), reachSwitch(it.key, it.name)),
      h("p", {}, it.about()),
      outOff(it.key) ? h("p", { class: "small warn" }, t("reach.offline_wins")) : null,
      ...(it.more ? it.more() : []));
  }
  function feedCard(it) {
    const f = it.feed;
    return h("div", { class: `ext-card ext-part${f.on && reach.reading && !reach.offline ? "" : " off"}` },
      cover(null, it.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, it.name),
        toggle({ on: f.on, label: t("ext.switch", { name: it.name }), onchange: (on) => putReach({ feed: { id: f.id, on } }) })),
      h("span", { class: "small muted ext-tagline" }, f.error ? `⚠️ ${f.error}` : t("reach.feed_items", { n: f.items })),
      f.error ? h("span", { class: "ext-dot", title: f.error }) : null);
  }
  function feedDetails(it) {
    const f = it.feed;
    return h("div", { class: "ext-details" },
      cover(null, it.name),
      h("div", { class: "ext-card-head" }, h("h3", {}, it.name),
        toggle({ on: f.on, label: t("ext.switch", { name: it.name }), onchange: (on) => putReach({ feed: { id: f.id, on } }) })),
      h("p", { class: "small muted mono" }, f.url),
      h("p", { class: "small" }, t("reach.feed_items", { n: f.items }),
        f.fetched ? ` · ${t("reach.feed_fetched", { when: new Date(f.fetched * 1000).toLocaleString() })}` : ""),
      f.error ? h("p", { class: "small bad" }, f.error) : null,
      h("p", { class: "small muted" }, t("reach.feed_about")),
      !reach.reading || reach.offline ? h("p", { class: "small warn" }, t("reach.feed_list_off")) : null,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "quiet-danger", onclick: async () => {
          if (!confirm(t("reach.feed_remove_ask", { name: it.name }))) return;
          try { await api("DELETE", `/api/reading/${f.id}`); await loadReach(); sources.gallery.select("reach/reading"); }
          catch (err) { alert(err.message); }
        } }, t("reach.feed_remove"))));
  }
  function addFeedBox() {
    const url = h("input", { type: "url", placeholder: "https://…/feed" });
    const said = h("p", { class: "small muted", role: "status" });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      go.disabled = true;
      said.textContent = t("reach.feed_adding");
      try {
        await api("POST", "/api/reading", { url: url.value.trim() });
        await loadReach();
        said.textContent = t("reach.feed_added");
        url.value = "";
      } catch (err) { said.textContent = err.message; }
      go.disabled = false;
    } }, t("reach.feed_add"));
    return h("div", { class: "ext-details" }, h("h3", {}, t("reach.feed_add")),
      h("p", { class: "small muted" }, t("reach.feed_add_hint")), url, h("div", { class: "row-buttons" }, go), said);
  }
  function reachItems() {
    if (!reach) return [];
    const common = { face: reachCard, details: reachDetails };
    const feeds = (reach.feed_list || []).map((f) => ({ id: `reach/feed/${f.id}`, name: f.title || f.url, feed: f, face: feedCard, details: feedDetails }));
    return [
      { ...common, id: "reach/offline", key: "offline", art: "offline", name: t("reach.offline"),
        line: () => t(reach.offline ? "reach.offline_on" : "reach.offline_about"), about: () => t("reach.offline_long") },
      { ...common, id: "reach/reading", key: "reading", art: "reading", name: t("reach.reading"), children: feeds,
        inside: { label: t("reach.feed_add"), icon: "＋", onclick: () => sources.gallery.openWith(addFeedBox()) },
        empty: t("reach.feeds_none"),
        line: () => t("reach.reading_line", { on: feeds.filter((x) => x.feed.on).length, n: feeds.length }),
        about: () => t("reach.reading_long"), more: () => [engineBox("read")].filter(Boolean) },
      { ...common, id: "reach/sayings", key: "sayings", art: "sayings", name: t("reach.sayings"),
        line: () => t("reach.sayings_line", { n: reach.sayings_kept ?? 0 }), about: () => t("reach.sayings_about"),
        more: () => [h("h4", {}, t("reach.sayings_latest", { n: reach.sayings_kept ?? 0 })),
          reach.sayings_latest?.length ? h("ul", { class: "small" }, ...reach.sayings_latest.map((x) => h("li", {}, x.text, x.why ? h("span", { class: "muted" }, `（${x.why}）`) : null)))
            : h("p", { class: "small muted" }, t("reach.sayings_none"))] },
    ];
  }
  const sources = sourcesGallery({ changed: () => { refreshOverview(); peekAgain(); loadReach().catch(() => {}); },
    top: reachIntro, lead: reachItems, offline: () => Boolean(reach?.offline) });
  const overview = h("div", { class: "ext-overview ext-scroll" });
  const parts = { plugins: pluginGal.el, sources: sources.el, overview };
  const tabs = Object.fromEntries(Object.keys(parts).map((key) =>
    [key, h("button", { type: "button", onclick: () => show(key) }, t(`ext.tab.${key}`))]));
  const body = h("div", { class: "mp-gallery" });
  const layer = h("div", { class: "model-page ext-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("ext.title")),
      h("div", { class: "mp-tabs" }, ...Object.values(tabs)),
      h("button", { type: "button", class: "mp-close", onclick: () => close() }, t("gallery.close"))),
    body);
  document.body.append(layer);
  let open = "plugins";

  // ---- plugins ----

  async function refreshPlugins(list) {
    plugins = list ?? (await api("GET", "/api/plugins")).plugins;
    await loadEngines();
    pluginGal.show(pluginItems());
    if (pluginGal.picked) pluginGal.select(pluginGal.picked);
  }

  function pluginItems() {
    const item = (p) => ({ id: p.name, name: said(p, "title"), groups: [...new Set(p.brings.map((b) => b.what))], p });
    const foldered = new Set(Object.values(FOLDERS).flatMap((f) => f.plugins));
    const folders = Object.entries(FOLDERS).map(([key, f]) => {
      const kids = plugins.filter((p) => f.plugins.includes(p.name)).map(item);
      if (!kids.length) return null;
      // The home's own way is one of them, first: the one that is always there.
      const own = f.engine && kindOf(f.engine) ? [{ id: `${key}/home`, name: kindOf(f.engine).options[0].label, home: true, kind: f.engine }] : [];
      return { id: `folder/${key}`, name: t(`ext.folder.${key}`), folder: key, art: f.art, kind: f.engine, children: [...own, ...kids] };
    }).filter(Boolean);
    return [...plugins.filter((p) => !foldered.has(p.name)).map(item), ...folders];
  }

  // Which of a folder's ways is in use, by name.
  function inUse(kind) {
    const k = kindOf(kind);
    return k ? k.options.find((o) => o.id === k.chosen)?.label || k.chosen : "";
  }
  // Is this card's way the one in use: the home's own, or a plugin's.
  function chosenHere(it, kind) {
    const k = kindOf(kind);
    if (!k) return false;
    return it.home ? k.chosen === "home" : optionOf(k, it.p)?.id === k.chosen;
  }
  const inUseMark = () => h("span", { class: "tag ok engine-chosen" }, t("ext.folder.in_use"));
  const kindFor = (p) => Object.values(FOLDERS).find((f) => f.plugins.includes(p.name))?.engine;
  // 用这个 / 在用, for a way in a folder.
  function useButton(it, kind) {
    if (chosenHere(it, kind)) return inUseMark();
    return h("button", { type: "button", class: "primary", onclick: () => (it.home ? choose(kind, "home") : useIt(kind, it.p)) },
      it.home || it.p.on ? t("ext.folder.use") : t("ext.folder.use_and_on"));
  }

  function homeCard(it) {
    const o = kindOf(it.kind)?.options[0];
    return h("div", { class: "ext-card" },
      cover("/static/art/memory.svg", it.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, it.name), chosenHere(it, it.kind) ? inUseMark() : null),
      h("span", { class: "small muted ext-tagline" }, o?.about || ""));
  }

  function homeDetails(it) {
    const o = kindOf(it.kind)?.options[0] || {};
    return h("div", { class: "ext-details" },
      cover("/static/art/memory.svg", it.name),
      h("div", { class: "ext-card-head" }, h("h3", {}, it.name), useButton(it, it.kind)),
      h("p", {}, o.about || ""),
      h("p", { class: "small muted" }, t("ext.folder.home_about", { where: o.where || "" })));
  }

  function folderCard(it) {
    const on = it.children.filter((c) => c.home || c.p.on).length;
    return h("div", { class: "ext-card" },
      cover(it.art, it.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, it.name),
        h("span", { class: "ext-count", title: t("ext.folder.on", { on, n: it.children.length }) }, `📁 ${on}/${it.children.length}`)),
      h("span", { class: "small muted ext-tagline" }, it.children.map((c) => c.name).join(" · ")),
      it.kind ? h("span", { class: "small" }, t("ext.folder.recall_now", { name: inUse(it.kind) })) : null);
  }

  function folderDetails(it) {
    const k = it.kind ? kindOf(it.kind) : null;
    return h("div", { class: "ext-details" },
      cover(it.art, it.name),
      h("h3", {}, it.name),
      h("p", {}, t(`ext.folder.${it.folder}_about`)),
      ...it.children.map((c) => h("div", { class: `ext-row${k && chosenHere(c, it.kind) ? " chosen" : ""}` },
        h("div", { class: "ext-row-head" }, h("strong", {}, c.name),
          c.home ? null : toggle({ on: c.p.on, label: t("ext.switch", { name: c.name }), onchange: (on) => switchPlugin(c.p, on) })),
        h("span", { class: "muted small" }, c.home ? kindOf(it.kind)?.options[0].about : said(c.p, "tagline")),
        h("div", { class: "row-buttons" }, k ? useButton(c, it.kind) : null,
          h("button", { type: "button", onclick: () => pluginGal.select(c.id) }, t("ext.folder.open_one"))))),
      k?.picked_gone ? h("p", { class: "small bad" }, t("ext.engine_gone")) : null,
      k?.trouble ? h("p", { class: "small muted" }, troubleLine(k)) : null,
      k && k.kind === "recall" && k.options.length > 1 ? replayBox(k) : null,
      k && k.options.length < 2 ? h("p", { class: "small muted" }, t("ext.folder.turn_on_to_pick")) : null);
  }

  // On or off. Someone else's plugin runs inside the home: said plainly, and asked twice (extensions.md, 3).
  async function switchPlugin(p, on) {
    const trusted = on && p.outside;
    if (trusted && !(confirm(t("ext.outside_ask", { name: said(p, "title"), source: p.source }))
      && confirm(t("ext.outside_again", { name: said(p, "title") })))) return false;
    try {
      await refreshPlugins((await api("PUT", `/api/plugins/${p.name}`, { on, trusted })).plugins);
      await pluginsChanged();
      peekAgain();
    } catch (err) {
      alert(err.message);
      return false;
    }
    return true;
  }

  function pluginCard(it) {
    const p = it.p;
    const kind = kindFor(p);
    return h("div", { class: `ext-card${p.on ? "" : " off"}` },
      cover(p.art, said(p, "title")),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, said(p, "title")),
        toggle({ on: p.on, label: t("ext.switch", { name: said(p, "title") }), onchange: (on) => switchPlugin(p, on) })),
      h("span", { class: "small muted ext-tagline" }, said(p, "tagline")),
      kind && chosenHere(it, kind) ? h("span", { class: "ext-count ok" }, t("ext.folder.in_use")) : null,
      p.trouble ? h("span", { class: "ext-dot", title: p.trouble, "aria-label": p.trouble }) : null,
      p.outside ? h("span", { class: "ext-mark", title: t("ext.outside_from", { source: p.source }) }, "🧩") : null);
  }

  function pluginDetails(p) {
    const kind = kindFor(p);
    const engineHere = Object.entries(ENGINE_AT).filter(([, name]) => name === p.name).map(([k]) => engineBox(k));
    const box = h("div", { class: "ext-details" },
      cover(p.art, said(p, "title")),
      h("div", { class: "ext-card-head" }, h("h3", {}, said(p, "title")),
        toggle({ on: p.on, label: t("ext.switch", { name: said(p, "title") }), onchange: (on) => switchPlugin(p, on) })),
      kind ? h("div", { class: "row-buttons" }, useButton({ p }, kind),
        h("span", { class: "small muted" }, t("ext.folder.recall_now", { name: inUse(kind) }))) : null,
      h("p", {}, said(p, "about")),
      ...engineHere,
      p.outside ? h("p", { class: "small warn" }, `🧩 ${t("ext.outside_from", { source: p.source })}${p.on ? "" : t("ext.outside_not_run")}`) : null,
      p.trouble ? h("p", { class: "small bad" }, t("ext.trouble", { why: p.trouble })) : null,
      p.brings.length ? h("div", { class: "ext-brings" }, ...p.brings.map((b) =>
        h("span", { class: "tag", title: t(`ext.brings.${b.what}`) }, `${BRINGS[b.what] || "•"} ${b.label}`))) : null,
      artButtons({ art: p.art, custom: Boolean(p.art && p.art.startsWith("/api/")),
        onArt: async (file) => { try { await sendArt("plugin", p.name, file); await refreshPlugins(); } catch (err) { alert(err.message); } },
        onArtRemove: async () => { await api("DELETE", `/api/art/plugin/${p.name}`); await refreshPlugins(); } }));
    if (p.settings && p.on) { // its own settings, while it is on
      const page = settingsPage(p);
      box.append(h("h4", {}, `⚙️ ${t("ext.settings")}`), page.box);
      page.refresh();
    }
    return box;
  }

  // ---- 总览 ----

  async function refreshOverview() {
    if (open !== "overview") return;
    const r = await api("GET", "/api/extensions").catch(() => null);
    if (!r) return;
    const sep = t("list.sep");
    // What is wrong anywhere, first: each with the way to it.
    const go = (x) => {
      if (x.go === "family") return null;
      const where = x.go === "engine" ? (x.kind === "recall" ? ["plugins", "folder/memory"] : x.kind === "read" ? ["sources", "reach/reading"]
        : ["plugins", ENGINE_AT[x.kind]]) : [x.go, x.id];
      return h("button", { type: "button", onclick: () => openPage(...where) }, t("ext.ov.go"));
    };
    const problems = (r.problems || []).map((x) => h("div", { class: "ext-row problem" },
      h("div", { class: "ext-row-head" }, h("strong", {}, x.what), go(x)), h("span", { class: "small bad" }, x.why)));
    const rc = r.reach || {};
    const state = [
      rc.offline ? t("ext.ov.offline") : t("ext.ov.online"),
      t(rc.reading && !rc.offline ? "ext.ov.reading_on" : "ext.ov.reading_off"),
      t("ext.ov.tools_on", { n: rc.tools_on ?? 0 }),
      t("ext.folder.recall_now", { name: r.recall || "" }),
    ];
    // Each of the family in a row (lively.md, 110): what she runs on and the tools she can reach; where each one
    // is, folded under the row.
    const people = (r.family || []).map((m) => {
      const tools = rc.offline ? [] : m.tools;
      return h("details", { class: `ov-member${m.why_not ? " problem" : ""}` },
        h("summary", {},
          h("strong", {}, m.name),
          m.connection ? h("span", { class: "tag", title: m.connection.model || "" }, m.connection.name) : null,
          tools.length ? tools.map((x) => h("span", { class: "tag ok" }, x.name))
            : h("span", { class: "small muted" }, rc.offline ? t("ext.ov.member_offline_short") : t("ext.ov.member_no_tools_short")),
          m.why_not ? h("span", { class: "tag warn" }, t("ext.ov.member_trouble")) : null),
        m.why_not ? h("p", { class: "small bad" }, m.why_not) : null,
        tools.length ? h("ul", { class: "small ov-tools" }, ...tools.map((x) => h("li", {}, h("strong", {}, x.name), `：${x.where.join(sep)}`)))
          : h("p", { class: "small muted" }, rc.offline ? t("ext.ov.member_offline") : t("ext.ov.member_no_tools")));
    });
    // The old lists, folded: every source with its tools and places, every plugin.
    const where = (s) => {
      const lines = new Map();
      for (const p of s.places) {
        const who = p.users === null ? t("models.everyone") : p.users.length ? p.users.join(sep) : t("models.nobody");
        const line = `${p.kind}%s (${p.room}: ${who})`;
        lines.set(line, (lines.get(line) || 0) + 1);
      }
      return [...lines].map(([line, n]) => line.replace("%s", n > 1 ? ` ×${n}` : "")).join("; ");
    };
    const servers = r.servers.map((s) => h("div", { class: `ext-row${s.problem ? " problem" : ""}` },
      h("div", { class: "ext-row-head" },
        h("strong", {}, s.name), h("span", { class: "muted small" }, ` ${s.id}`),
        s.problem ? h("span", { class: "tag warn" }, s.problem) : h("span", { class: "tag ok" }, "✓")),
      s.tools.length ? h("div", { class: "ext-tools" }, ...s.tools.map((tool) =>
        h("span", { class: `tag mode-${tool.mode}`, title: tool.description }, tool.name, h("span", { class: "muted" }, ` · ${t(`tools.mode.${tool.mode}`)}`)))) : null,
      h("span", { class: "small" }, s.places.length ? t("ext.on_at", { where: where(s) })
        : s.kinds.length ? t("ext.carried_not_on", { kinds: s.kinds.join(sep) }) : t("tools.carried_by_none")),
      s.who.length ? h("span", { class: "small" }, t("ext.who", { names: s.who.join(sep) })) : null));
    const pluginRows = r.plugins.map((p) => h("div", { class: "ext-row" },
      h("div", { class: "ext-row-head" }, h("strong", {}, said(p, "title")), h("span", { class: `tag ${p.on ? "ok" : ""}` }, p.on ? t("switch.on") : t("switch.off"))),
      h("span", { class: "muted small" }, said(p, "tagline")),
      p.kinds.length ? h("span", { class: "small" }, t("ext.brings_connections", { kinds: p.kinds.join(sep) })) : null));
    overview.replaceChildren(
      // How things stand, in one line of tags; what is wrong, under it, only when something is.
      h("div", { class: "ov-chips" },
        h("span", { class: `tag ${problems.length ? "warn" : "ok"}` }, problems.length ? t("ext.ov.problems", { n: problems.length }) : t("ext.ov.all_well")),
        ...state.map((x) => h("span", { class: "tag" }, x))),
      ...problems,
      h("h3", {}, t("ext.ov.family")),
      ...(people.length ? people : [h("p", { class: "small muted" }, t("ext.ov.no_family"))]),
      h("details", { class: "shelf" }, h("summary", {}, t("ext.sources_count", { n: r.servers.length })),
        ...(servers.length ? servers : [h("p", { class: "muted small" }, t("ext.sources_none"))]),
        h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => openPage("sources") }, t("ext.to_sources")))),
      h("details", { class: "shelf" }, h("summary", {}, t("ext.plugins_count", { n: r.plugins.length })), ...pluginRows));
  }

  // Replay (plug-points.md, 6): the latest times they spoke, what each way would have had them remember.
  function replayBox(k) {
    const others = k.options.filter((o) => o.id !== "home");
    const pick = h("select", {}, ...others.map((o) => h("option", { value: o.id, selected: o.id === k.chosen }, o.label)));
    const out = h("div", { class: "replay" });
    const run = h("button", { type: "button", onclick: async () => {
      out.replaceChildren(h("p", { class: "muted small" }, t("ext.replay_running")));
      try { showReplay(out, await api("POST", "/api/engines/replay", { engine: pick.value, limit: 50 }), pick.selectedOptions[0].textContent); }
      catch (err) { out.replaceChildren(h("p", { class: "small bad" }, err.message)); }
    } }, t("ext.replay_run"));
    return h("details", { class: "replay-box" }, h("summary", { class: "small" }, t("ext.replay"), hint(t("ext.replay_hint"))),
      h("div", { class: "row-buttons" }, pick, run), out);
  }

  function showReplay(out, r, label) {
    const home = t("ext.replay_home");
    const tally = h("p", { class: "small" });
    const count = (n) => { tally.textContent = t("ext.replay_tally", { home: n.home, label, engine: n.engine, same: n.same }); };
    count(r.tally);
    const list = (items) => items.length
      ? h("ul", {}, ...items.map((m) => h("li", { class: m.only ? "only" : "" }, m.text)))
      : h("p", { class: "muted small" }, t("ext.replay_nothing"));
    const differ = r.turns.filter((x) => !x.same).length;
    out.replaceChildren(
      h("p", { class: "small" }, t("ext.replay_done", { n: r.turns.length, differ })), tally,
      ...r.turns.map((turn) => {
        const marks = h("div", { class: "row-buttons" }, ...[["home", t("ext.replay_home_better")], ["engine", t("ext.replay_engine_better", { label })], ["same", t("ext.replay_same")]].map(([v, text]) =>
          h("button", { type: "button", class: turn.vote === v ? "primary" : "", onclick: async (e) => {
            try {
              count(await api("PUT", "/api/engines/replay/vote", { engine: r.engine, message: turn.message, pick: v }));
              turn.vote = v;
              for (const b of marks.children) b.classList.toggle("primary", b === e.target);
            } catch (err) { alert(err.message); }
          } }, text)));
        return h("div", { class: `replay-turn${turn.same ? " same" : ""}` },
          h("div", { class: "small" }, h("strong", {}, turn.name), ` ${new Date(turn.at * 1000).toLocaleString()}: ${turn.said}`),
          h("div", { class: "muted small" }, ...turn.before.map((line) => h("div", {}, line))),
          h("div", { class: "replay-sides" },
            h("div", {}, h("span", { class: "small" }, home), list(turn.home)),
            h("div", {}, h("span", { class: "small" }, label), turn.error ? h("p", { class: "small bad" }, t("ext.replay_error", { why: turn.error })) : list(turn.engine))),
          turn.same ? h("span", { class: "muted small" }, t("ext.replay_alike")) : marks);
      }));
  }

  // ---- open and close ----

  function show(key = open) {
    open = key;
    for (const [k, b] of Object.entries(tabs)) b.classList.toggle("on", k === key);
    body.replaceChildren(parts[key]);
    if (key === "plugins") return refreshPlugins();
    if (key === "sources") return Promise.all([loadReach(), sources.refresh()]);
    return refreshOverview();
  }

  // part: which of them; pick: the card to open there.
  async function openPage(part = open, pick = null) {
    layer.hidden = false;
    await show(parts[part] ? part : "plugins");
    if (pick) (part === "plugins" ? pluginGal : sources.gallery).select(pick);
  }

  function close() {
    layer.hidden = true;
    document.dispatchEvent(new Event("page-closed")); // what the side panel lent it goes back
  }

  // What the side panel unfolds: small cards to open on the page, and the two that fit right there. An element is in
  // one place at a time: back from the page, it comes back to the panel.
  async function peek(part) {
    if (part === "plugins") {
      plugins = (await api("GET", "/api/plugins")).plugins;
      await loadEngines();
      return pluginItems().map((it) => smallCard(it.folder ? folderCard(it) : pluginCard(it), () => openPage("plugins", it.id)));
    }
    if (part === "sources") {
      await loadReach();
      return sources.small((id) => (id ? openPage("sources", id) : openPage("sources").then(() => sources.add())));
    }
    open = "overview"; // what refreshOverview goes by
    await refreshOverview();
    return [overview];
  }

  return { open: openPage, close, peek };
}
