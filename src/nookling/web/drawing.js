// 画画's own page (n4h-drawing.md): who may draw, with which brush, how many a day, in what style, and the latest
// pictures (each can be kept as a sticker). And the 画笔 (lively.md, 129): who may paint by her own hand, how many a
// day, in how many passes, and having one paint now.

import { t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";
import { painted, replayDialog } from "/static/paintview.js";

export function drawingSettings() {
  const box = h("div", { class: "drawing" });

  async function refresh() {
    const [s, fam] = await Promise.all([api("GET", "/api/plugins/drawing/settings"), api("GET", "/api/members")]);
    const said = h("p", { class: "small muted" });
    const who = fam.members.map((m) => h("label", { class: "check small" },
      h("input", { type: "checkbox", value: m.id, checked: s.members.includes(m.id) }),
      ` ${m.name}`, s.members.includes(m.id) ? h("span", { class: "muted" }, t("drawing.drew_a_today", { a: s.today[m.id] ?? 0 })) : null));
    const brush = h("select", {}, ...s.brushes.map((c) => h("option", { value: c.id, selected: c.id === s.brush }, c.name)));
    const perDay = h("input", { type: "number", min: 1, max: 20, value: s.per_day, style: "width: 6em" });
    const style = h("textarea", { rows: 3 }, s.style);
    const hands = fam.members.map((m) => h("label", { class: "check small" },
      h("input", { type: "checkbox", value: m.id, checked: s.hand.includes(m.id) }),
      ` ${m.name}`, s.hand.includes(m.id) ? h("span", { class: "muted" }, t("drawing.drew_a_today", { a: s.hand_today[m.id] ?? 0 })) : null));
    const handPerDay = h("input", { type: "number", min: 1, max: 10, value: s.hand_per_day, style: "width: 6em" });
    const passes = h("input", { type: "number", min: 2, max: 6, value: s.passes, style: "width: 6em" });
    const save = h("button", { type: "button", class: "primary", onclick: async () => {
      try {
        await api("PUT", "/api/plugins/drawing/settings", {
          members: who.map((l) => l.querySelector("input")).filter((i) => i.checked).map((i) => i.value),
          brush: brush.value ? Number(brush.value) : null, per_day: perDay.value, style: style.value,
          hand: hands.map((l) => l.querySelector("input")).filter((i) => i.checked).map((i) => i.value),
          hand_per_day: handPerDay.value, passes: passes.value,
        });
        said.textContent = t("drawing.saved");
        await refresh();
      } catch (err) { said.textContent = err.message; }
    } }, t("drawing.save"));
    // Now: have someone draw one of her own idea.
    const able = fam.members.filter((m) => s.members.includes(m.id));
    const pick = h("select", {}, ...able.map((m) => h("option", { value: m.id }, m.name)));
    const topic = h("input", { placeholder: t("drawing.what_to_draw_optional") });
    const now = able.length && s.brushes.length
      ? h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("drawing.now_let")), pick, topic,
        h("button", { type: "button", onclick: async (e) => {
          try {
            await api("POST", "/api/drawings/start", { member: pick.value, topic: topic.value });
            e.target.textContent = t("drawing.drawing_it_ll_be");
          } catch (err) { alert(err.message); }
        } }, t("drawing.draw_one")))
      : h("p", { class: "muted small" }, t("drawing.pick_who_may_draw"));
    // Now: have someone paint one with the 画笔, by her own hand.
    const canPaint = fam.members.filter((m) => s.hand.includes(m.id));
    const painter = h("select", {}, ...canPaint.map((m) => h("option", { value: m.id }, m.name)));
    const paintTopic = h("input", { placeholder: t("drawing.what_to_draw_optional") });
    const paintNow = canPaint.length
      ? h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("drawing.now_let")), painter, paintTopic,
        h("button", { type: "button", onclick: async (e) => {
          try {
            await api("POST", "/api/drawings/start", { member: painter.value, topic: paintTopic.value, hand: true });
            e.target.textContent = t("drawing.painting_it");
          } catch (err) { alert(err.message); }
        } }, t("drawing.paint_one")))
      : h("p", { class: "muted small" }, t("drawing.pick_who_may_paint"));
    const plain = h("button", { type: "button", class: "link small", onclick: () => { style.value = s.default_style; } }, t("drawing.back_to_the_default"));

    const recent = s.recent.map((d) => h("li", { class: "drawing-item" },
      d.ok ? h("a", { href: `/api/images/${d.file}`, target: "_blank" }, h("img", { src: `/api/images/${d.file}`, alt: d.label, loading: "lazy" })) : null,
      h("div", { class: "small" },
        h("strong", {}, d.name), t("drawing.drew_a", { a: d.label }), d.asked_by_name ? t("drawing.a_asked", { a: d.asked_by_name }) : "",
        h("div", { class: "muted" }, new Date(d.at * 1000).toLocaleString()),
        !d.ok ? h("div", { class: "bad" }, t("drawing.didn_t_come_out", { a: d.error || t("drawing.still_drawing") }))
          : painted(d.file) ? h("button", { type: "button", class: "link small", onclick: () => replayDialog(d.file) }, t("paint.watch"))
          : d.sticker ? h("div", { class: "muted" }, t("drawing.in_the_stickers"))
            : h("button", { type: "button", class: "link small", onclick: async (e) => {
              try { await api("POST", "/api/drawings/sticker", { file: d.file }); await refresh(); } catch (err) { e.target.textContent = err.message; }
            } }, t("drawing.keep_as_a_sticker")))));

    box.replaceChildren(...[
      h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("drawing.who_may_draw")), ...who),
      s.brushes.length
        ? field(t("drawing.brush"), brush, t("drawing.pictures_come_from_this"))
        : h("p", { class: "bad small" }, t("drawing.no_brush_yet_add")),
      field(t("drawing.drawings_per_member_per"), perDay),
      field(t("drawing.style"), style, t("drawing.every_picture_is_drawn")), plain,
      h("div", { class: "row-buttons" }, save), said,
      h("h4", {}, t("drawing.now")), now,
      h("h4", {}, t("drawing.by_hand")), h("p", { class: "small muted" }, t("drawing.by_hand_about")),
      h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("drawing.who_may_paint")), ...hands),
      field(t("drawing.paintings_per_day"), handPerDay), field(t("drawing.passes"), passes, t("drawing.passes_about")),
      h("div", { class: "row-buttons" }, h("button", { type: "button", class: "primary", onclick: () => save.click() }, t("drawing.save"))),
      paintNow,
      recent.length ? h("h4", {}, t("drawing.recent_drawings")) : null, recent.length ? h("ul", { class: "drawing-recent" }, ...recent) : null,
    ].filter(Boolean));
  }

  return { box, refresh };
}
