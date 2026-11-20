// 扩展 → 工具来源 (pages.md, 5): the MCP servers the family may use, as a gallery: a card each (its picture, its
// name, one line, a switch), a red dot when it has no tool ready. Opened on the right: each tool marked 只读
// (may be used), 要批准 (not yet: there is no asking the owner first so far) or 关; how it starts; which furniture
// can carry it (set on the furniture, models.md, 5 and 6). The first card adds one: pasted, found in the
// extensions folder, or filled in.

import { artButtons, cover } from "/static/cards.js";
import { gallery, smallAdd, smallCard, toggle } from "/static/gallery.js";
import { t } from "/static/i18n.js";
import { api, field, form, h, hint, iconButton, problem } from "/static/ui.js";

// A picture for a card (tool-cards.md, 6), sent as it is; the server checks and shrinks it.
export async function sendArt(kind, name, file) {
  const res = await fetch(`/api/art/${kind}/${encodeURIComponent(name)}`, { method: "PUT", body: file });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(problem(data.detail));
  return data;
}

const MODES = ["read", "approve", "off"];

// What is wrong with a source, if anything (its card's red dot says it).
function trouble(s) {
  if (!s.enabled) return "";
  if (s.account?.state === "login_required") return t("platform.account.login_required");
  if (!s.tools.length) return t("tools.not_asked");
  if (!s.tools.some((x) => x.mode === "read")) return t("tools.none_read");
  return "";
}

// A source's parts, each a card in its folder (2026-11-10): a platform's functions, 逛逛's places, or the tools of
// any other source with more than one. Each has its own switch.
function parts(s) {
  if (s.features?.length) {
    return s.features.filter((f) => f.supported).map((f) => ({ id: `${s.id}/${f.id}`, name: t(`platform.feature.${f.id}`),
      part: { kind: "feature", key: f.tool, on: f.mode === "read", about: s.tools.find((x) => x.name === f.tool)?.description || "" } }));
  }
  if (s.sites?.length) {
    return s.sites.map((x) => ({ id: `${s.id}/${x.id}`, name: x.name, part: { kind: "site", key: x.id, on: x.on, about: t(`tools.site.${x.id}`) } }));
  }
  if (s.tools.length < 2) return [];
  return s.tools.map((x) => ({ id: `${s.id}/${x.name}`, name: partName(x),
    part: { kind: "tool", key: x.name, on: x.mode === "read", mode: x.mode, about: x.description || "" } }));
}

// A tool's own name in the owner's words, when the home knows it; its title or name otherwise.
function partName(x) {
  const key = `tools.part.${x.name}`;
  return t(key) === key ? x.title || x.name : t(key);
}

