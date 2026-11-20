// 向量记忆's own page (plug-points.md, 5): where the embedding model is, which one, how many memories come to
// mind at most and how alike they must be; a try; and where her memories go.

import { t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";

export function vectorsSettings() {
  const box = h("div", { class: "vectors" });

  async function refresh() {
    const s = await api("GET", "/api/plugins/vectors/settings");
    const said = h("p", { class: "small muted" });
    const url = h("input", { value: s.base_url, placeholder: "http://127.0.0.1:11434/v1" });
    const model = h("input", { value: s.model, placeholder: "bge-m3" });
    const key = h("input", { type: "password", autocomplete: "off", placeholder: s.key_hint ? t("vectors.saved_a_leave_empty", { a: s.key_hint }) : t("vectors.usually_not_needed_locally") });
    const top = h("input", { type: "number", min: 1, max: 20, value: s.top, style: "width: 6em" });
    const score = h("input", { type: "number", min: 0, max: 1, step: 0.05, value: s.min_score, style: "width: 6em" });
    const save = h("button", { type: "button", class: "primary", onclick: async () => {
      try {
        await api("PUT", "/api/plugins/vectors/settings", { base_url: url.value, model: model.value, api_key: key.value, top: top.value, min_score: score.value });
        await refresh();
      } catch (err) { said.textContent = err.message; }
    } }, t("vectors.save"));
    const tryIt = h("button", { type: "button", onclick: async () => {
      said.textContent = t("vectors.trying");
      try {
        const r = await api("POST", "/api/plugins/vectors/try");
        said.textContent = t("vectors.works_each_memory_becomes", { a: r.dimensions });
      } catch (err) { said.textContent = err.message; }
    } }, t("vectors.try_it"));
    box.replaceChildren(
      h("p", { class: "small" }, t("vectors.her_memories_go_to"), h("span", { class: `tag ${s.local ? "ok" : "warn"}` }, s.where)),
      h("p", { class: "muted small" }, t("vectors.to_keep_memories_on")),
      field(t("vectors.address"), url, t("vectors.where_the_openai_compatible")),
      field(t("vectors.embedding_model"), model),
      field("key", key, t("vectors.usually_not_needed_locally_2")),
      h("div", { class: "row-buttons" }, field(t("vectors.memories_recalled_at_once"), top), field(t("vectors.how_alike_counts_0"), score)),
      h("p", { class: "muted small" }, t("vectors.a_memories_worked_out", { a: s.worked_out })),
      h("div", { class: "row-buttons" }, save, tryIt), said);
  }

  return { box, refresh };
}
