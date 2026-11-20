// 报修和拜托: a page of their own over the house. What doesn't work, said by one of the family or by the tool itself,
// and what she asks of the owner on the tablet. They waited inside 布置, among the furniture, where nobody looks for
// them. Fixed lets a tool try again; the answer reaches everyone either way.
//
// Cards (2026-11-11): each one a card, yellow for a repair and green for an ask, showing only its first words until
// it is opened; what to do about it is inside. A row on top shows all of them, or only the one kind.
import { t } from "/static/i18n.js";
import { icon } from "/static/icons.js";
import { api, h, hint } from "/static/ui.js";

function when(at) {
  return new Date(at * 1000).toLocaleString(t("notes.locale"), { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

const kindOf = (x) => (x.kind === "ask" ? "ask" : "repair");

function kindTag(x) {
  return h("span", { class: `tag kind-${kindOf(x)}` }, t(x.kind === "ask" ? "repairs.kind_ask" : "repairs.kind_repair"));
}

function who(x) {
  return x.names.length ? x.names.join("、") : t("repairs.by_itself");
}

function answerWord(x) {
  if (x.kind === "ask") return t(x.status === "fixed" ? "repairs.ask_done" : "repairs.ask_wont");
  return t(x.status === "fixed" ? "repairs.fixed" : "repairs.wont");
}

const KINDS = [["all", "repairs.show_all"], ["repair", "repairs.kind_repair"], ["ask", "repairs.kind_ask"]];

export function repairsPage({ dot }) {
  const body = h("div", { class: "repairs-body" });
  const peek = h("div", { class: "repairs-peek" }); // the same list in the side panel, to answer right there
  const layer = h("div", { class: "model-page repairs-page", hidden: true },
    h("header", { class: "mp-head" }, h("strong", {}, t("repairs.title"), hint(t("repairs.about"))),
      h("button", { type: "button", class: "mp-close", onclick: () => { layer.hidden = true; } }, t("gallery.close"))),
    body);
  document.body.append(layer);
  let drafts = {}; // what she is writing to them stays when the list comes back while she writes
  const opened = new Set(); // the cards opened stay open when the list comes back
  let only = "all"; // which kind shows, here and in the side panel alike
  let last = [];

  // A card: its kind, what it is about and the first of what was said; opened, all of it and what to do.
  function card(x, face, inside) {
    const el = h("details", { class: `repair kind-${kindOf(x)}${x.status === "open" ? "" : " done"}`, open: opened.has(x.id),
      ontoggle: () => { if (el.open) opened.add(x.id); else opened.delete(x.id); } },
    h("summary", { class: "repair-face" },
      h("span", { class: "repair-head" }, kindTag(x), ...face, h("span", { class: "muted small" }, when(x.answered || x.at))),
      h("strong", { class: "repair-thing" }, x.thing),
      h("span", { class: "repair-first" }, x.what)),
    h("div", { class: "repair-inside" }, h("p", { class: "repair-what" }, x.what), ...inside));
    return el;
  }

  function waiting(x) {
    const note = h("input", { placeholder: t("repairs.tell_them"), maxlength: 200, value: drafts[x.id] || "",
      "aria-label": t("repairs.tell_them"), oninput: () => { drafts[x.id] = note.value; } });
    const trouble = h("p", { class: "error small", hidden: true });
    const answer = (fixed) => async () => {
      try {
        const r = await api("POST", `/api/repairs/${x.id}`, { answer: fixed ? "fixed" : "wont", note: note.value });
        delete drafts[x.id];
        opened.delete(x.id);
        draw(r.repairs);
      } catch (err) {
        trouble.textContent = err.message;
        trouble.hidden = false;
      }
    };
    return card(x, [], [
      h("p", { class: "muted small" }, who(x)),
      note,
      trouble,
      h("div", { class: "row-buttons" },
        h("button", { type: "button", class: "primary", onclick: answer(true) }, t(x.kind === "ask" ? "repairs.ask_done" : "repairs.fixed")),
        h("button", { type: "button", onclick: answer(false) }, t(x.kind === "ask" ? "repairs.ask_wont" : "repairs.wont"))),
    ]);
  }

  function answered(x) {
    return card(x, [h("span", { class: `tag ${x.status === "fixed" ? "ok" : ""}` }, answerWord(x))], [
      h("p", { class: "muted small" }, who(x)),
      x.note ? h("p", { class: "muted small" }, t("repairs.you_said", { a: x.note })) : null,
    ]);
  }

  // 全部 / 报修 / 拜托, each with how many of its kind wait for an answer.
  function tabs(all) {
    return h("div", { class: "repairs-tabs", role: "tablist", "aria-label": t("repairs.title") },
      ...KINDS.map(([kind, word]) => {
        const n = all.filter((x) => x.status === "open" && (kind === "all" || kindOf(x) === kind)).length;
        return h("button", { type: "button", role: "tab", class: `repairs-tab tab-${kind}${only === kind ? " on" : ""}`,
          "aria-selected": String(only === kind), onclick: () => { only = kind; draw(last); } },
        t(word), n ? h("span", { class: "repairs-tab-n" }, String(n)) : null);
      }));
  }

  function draw(all) {
    last = all;
    const shown = all.filter((x) => only === "all" || kindOf(x) === only);
    const open = shown.filter((x) => x.status === "open");
    const old = shown.filter((x) => x.status !== "open");
    dot(all.filter((x) => x.status === "open").length);
    const none = () => h("p", { class: "muted repairs-none" }, icon("try"), " ", t("repairs.nothing_waiting"));
    peek.replaceChildren(
      tabs(all),
      open.length ? h("div", { class: "repair-list" }, ...open.map(waiting)) : none(),
      old.length ? h("p", { class: "muted small" }, t("repairs.answered_count", { a: old.length })) : null);
    body.replaceChildren(
      h("div", { class: "repairs-top" }, tabs(all)),
      h("section", {}, h("h2", {}, t("repairs.waiting", { a: open.length })),
        open.length ? h("div", { class: "repair-list" }, ...open.map(waiting)) : none()),
      old.length ? h("section", {}, h("h2", {}, t("repairs.answered")), h("div", { class: "repair-list" }, ...old.map(answered))) : null);
  }

  async function refresh() {
    const r = await api("GET", "/api/repairs").catch(() => null);
    if (r) draw(r.repairs);
  }

  return {
    open() {
      layer.hidden = false;
      refresh();
    },
    refresh,
    panel: peek,
  };
}
