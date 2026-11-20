// 写给她们的话: what the owner says to the family, in their own words. It is with them whenever they think or talk.
import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";

export function letterBox() {
  // Small and empty until something is written (lively.md, 110): the draft, a page of it, comes when asked for.
  const text = h("textarea", { rows: 8, maxlength: 2000, class: "letter-text", "aria-label": t("letter.title"), placeholder: t("letter.placeholder") });
  const draft = h("button", { type: "button", onclick: () => { text.value = t("letter.draft"); draft.hidden = true; text.focus(); } }, t("letter.use_draft"));
  const state = h("p", { class: "small muted", role: "status" });
  const clear = h("button", { type: "button" }, t("letter.take_back"));
  const shows = (saved) => {
    state.textContent = t(saved ? "letter.with_them" : "letter.not_yet");
    clear.hidden = !saved;
    draft.hidden = Boolean(text.value.trim());
  };
  const save = async (letter) => {
    try {
      const r = await api("PUT", "/api/letter", { letter });
      shows(Boolean(r.letter));
      state.textContent = t(r.letter ? "letter.saved" : "letter.taken_back");
      return r;
    } catch (err) {
      state.textContent = err.message;
      return null;
    }
  };
  clear.onclick = async () => { if (await save("")) { text.value = ""; draft.hidden = false; } };
  return {
    el: h("div", { class: "letter" }, h("p", { class: "small muted" }, t("letter.about")), state, text,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: () => save(text.value) }, t("letter.save")), draft, clear)),
    refresh: async () => {
      const r = await api("GET", "/api/letter").catch(() => ({ letter: "" }));
      text.value = r.letter || "";
      shows(Boolean(r.letter));
    },
  };
}
