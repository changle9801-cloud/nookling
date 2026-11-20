// 设置 → 插件 → 表情包: the family's stickers, memes and kaomoji. Each change is saved as it is made.

import { t } from "/static/i18n.js";
import { api, field, h, hint, iconButton } from "/static/ui.js";

const URL_BASE = "/api/plugins/stickers/settings";

export function stickersSettings() {
  const box = h("div", { class: "plugin-settings stickers-settings" });
  let lib = null;

  async function refresh() {
    show(await api("GET", URL_BASE));
  }

  async function change(body) {
    try {
      show(await api("PUT", URL_BASE, body));
    } catch (err) { alert(err.message); }
  }

  // Who may use it: nobody ticked means everyone.
  function whoPicker(item, save) {
    const boxes = lib.family.map((m) => h("label", { class: "check small" },
      h("input", { type: "checkbox", checked: item.members.includes(m.id), onchange: () =>
        save(boxes.filter((b) => b.querySelector("input").checked).map((b) => b.dataset.id)) }), ` ${m.name}`));
    lib.family.forEach((m, i) => { boxes[i].dataset.id = m.id; });
    const names = item.members.map((id) => lib.family.find((m) => m.id === id)?.name).filter(Boolean);
    return h("details", { class: "who" }, h("summary", { class: "small" }, names.length ? t("stickers.only_a", { a: names.join(t("list.sep")) }) : t("stickers.everyone")),
      h("div", { class: "row-buttons" }, ...boxes));
  }

  function stickerCard(s) {
    const label = h("input", { value: s.label, maxlength: 30 });
    const description = h("input", { value: s.description, maxlength: 100, placeholder: t("stickers.when_to_use_it") });
    const preview = s.file.endsWith(".tgs") ? h("div", { class: "sticker-thumb muted small" }, t("stickers.animated_sticker"))
      : s.file.match(/\.(webm|mp4)$/) ? h("video", { class: "sticker-thumb", src: `/api/images/${s.file}`, muted: true, loop: true, autoplay: true })
        : h("img", { class: "sticker-thumb", src: `/api/images/${s.file}`, alt: s.label, loading: "lazy" });
    const save = () => change({ sticker: { id: s.id, label: label.value, description: description.value } });
    label.addEventListener("change", save);
    description.addEventListener("change", save);
    return h("div", { class: `sticker-card${s.enabled ? "" : " faded"}` }, preview, label, description,
      whoPicker(s, (ids) => change({ sticker: { id: s.id, members: ids } })),
      h("div", { class: "row-buttons small-buttons" },
        h("label", { class: "check small" }, h("input", { type: "checkbox", checked: s.enabled,
          onchange: (e) => change({ sticker: { id: s.id, enabled: e.target.checked } }) }), t("stickers.use")),
        iconButton("trash", t("stickers.delete"), () => confirm(t("stickers.delete_a", { a: s.label })) && change({ delete_sticker: s.id }), "danger")));
  }

  function addSticker() {
    const file = h("input", { type: "file", accept: ".webp,.tgs,.webm,.gif,.mp4,.png,.jpg,.jpeg" });
    const label = h("input", { maxlength: 30, placeholder: t("stickers.a_name_like_headpat") });
    const description = h("input", { maxlength: 100, placeholder: t("stickers.when_to_use_it_2") });
    const go = h("button", { type: "button", class: "primary", onclick: async () => {
      const f = file.files[0];
      if (!f) return alert(t("stickers.pick_a_picture_first"));
      const data = await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result.split(",")[1]); r.readAsDataURL(f); });
      await change({ add_sticker: { name: f.name, data, label: label.value, description: description.value } });
    } }, t("stickers.add_it"));
    return h("details", { class: "shelf" }, h("summary", { class: "small" }, t("stickers.add_a_sticker")),
      h("div", { class: "row-buttons" }, file, label, description, go));
  }

  function listRows(kind, items, fields, withWho) {
    const rows = items.map((x) => {
      const inputs = fields.map(([key, placeholder, max]) => {
        const input = h("input", { value: x[key] || "", placeholder, maxlength: max });
        input.addEventListener("change", () => change({ [kind]: { id: x.id, [key]: input.value } }));
        return input;
      });
      return h("div", { class: `lib-row${x.enabled ? "" : " faded"}` }, ...inputs,
        withWho ? whoPicker(x, (ids) => change({ [kind]: { id: x.id, members: ids } })) : null,
        h("label", { class: "check small" }, h("input", { type: "checkbox", checked: x.enabled,
          onchange: (e) => change({ [kind]: { id: x.id, enabled: e.target.checked } }) }), t("stickers.use")),
        iconButton("trash", t("stickers.delete"), () => change({ [`delete_${kind}`]: x.id }), "danger"));
    });
    const fresh = fields.map(([, placeholder, max]) => h("input", { placeholder, maxlength: max }));
    const add = h("button", { type: "button", onclick: () =>
      change({ [kind]: Object.fromEntries(fields.map(([key], i) => [key, fresh[i].value])) }) }, t("stickers.add"));
    return [...rows, h("div", { class: "lib-row" }, ...fresh, add)];
  }

  function show(view) {
    lib = view;
    const per = h("select", { onchange: () => change({ per_message: per.value }) },
      ...[0, 1, 2, 3].map((n) => h("option", { value: n }, n ? t("stickers.a", { a: n }) : t("stickers.no_stickers"))));
    per.value = lib.per_message;
    box.replaceChildren(
      field(t("stickers.stickers_per_message_at"), per),
      h("h4", {}, t("stickers.stickers_a", { a: lib.stickers.length })),
      addSticker(),
      h("div", { class: "sticker-grid" }, ...lib.stickers.map(stickerCard)),
      h("h4", {}, t("stickers.kaomoji"), hint(t("stickers.each_member_only_uses"))),
      ...listRows("kaomoji", lib.kaomoji, [["text", t("stickers.kaomoji"), 40], ["mood", t("stickers.what_mood"), 20]], true),
      h("h4", {}, t("stickers.running_jokes"), hint(t("stickers.the_home_s_running"))),
      ...listRows("meme", lib.memes, [["text", t("stickers.the_joke"), 200], ["url", t("stickers.source_link_optional"), 300]], false));
  }

  return { box, refresh };
}
