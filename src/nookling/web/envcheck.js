// 设置 → 环境 (lively.md, 111): what this computer has of the programs and files some parts of the home need. A row
// each: found or not, what it is for, how to get it. The speech model's folder can be set here.
import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";

export function envPanel() {
  const list = h("div", { class: "env-list" });
  const trouble = h("p", { class: "error small", hidden: true });

  function speechBox(row, links) {
    const folder = h("input", { type: "text", value: row.setting || "", placeholder: row.home_folder, "aria-label": t("env.speech_folder") });
    const keep = async () => {
      try {
        draw(await api("PUT", "/api/environment/speech", { folder: folder.value }));
        trouble.hidden = true;
      } catch (e) {
        trouble.textContent = e.message;
        trouble.hidden = false;
      }
    };
    return h("div", { class: "env-more" },
      row.found ? h("p", { class: "small muted" }, t(`env.speech_from_${row.from}`, { a: row.where })) : null,
      row.missing.includes("sensevoice") ? h("p", { class: "small" }, t("env.speech_get", { a: row.home_folder }), " ",
        h("a", { href: links.speech_link, target: "_blank", rel: "noopener" }, t("env.speech_link"))) : null,
      row.missing.includes("vad") ? h("p", { class: "small" }, t("env.vad_get"), " ",
        h("a", { href: links.vad_link, target: "_blank", rel: "noopener" }, t("env.vad_link"))) : null,
      h("label", { class: "small env-folder" }, h("span", {}, t("env.speech_folder")), folder,
        h("button", { type: "button", onclick: keep }, t("env.speech_keep"))));
  }

  function draw(r) {
    const ok = r.checks.filter((x) => x.found).length;
    list.replaceChildren(
      h("p", { class: "small muted" }, t("env.summary", { a: ok, b: r.checks.length })),
      ...r.checks.map((row) => {
        const name = row.id.startsWith("cli-") ? row.id.slice(4) : t(`env.${row.id}`);
        return h("div", { class: `env-row${row.found ? " found" : ""}` },
          h("div", { class: "env-head" },
            h("span", { class: `tag ${row.found ? "ok" : ""}` }, row.found ? t("env.found") : t("env.missing")),
            h("strong", {}, name),
            h("span", { class: "small muted" }, t(`env.for_${row.needed}`))),
          row.found && row.where && row.id !== "speech" ? h("p", { class: "small muted env-where" }, row.where) : null,
          !row.found && row.id !== "speech" ? h("p", { class: "small" }, t(row.id.startsWith("cli-") ? "env.how_cli" : `env.how_${row.id}`, { a: name })) : null,
          row.id === "speech" ? speechBox(row, r) : null);
      }));
  }

  return {
    el: h("div", { class: "run-part env" }, trouble, list),
    async refresh() {
      const r = await api("GET", "/api/environment").catch(() => null);
      if (r) draw(r);
      else list.replaceChildren(h("p", { class: "muted small" }, t("env.unavailable")));
    },
  };
}
