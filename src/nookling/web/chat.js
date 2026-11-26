// The family chat: the main stage. News arrives from live.js (pushed over a WebSocket, or asked for every few
// seconds when that can't connect); this shows it, and sends what the owner says.

import { t } from "/static/i18n.js";
import { api, h } from "/static/ui.js";
import { painted, replayDialog } from "/static/paintview.js";

function clock(at) {
  return new Date(at * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

// family(): the members as last loaded, for colours and @ chips. heard(message) and thinks(list): told of each
// new message and of who is thinking, for the house to show (bubbles over heads).
export function chat({ family, heard = () => {}, thinks = () => {} }) {
  const log = h("div", { class: "chat-log", role: "log", "aria-live": "polite" });
  // Whether the newest message is in view: it starts so, and stays so unless the owner scrolls up to read.
  // Kept while the chat is not on screen (it has no height then), so showing it again goes to the newest.
  let stick = true;
  const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  const toBottom = () => {
    log.scrollTop = log.scrollHeight;
    stick = true;
  };
  log.addEventListener("scroll", () => { if (log.clientHeight) stick = nearBottom(); });
  log.addEventListener("load", () => { if (stick) toBottom(); }, true); // a sticker or picture came in late
  const status = h("div", { class: "chat-status muted small" });
  const chips = h("div", { class: "chips" });
  const input = h("textarea", { rows: 2, maxlength: 2000, placeholder: t("chat.say_something_to_the") });
  const send = h("button", { class: "primary", type: "submit" }, t("chat.send"));
  const error = h("p", { class: "error", role: "alert" });
  const why = h("div", { class: "why" });
  const shown = new Set();
  const noticed = new Set();
  const marks = new Map(); // message id -> 1 (多聊) or -1 (少聊), and its element
  let lastId = 0;

  const colorOf = (id) => family().find((m) => m.id === id)?.color || "var(--muted)";

  // 多聊这个 / 少聊这个 on a member's message: what topic (may be left empty), then it is kept as the owner's liking.
  function tools(m, el) {
    const mark = h("span", { class: "mark small" });
    const box = h("div", { class: "msg-tools" });
    const show = (stance) => {
      mark.textContent = stance ? (stance > 0 ? t("chat.you_d_like_more") : t("chat.you_d_like_less")) : "";
      el.classList.toggle("marked", !!stance);
    };
    const ask = (stance) => {
      const topic = h("input", { type: "text", maxlength: 40, placeholder: t("chat.what_topic_is_it") });
      const done = async () => {
        try {
          await api("POST", `/api/chat/${m.id}/interest`, { stance, topic: topic.value });
          show(stance);
          box.replaceChildren(...buttons());
          box.classList.remove("asking");
          el.classList.remove("tools-on");
        } catch (err) { alert(err.message); }
      };
      topic.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); done(); } });
      box.replaceChildren(h("span", { class: "small" }, stance > 0 ? t("chat.more") : t("chat.less")), topic,
        h("button", { type: "button", class: "primary", onclick: done }, t("chat.remember")),
        h("button", { type: "button", onclick: () => { box.replaceChildren(...buttons()); box.classList.remove("asking"); } }, t("chat.never_mind")));
      box.classList.add("asking");
      topic.focus();
    };
    const buttons = () => [
      h("button", { type: "button", title: t("chat.more_of_this_kind"), onclick: () => ask(1) }, t("chat.more_of_this")),
      h("button", { type: "button", title: t("chat.don_t_bring_this"), onclick: () => ask(-1) }, t("chat.less_of_this")),
    ];
    box.replaceChildren(...buttons());
    marks.set(m.id, show);
    // On a phone there is no hovering: a long press shows the buttons.
    let press = null;
    el.addEventListener("touchstart", () => { press = setTimeout(() => el.classList.add("tools-on"), 500); }, { passive: true });
    for (const end of ["touchend", "touchmove", "touchcancel"]) el.addEventListener(end, () => clearTimeout(press), { passive: true });
    return [mark, box];
  }

  // A picture someone sent, one a member drew (which the owner can keep as a sticker), or one of the family's
  // stickers (shown small, its [表情:名字] as its title).
  function picture(m) {
    if (!m.image) return null;
    const src = `/api/images/${m.image}`;
    if (m.image.startsWith("st-")) {
      return m.image.match(/\.(webm|mp4)$/) ? h("video", { class: "msg-sticker", src, muted: true, loop: true, autoplay: true, title: m.text })
        : m.image.endsWith(".tgs") ? h("span", { class: "muted small" }, m.text)
          : h("img", { class: "msg-sticker", src, alt: m.text, title: m.text, loading: "lazy" });
    }
    const shown = h("a", { href: src, target: "_blank" }, h("img", { class: "msg-image", src, alt: t("chat.picture"), loading: "lazy" }));
    if (!m.image.startsWith("dr-")) return shown;
    const keep = h("button", { type: "button", class: "link small", onclick: async () => {
      try {
        const s = await api("POST", "/api/drawings/sticker", { file: m.image });
        keep.replaceWith(h("span", { class: "muted small" }, t("chat.in_the_stickers_a", { a: s.label })));
      } catch (err) { keep.textContent = err.message; }
    } }, t("chat.keep_as_a_sticker"));
    // One she painted with the 画笔 (lively.md, 129): watch it painted again, stroke by stroke.
    const watch = painted(m.image) ? h("button", { type: "button", class: "link small", onclick: () => replayDialog(m.image) }, t("paint.watch")) : null;
    return h("div", { class: "msg-drawing" }, shown, watch, keep);
  }

  function bubble(m) {
    const mine = m.speaker === "owner";
    const sticker = (m.image || "").startsWith("st-") && /^\[(表情|发了表情)[:：]/.test(m.text);
    const el = h("div", { class: mine ? "msg mine" : "msg" },
      mine ? null : h("span", { class: "who", style: `color:${colorOf(m.speaker)}` }, m.name),
      picture(m),
      sticker ? null : h("span", { class: "text" }, m.text),
      h("span", { class: "when" }, m.via === "telegram" ? t("chat.said_in_telegram_a", { a: clock(m.at) })
        : m.via === "desk" ? t("chat.said_on_desk_a", { a: clock(m.at) }) : clock(m.at))); // lively.md, 127
    if (!mine) el.append(...tools(m, el));
    return el;
  }

  function rate(rated = {}) {
    for (const [id, stance] of Object.entries(rated)) marks.get(Number(id))?.(stance);
  }

  function add(messages, fresh = true) {
    const atBottom = log.clientHeight ? nearBottom() : stick;
    for (const m of messages) {
      if (shown.has(m.id)) continue;
      shown.add(m.id);
      log.querySelector(".hint")?.remove();
      log.append(bubble(m));
      lastId = Math.max(lastId, m.id);
      if (fresh) heard(m);
    }
    if (atBottom || messages.some((m) => m.speaker === "owner")) toBottom();
  }

  // The chat came on screen: to the newest, unless the owner had scrolled up.
  function showing() {
    requestAnimationFrame(() => { if (stick) toBottom(); });
  }

  function notices(list, show = true) {
    for (const n of list) {
      const key = `${n.at}|${n.text}`;
      if (noticed.has(key)) continue;
      noticed.add(key);
      // Sleeping is routine; keep the chat quiet while she rests.
      if (/^她在睡觉，.+先不回了。$/.test(n.text)) continue;
      if (show) log.append(h("div", { class: "notice" }, n.text));
    }
  }

  function thinking(list) {
    status.textContent = list.length ? t("chat.a_thinking", { a: list.map((t) => t.name).join(t("list.sep")) }) : "";
    thinks(list);
  }

  function emptyHint() {
    if (!shown.size && !log.querySelector(".hint")) {
      log.append(h("p", { class: "hint muted small" }, family().length
        ? t("chat.nobody_has_spoken_yet")
        : t("chat.nobody_lives_here_yet")));
    }
  }

  // The whole picture (on connecting, and again after a break): what was already said is not news.
  function hello(view) {
    const first = !shown.size;
    add(view.messages, !first);
    rate(view.rated);
    notices(view.notices, !first);
    thinking(view.thinking);
    emptyHint();
    if (first) toBottom();
  }

  // One change, pushed as it happened.
  function apply(event) {
    if (event.type === "message") add([event.message]);
    else if (event.type === "thinking") thinking(event.thinking);
    else if (event.type === "notice") notices([event.notice]);
  }

  // Asking instead of being told, while the WebSocket can't connect. Returns how soon to ask again.
  async function poll() {
    const r = await api("GET", `/api/chat?after=${lastId}`);
    add(r.messages);
    rate(r.rated);
    notices(r.notices);
    thinking(r.thinking);
    return r.thinking.length ? 1000 : 3000;
  }

  async function say() {
    const text = input.value.trim();
    if (!text) return;
    send.disabled = true;
    error.textContent = "";
    try {
      log.querySelector(".hint")?.remove();
      add([await api("POST", "/api/chat", { text })]);
      input.value = "";
    } catch (err) {
      error.textContent = err.message;
    } finally {
      send.disabled = false;
      input.focus();
    }
  }

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      say();
    }
  });

  function refreshChips() {
    chips.replaceChildren(...family().filter((m) => m.at_home).map((m) => h("button", {
      type: "button",
      class: "chip",
      style: `border-color:${m.color}`,
      title: m.connection ? t("chat.call_a", { a: m.name }) : t("chat.a_has_no_model", { a: m.name }),
      onclick: () => {
        input.value = `${input.value.replace(/\s*$/, "")}${input.value.trim() ? " " : ""}@${m.name} `;
        input.focus();
      },
    }, `@${m.name}`)));
  }

  async function explain(open) {
    if (!open) return;
    const r = await api("GET", "/api/chat/why");
    why.replaceChildren(...(r.messages.length ? r.messages.map((g) => h("div", { class: "why-group" },
      h("strong", { class: "small" }, g.for),
      h("ul", {}, ...g.steps.map((s) => h("li", { class: "small" },
        `${s.what} · ${s.who}`, s.why ? h("span", { class: "muted" }, ` —— ${s.why}`) : null,
        s.roll != null ? h("span", { class: "muted" }, t("chat.rolled_a_b", { a: s.roll, b: s.hit ? t("chat.wants_to") : t("chat.doesnt_want_to") })) : null)))))
      : [h("p", { class: "muted small" }, t("chat.nobody_has_spoken_since"))]));
  }


  const details = h("details", { class: "why-box", ontoggle: (e) => explain(e.target.open) },
    h("summary", { class: "small" }, t("chat.who_wanted_to_speak")), why);
  const panel = h("section", { class: "panel chat" },
    h("p", { class: "muted small" }, t("chat.everyone_is_here_who")),
    log, status,
    h("form", { class: "chat-form", onsubmit: (e) => { e.preventDefault(); say(); } }, input, send),
    chips, error, details);

  return { panel, hello, apply, poll, refreshChips, showing };
}