// changed(): something about the sources changed (模型管理 shows them too). lead(): cards of its own before the
// sources (对外's switches); each may bring its own ``face`` and ``details``. offline(): everything out there is off.
export function sourcesGallery({ changed = () => {}, top = null, lead = () => [], offline = () => false } = {}) {
  let state = null;

  const gal = gallery({
    filters: false, // only the cards (2026-11-09)
    top,
    card: (it) => (it.face ? it.face(it) : it.part ? partCard(it) : sourceCard(it)),
    open: (it) => (it.details ? it.details(it) : it.part ? partDetails(it) : it.s ? sourceDetails(it.s) : addBox()),
    add: { label: t("tools.add"), icon: "＋", onclick: () => gal.openWith(addBox()) },
  });

  async function refresh() {
    show(await api("GET", "/api/tools"));
  }

  function show(view = state) {
    state = view;
    if (!state) return;
    gal.show([...lead(), ...state.servers.map((s) => {
      const kids = parts(s).map((k) => ({ ...k, s }));
      return { id: s.id, name: s.name, s, ...(kids.length ? { children: kids } : {}) };
    })]);
    if (gal.picked) gal.select(gal.picked); // what is open shows the change
  }

  // One part switched: a function or a tool read/off, or a place of 逛逛.
  function switchPart(s, part, on) {
    if (part.kind === "site") return change({ server: { id: s.id, sites: { [part.key]: on } } });
    return change({ server: { id: s.id, modes: { [part.key]: on ? "read" : "off" } } });
  }

  function partCard(it) {
    const { s, part } = it;
    const off = !part.on || !s.enabled || offline();
    return h("div", { class: `ext-card ext-part${off ? " off" : ""}` },
      cover(part.kind === "site" ? null : s.art, it.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, it.name),
        toggle({ on: part.on, label: t("ext.switch", { name: it.name }), onchange: (on) => switchPart(s, part, on) })),
      h("span", { class: "small muted ext-tagline" }, part.about || s.name),
      !s.enabled ? h("span", { class: "small muted" }, t("tools.part_source_off", { name: s.name })) : null);
  }

  function partDetails(it) {
    const { s, part } = it;
    const mode = part.kind === "tool" ? h("select", { onchange: () => change({ server: { id: s.id, modes: { [part.key]: mode.value } } }) },
      ...MODES.map((v) => h("option", { value: v, selected: v === part.mode }, t(`tools.mode.${v}`)))) : null;
    return h("div", { class: "ext-details" },
      cover(part.kind === "site" ? null : s.art, it.name),
      h("div", { class: "ext-card-head" }, h("h3", {}, it.name),
        toggle({ on: part.on, label: t("ext.switch", { name: it.name }), onchange: (on) => switchPart(s, part, on) })),
      h("p", { class: "small muted" }, t("tools.part_of", { name: s.name }), part.kind === "tool" ? ` · ${part.key}` : ""),
      part.about ? h("p", {}, part.about) : null,
      mode ? field(t("tools.part_mode"), mode) : null,
      !s.enabled ? h("p", { class: "small warn" }, t("tools.part_source_off", { name: s.name })) : null,
      offline() ? h("p", { class: "small warn" }, t("reach.tools_offline")) : null,
      h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: () => gal.select(s.id) }, t("tools.part_whole", { name: s.name }))));
  }

  async function change(body) {
    try {
      show(await api("PUT", "/api/tools", body));
      changed();
    } catch (err) { alert(err.message); return false; }
  }

  function sourceCard(it) {
    const s = it.s;
    const why = trouble(s);
    const kids = parts(s);
    return h("div", { class: `ext-card${s.enabled && !offline() ? "" : " off"}` },
      cover(s.art, s.name),
      h("div", { class: "ext-card-head" }, h("span", { class: "gal-name" }, s.name),
        toggle({ on: s.enabled, label: t("ext.switch", { name: s.name }),
          onchange: (on) => change({ server: { id: s.id, enabled: on } }) })),
      h("span", { class: "small muted ext-tagline" }, s.description || s.id),
      s.account?.state ? h("span", { class: "small muted" }, t(`platform.account.${s.account.state}`)) : null,
      kids.length ? h("span", { class: "ext-count", title: t("tools.parts_on", { on: kids.filter((k) => k.part.on).length, n: kids.length }) },
        `📁 ${kids.filter((k) => k.part.on).length}/${kids.length}`) : null,
      why ? h("span", { class: "ext-dot", title: why, "aria-label": why }) : null);
  }

  function sourceDetails(s) {
    const result = h("p", { class: "small muted" });
    const discover = h("button", { type: "button", onclick: async () => {
      discover.disabled = true;
      result.textContent = t("tools.asking");
      try {
        show(await api("POST", `/api/tools/${s.id}/discover`));
        changed();
      } catch (err) {
        result.textContent = err.message;
      }
      discover.disabled = false;
    } }, `🔍 ${s.tools.length ? t("tools.ask_again") : t("tools.ask")}`);
    const on = state.on[s.id] || [];
    const rows = s.tools.map((tool) => {
      const mode = h("select", { onchange: () => change({ server: { id: s.id, modes: { [tool.name]: mode.value } } }) },
        ...MODES.map((v) => h("option", { value: v }, t(`tools.mode.${v}`))));
      mode.value = tool.mode;
      return h("div", { class: "lib-row" }, h("strong", { class: "small" }, tool.title || tool.name),
        h("span", { class: "muted small tool-desc" }, tool.description), mode);
    });
    const env = Object.keys(s.env || {});
    const features = (s.features || []).map((f) => h("div", { class: "platform-feature" },
      h("span", {}, t(`platform.feature.${f.id}`)),
      f.supported ? toggle({ on: f.mode === "read", label: t("platform.feature_switch", { name: t(`platform.feature.${f.id}`) }),
        onchange: (on) => change({ server: { id: s.id, modes: { [f.tool]: on ? "read" : "off" } } }) })
        : h("span", { class: "small muted" }, t("platform.unsupported"))));
    const ready = s.tools.filter((x) => x.mode === "read").length;
    const why = trouble(s);
    return h("div", { class: "ext-details" },
      cover(s.art, s.name),
      h("h3", {}, s.name), h("p", { class: "small muted" }, s.id),
      s.description ? h("p", {}, s.description) : null,
      h("p", { class: `small ${why ? "bad" : "muted"}` }, why || (s.enabled ? t("tools.ready", { n: ready }) : t("switch.off"))),
      artButtons({ art: s.art, custom: Boolean(s.art && s.art.startsWith("/api/")),
        onArt: async (file) => { try { await sendArt("tool", s.id, file); await refresh(); changed(); } catch (err) { alert(err.message); } },
        onArtRemove: async () => { await api("DELETE", `/api/art/tool/${s.id}`); await refresh(); } }),
      h("h4", {}, t(s.builtin ? "platform.functions" : "tools.tools")),
      ...(features.length ? features : rows),
      s.builtin ? accountControls(s) : null,
      h("details", { class: "shelf" }, h("summary", {}, t("platform.check_tools")),
        h("div", { class: "row-buttons" }, discover), result),
      h("h4", {}, t("tools.how")),
      h("p", { class: "muted small mono" }, s.transport === "stdio" ? `${s.command} ${(s.args || []).join(" ")}` : s.url),
      env.length ? h("p", { class: "muted small" }, t("tools.env", { names: env.join(t("list.sep")) })) : null,
      h("h4", {}, t("tools.furniture")),
      h("p", { class: "small" }, on.length ? t("tools.carried_by", { kinds: on.join(t("list.sep")) }) : t("tools.carried_by_none")),
      h("div", { class: "row-buttons" },
        iconButton("trash", t("tools.delete"), () => confirm(t("tools.delete_ask", { name: s.name })) && change({ delete: s.id }), "quiet-danger")));
  }

  // What they did on the tablet (phone.md). Fetched when opened; the words they typed reach real people.
  function phoneLog(s) {
    const list = h("div", { class: "phone-log small" });
    let entries = null;
    const draw = () => {
      const words = (entries || []).filter((e) => !only.checked || ["type_text", "run_command"].includes(e.did));
      list.replaceChildren(...(words.length ? words.map((e) => h("div", { class: `phone-entry${["type_text", "run_command"].includes(e.did) ? " said" : ""}` },
        h("span", { class: "muted" }, `${e.when} ${e.name} · ${t(`phone.did.${e.did}`)}`),
        e.what ? h("div", { class: "phone-what" }, e.what) : null,
        e.on ? h("div", { class: "muted" }, t("phone.pressed", { a: e.on })) : null,
        e.got ? h("div", { class: "muted phone-what" }, e.got) : null)) : [h("p", { class: "muted" }, t("phone.nothing_yet"))]));
    };
    const only = h("input", { type: "checkbox", onchange: draw });
    return h("details", { class: "shelf", ontoggle: async (e) => {
      if (!e.target.open) return;
      try { entries = (await api("GET", `/api/tools/${s.id}/log`)).log; draw(); }
      catch (err) { list.replaceChildren(h("p", { class: "muted" }, err.message)); }
    } }, h("summary", {}, t("phone.what_they_did")),
      h("label", { class: "check small" }, only, ` ${t("phone.only_words")}`), list);
  }

  function accountControls(s) {
    const said = h("p", { class: "small muted", role: "status" }, t(`platform.account.${s.account.state}`));
    const picture = h("img", { class: "platform-qr", hidden: true, alt: t("platform.qr_alt", { name: s.name }) });
    const box = h("div", { class: "platform-account" }, h("h4", {}, t("platform.account")), said);
    const check = h("button", { type: "button", onclick: async () => {
      check.disabled = true;
      said.textContent = t("platform.checking");
      try { const result = await api("POST", `/api/tools/${s.id}/check`); said.textContent = t(`platform.account.${result.state}`); }
      catch (err) { said.textContent = err.message; }
      finally { check.disabled = false; }
    } }, t("platform.check"));
    if (["xiaoheihe", "bilibili"].includes(s.builtin)) {
      let polling = false;
      const poll = async () => {
        if (!box.isConnected) { polling = false; return; }
        try {
          const status = await api("GET", `/api/tools/${s.id}/login`);
          if (status.state === "idle") { polling = false; return; }
          said.textContent = status.message || t(`platform.login.${status.state}`, { name: s.name });
          picture.hidden = !status.image;
          if (status.image) picture.src = `${status.image}&at=${Date.now()}`;
          if (status.state === "saved") {
            polling = false;
            if (s.account.state !== "saved") { await refresh(); changed(); }
            return;
          }
          if (["starting", "waiting", "scanned"].includes(status.state)) { setTimeout(poll, 2000); return; }
        } catch (err) { said.textContent = err.message; }
        polling = false;
      };
      const login = h("button", { type: "button", onclick: async () => {
        login.disabled = true;
        try {
          await api("POST", `/api/tools/${s.id}/login`);
          if (!polling) { polling = true; await poll(); }
        } catch (err) { said.textContent = err.message; }
        finally { login.disabled = false; }
      } }, t("platform.login"));
      box.append(h("div", { class: "row-buttons" }, login, check), picture,
        h("p", { class: "small muted" }, t("platform.login_hint", { name: s.name })));
      setTimeout(() => { if (!polling) { polling = true; poll(); } }, 0);
    }
    if (s.builtin === "phone") {
      const word = h("input", { type: "password", autocomplete: "new-password", maxlength: 32, placeholder: t("platform.lock_placeholder") });
      const save = async (password) => {
        try { show(await api("PUT", `/api/tools/${s.id}/lock`, { password })); changed(); }
        catch (err) { said.textContent = err.message; }
      };
      box.append(h("h4", {}, t("platform.lock")),
        h("p", { class: "small muted" }, t(s.account.lock ? "platform.lock_saved" : "platform.lock_none")),
        word,
        h("div", { class: "row-buttons" },
          h("button", { type: "button", class: "primary", onclick: () => save(word.value) }, t("platform.lock_save")),
          s.account.lock ? h("button", { type: "button", onclick: () => save("") }, t("platform.lock_forget")) : null),
        h("p", { class: "small muted" }, t("platform.lock_hint")),
        phoneLog(s));
    }
    if (["bilibili", "youtube"].includes(s.builtin)) {
      const file = h("input", { type: "file", accept: ".txt", hidden: true, onchange: async () => {
        if (!file.files[0]) return;
        try {
          const response = await fetch(`/api/tools/${s.id}/cookies`, { method: "PUT", body: file.files[0] });
          const result = await response.json();
          if (!response.ok) throw new Error(problem(result.detail));
          show(result); changed();
        } catch (err) { said.textContent = err.message; }
      } });
      box.append(h("button", { type: "button", onclick: () => file.click() }, t("platform.import_cookies")), file,
        h("p", { class: "small muted" }, t("platform.cookies_hint")));
    }
    return box;
  }

  // Adding a source, three ways.
  function addBox() {
    return h("div", { class: "ext-details" }, h("h3", {}, t("tools.add"), hint(t("tools.intro"))),
      h("div", { class: "platform-presets" }, ...state.presets.filter((p) => p.builtin).map((p) =>
        h("button", { type: "button", onclick: async () => {
          let id = p.id, index = 2;
          while (state.servers.some((s) => s.id === id)) id = `${p.id}-${index++}`;
          await change({ add: { id, preset: p.id } });
          gal.select(id);
        } }, t("platform.add", { name: p.name })))),
      pasteBox(), folderPart(), addForm());
  }

  function addForm() {
    const preset = h("select", {}, h("option", { value: "" }, t("tools.preset_own")),
      ...state.presets.filter((p) => !p.builtin && !state.servers.some((s) => s.id === p.id)).map((p) => h("option", { value: p.id }, t("tools.preset", { name: p.name }))));
    const id = h("input", { maxlength: 32, placeholder: t("tools.id_hint") });
    const name = h("input", { maxlength: 30 });
    const transport = h("select", {}, h("option", { value: "stdio" }, t("tools.stdio")), h("option", { value: "http" }, t("tools.http")));
    const command = h("input", { placeholder: t("tools.command_hint") });
    const args = h("textarea", { rows: 2, placeholder: t("tools.args_hint") });
    const url = h("input", { placeholder: "https://…/mcp" });
    const env = h("textarea", { rows: 2, placeholder: t("tools.env_hint") });
    const description = h("input", { maxlength: 200 });
    preset.addEventListener("change", () => {
      const p = state.presets.find((x) => x.id === preset.value);
      if (!p) return;
      id.value = p.id; name.value = p.name; transport.value = p.transport; command.value = p.command;
      args.value = p.args.join("\n"); description.value = p.description;
    });
    return h("details", { class: "shelf" }, h("summary", {}, `✍️ ${t("tools.fill_in")}`),
      form(t("models.add"), async () => {
        const p = state.presets.find((x) => x.id === preset.value) || {};
        await change({ add: { id: id.value, name: name.value, description: description.value, transport: transport.value,
          command: command.value, args: args.value, url: url.value, env: env.value, timeout: p.timeout || 600 } });
      }, field(t("tools.from"), preset), h("div", { class: "two" }, field("id", id), field(t("models.name"), name)),
      field(t("tools.description"), description), field(t("tools.transport"), transport), field(t("tools.command"), command),
      field(t("tools.args"), args), field(t("tools.url"), url), field(t("tools.env_label"), env)));
  }

  // A configuration pasted from a README (extensions.md, 2): every server in it, then each asked for its tools.
  function pasteBox() {
    const text = h("textarea", { rows: 6, spellcheck: false,
      placeholder: '{\n  "mcpServers": {\n    "name": { "command": "npx", "args": ["-y", "some-mcp"] }\n  }\n}' });
    const said = h("div", { class: "small paste-said" });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      go.disabled = true;
      said.replaceChildren(t("tools.adding"));
      try {
        const r = await api("POST", "/api/tools/import", { config: text.value });
        show(r);
        changed();
        const lines = r.skipped.map((s) => h("div", { class: "bad" }, t("tools.skipped", { why: s })));
        said.replaceChildren(h("div", {}, r.added.length ? t("tools.added", { n: r.added.length, names: r.added.join(t("list.sep")) }) : t("tools.added_none")), ...lines);
        for (const sid of r.added) { // one by one: the first start of a uvx/npx server may download things
          const line = h("div", { class: "muted" }, t("tools.asking_one", { id: sid }));
          said.append(line);
          try {
            const v = await api("POST", `/api/tools/${sid}/discover`);
            show(v);
            const found = v.servers.find((s) => s.id === sid)?.tools || [];
            line.textContent = t("tools.found", { id: sid, n: found.length, names: found.map((x) => x.name).join(t("list.sep")) });
            line.className = "";
          } catch (err) {
            line.textContent = `${sid}: ${err.message}`;
            line.className = "bad";
          }
          changed();
        }
        if (r.added.length) text.value = "";
      } catch (err) {
        said.replaceChildren(h("div", { class: "bad" }, err.message));
      }
      go.disabled = false;
    } }, t("models.add"));
    return h("details", { class: "shelf" }, h("summary", {}, `📋 ${t("tools.paste")}`, hint(t("tools.paste_hint"))),
      text, h("div", { class: "row-buttons" }, go), said);
  }

  // The extensions folder (extensions.md, 2): what the owner dropped in, recognised, added with a click.
  function folderPart() {
    const box = h("div", { class: "folder-found" });
    async function look() {
      const r = await api("GET", "/api/extensions/folder").catch(() => null);
      if (!r) return;
      const said = h("div", { class: "small paste-said" });
      box.replaceChildren(...[
        h("p", { class: "muted small" }, t("tools.folder_hint"), h("code", {}, r.folder)),
        ...r.found.map((f) => h("div", { class: "lib-row" },
          h("strong", { class: "small" }, f.name), h("span", { class: "muted small tool-desc" }, `${f.how} · ${f.start}`),
          f.added ? h("span", { class: "tag ok" }, t("tools.folder_added", { id: f.added })) : h("button", { type: "button", onclick: async (e) => {
            e.target.disabled = true;
            try {
              const v = await api("POST", "/api/extensions/folder", { key: f.key });
              show(v);
              said.textContent = t("tools.asking_one", { id: v.added });
              show(await api("POST", `/api/tools/${v.added}/discover`));
              said.textContent = t("tools.folder_done", { id: v.added });
            } catch (err) { said.textContent = err.message; }
            changed();
            await look();
          } }, t("models.add")))),
        ...r.unknown.map((u) => h("div", { class: "small" }, h("strong", {}, u.key), h("span", { class: "muted" }, ` ${t("tools.folder_unknown", { why: u.why })}`))),
        !r.found.length && !r.unknown.length ? h("p", { class: "muted small" }, t("tools.folder_empty")) : null,
        h("div", { class: "row-buttons" }, h("button", { type: "button", onclick: look }, t("tools.folder_again"))), said,
      ].filter(Boolean));
    }
    return h("details", { class: "shelf", ontoggle: (e) => e.target.open && look() },
      h("summary", {}, `📁 ${t("tools.folder")}`), box);
  }

  // The small cards of the side panel. go(id): that one on the page, or adding one when there is no id.
  async function small(go) {
    await refresh();
    return [smallAdd(t("tools.add"), () => go(null)),
      ...lead().map((it) => smallCard(it.face(it), () => go(it.id))),
      ...state.servers.map((s) => smallCard(sourceCard({ s }), () => go(s.id)))];
  }

  return { el: gal.el, refresh, redraw: () => show(), gallery: gal, small, add: () => gal.openWith(addBox()) };
}
