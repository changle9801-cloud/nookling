// 动态: what the family did on its own that is worth telling — notes, private chats, what they said in the chat,
// the budget running out. A note or a chat opens in place. New ones since the owner last looked come first,
// under 「你不在的时候」 when the owner has been away a while.

import { t } from "/static/i18n.js";
import { openNote } from "/static/notes.js";
import { icon } from "/static/icons.js";
import { memberFace } from "/static/thumbs.js";
import { api, h } from "/static/ui.js";
import { painted, replayDialog } from "/static/paintview.js";

const AWAY = 3600; // seconds away before new ones are 「你不在的时候」
const LAST_HERE = "nookling.lastHere";
const LONG = 56; // characters: more than this and a line is cut short until it is opened
// What was done, as a sign; the word for it in the hover. A plugin's own activities have the plugins' sign.
const ACTION_ICON = { note: "edit", read: "book", use: "try", look: "family", home: "arrange", propose: "hello", fetch: "arrange", report: "tidy", wish: "wish", chat: "hello", share: "hello", game: "happenings", stopped: "coin" };
const ACTION = { note: t("feed.note"), read: t("feed.reading"), use: t("feed.using_the_house"), look: t("feed.looking_around"), home: t("feed.her_room"), propose: t("feed.propose"), fetch: t("feed.fetch"), report: t("feed.report"), wish: t("feed.wish"), chat: t("feed.private_talk"), share: t("feed.in_the_chat"), desk: t("feed.desk"), rest: t("feed.rest"), stay: t("feed.stay"), stopped: t("feed.budget"), "": t("feed.deciding") };

function when(at) {
  const d = new Date(at * 1000);
  const time = d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? time : t("feed.a_b_c", { a: d.getMonth() + 1, b: d.getDate(), c: time });
}

function lastHere() {
  try {
    return Number(localStorage.getItem(LAST_HERE)) || 0;
  } catch {
    return 0;
  }
}

// dot(on): the tab's red dot. family(): the members, for their faces.
export function feedPanel({ dot, family }) {
  const list = h("div", { class: "feed" });
  const panel = h("section", { class: "panel" }, list);
  let items = [];
  let seen = 0;
  let open = false;
  const away = Date.now() / 1000 - lastHere() > AWAY && lastHere() > 0;
  // While the page is open the owner is here: remember when, for next time.
  const here = () => { try { localStorage.setItem(LAST_HERE, String(Math.floor(Date.now() / 1000))); } catch { /* fine */ } };
  setInterval(here, 60000);
  addEventListener("pagehide", here);

  // Why she did it, and the note or the talk itself.
  async function detail(item, box) {
    const [kind, id] = item.ref.split(":");
    if (item.reason) box.append(h("p", { class: "muted small" }, `「${item.reason}」`));
    try {
      if (kind === "note") {
        await openNote(id, box, (n) => {
          const sources = JSON.parse(n.sources || "[]");
          box.append(h("div", { class: "note-text" }, h("strong", {}, n.title),
            n.image && !item.image ? h("a", { href: `/api/images/${n.image}`, target: "_blank" }, h("img", { class: "note-image", src: `/api/images/${n.image}`, alt: n.title })) : null,
            h("p", {}, n.text),
            ...sources.map((s) => s.work ? helperSource(s) : h("p", { class: "small muted" }, t("feed.read"),
              h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title || s.url), t("feed.read_a", { a: s.read })))));
        });
      } else if (kind === "talk") {
        const talk = await api("GET", `/api/talks/${id}`);
        // A game at the table (lively.md, 96): the home's lines are quieter, and the board is drawn as it ended.
        box.append(h("div", { class: "talk" }, ...talk.messages.map((m) => m.kind === "board"
          ? h("pre", { class: "talk-board" }, m.text)
          : h("p", { class: m.member ? "" : "muted small" },
            h("span", { class: "who", style: `color:${m.color}` }, `${m.name}：`), m.text))));
      }
    } catch (err) {
      box.append(h("p", { class: "error small" }, err.message));
    }
  }

  // A helper's note (plug-points.md, 4): what it handed back, and the steps it took, opened when asked for.
  function helperSource(s) {
    const steps = h("div", { class: "helper-steps small" });
    return h("div", { class: "small muted" },
      h("a", { href: `/api/work/${s.work}`, target: "_blank" }, s.title), " · ",
      h("details", { class: "inline-details", ontoggle: async (e) => {
        if (!e.target.open || steps.childElementCount) return;
        try {
          const done = await api("GET", `/api/work/${s.steps}`);
          steps.append(...done.map((d) => h("div", {}, d.tool ? `${d.tool} ${JSON.stringify(d.args)} → ${d.got}`
            : d.said ? t("feed.it_said_a", { a: d.said }) : d.error ? t("feed.failed_a", { a: d.error }) : d.note || "")));
        } catch (err) { steps.append(h("span", { class: "bad" }, err.message)); }
      } }, h("summary", {}, t("feed.the_helper_s_steps")), steps));
  }

  function row(item) {
    const stay = (e) => e.stopPropagation(); // what is inside can be clicked and selected without closing it
    const box = h("div", { class: "feed-detail", onclick: stay });
    const words = item.summary || "";
    const opens = item.ref.startsWith("note:") || item.ref.startsWith("talk:") || item.reason || words.length > LONG;
    const member = family().find((m) => m.id === item.member);
    const did = item.label || ACTION[item.action] || "";
    const face = h("span", { class: "feed-face", style: `--who:${item.color}` },
      member ? memberFace(member) : icon(ACTION_ICON[item.action] || "feed", 18));
    const toggle = () => {
      const open = el.classList.toggle("open");
      box.replaceChildren();
      if (open) detail(item, box);
    };
    const el = h("div", { class: `feed-item${item.id > seen ? " new" : ""}${opens ? " opens" : ""}`, onclick: opens ? toggle : null },
      face,
      h("div", { class: "item-main" },
        h("div", { class: "feed-who" },
          item.action === "stopped" ? null : h("strong", {}, item.name),
          h("span", { class: "feed-kind", title: did, "aria-label": did }, icon(ACTION_ICON[item.action] || "extensions", 14)),
          h("span", { class: "muted small" }, when(item.at))),
        h("div", { class: `feed-words${item.action === "stopped" ? " muted" : ""}` }, words),
        item.image ? h("a", { href: `/api/images/${item.image}`, target: "_blank", onclick: stay },
          h("img", { class: "feed-image", src: `/api/images/${item.image}`, alt: item.summary, loading: "lazy" })) : null,
        painted(item.image) ? h("button", { type: "button", class: "link small", onclick: (e) => { stay(e); replayDialog(item.image); } }, t("paint.watch")) : null,
        box,
        member ? saw(item, stay) : null),
      opens ? h("span", { class: "feed-more", "aria-hidden": "true" }, icon("more", 16)) : null);
    return el;
  }

  // 「看到了」: she hears that the owner saw it, the next time she stops to think (seen.py).
  function saw(item, stay) {
    const button = h("button", { type: "button", class: "feed-saw small", disabled: Boolean(item.owner_saw),
      title: t("feed.saw_hint"), onclick: async (e) => {
        stay(e);
        try {
          item.owner_saw = (await api("POST", `/api/feed/${item.id}/saw`)).owner_saw;
          button.disabled = true;
          button.textContent = t("feed.saw_done");
        } catch (err) { button.title = err.message; }
      } }, item.owner_saw ? t("feed.saw_done") : t("feed.saw"));
    return h("div", { class: "feed-saw-row" }, button);
  }

  function render() {
    const fresh = items.filter((i) => i.id > seen), older = items.filter((i) => i.id <= seen);
    list.replaceChildren(
      ...(fresh.length ? [h("h3", { class: "feed-head" }, away ? t("feed.while_you_were_away", { a: fresh.length }) : t("feed.new_a", { a: fresh.length })), ...fresh.map(row)] : []),
      ...(older.length && fresh.length ? [h("h3", { class: "feed-head muted" }, t("feed.earlier"))] : []),
      ...older.map(row),
      ...(items.length ? [] : [h("p", { class: "muted" }, t("feed.nothing_new_lately"))]));
    dot(!open && fresh.length > 0);
  }

  async function markSeen() {
    const latest = items[0]?.id || 0;
    if (latest > seen) {
      await api("POST", "/api/feed/seen", { id: latest }).catch(() => {});
    }
  }

  return {
    panel,
    // The whole list (on connecting).
    hello(feed) {
      items = feed.items;
      seen = feed.seen;
      render();
    },
    // One finished activity, pushed as it happened.
    add(activity) {
      const shown = ["note", "read", "use", "look", "chat", "share", "desk", "home", "propose", "fetch", "report", "wish", "stopped"].includes(activity.action) || activity.label; // a plugin's too
      if (!shown || !["done", "stopped"].includes(activity.status)) return;
      items = [activity, ...items.filter((i) => i.id !== activity.id)].slice(0, 60);
      render();
      if (open) markSeen();
    },
    setOpen(on) {
      open = on;
      if (on) markSeen(); // seen now; they stay marked new until the owner looks away
      dot(!on && items.some((i) => i.id > seen));
      if (!on) { seen = Math.max(seen, items[0]?.id || 0); render(); }
    },
  };
}

// 活动记录 (in 设置): everything the family did on its own, including what didn't happen and why.
export function activityLog() {
  const el = h("div", { class: "table-wrap" });
  const STATUS = { done: t("feed.done"), rest: t("feed.rested"), failed: t("feed.didn_t_happen"), stopped: t("feed.stopped"), doing: t("feed.doing_it") };
  async function refresh() {
    const r = await api("GET", "/api/activities?limit=100");
    el.replaceChildren(r.activities.length ? h("table", {},
      h("thead", {}, h("tr", {}, ...[t("feed.time"), t("feed.who"), t("feed.what"), t("feed.result"), t("feed.why_reason"), t("feed.cost")].map((t) => h("th", {}, t)))),
      h("tbody", {}, ...r.activities.map((a) => h("tr", { class: a.status === "failed" ? "failed" : "" },
        h("td", {}, when(a.at)), h("td", {}, a.name), h("td", {}, ACTION[a.action] ?? a.label ?? a.action),
        h("td", {}, STATUS[a.status] || a.status, a.summary ? h("span", { class: "muted" }, ` · ${a.summary}`) : null),
        h("td", { class: "small" }, [a.trigger, a.reason].filter(Boolean).join(" · ")),
        h("td", { class: "num" }, a.cost ? a.cost.toFixed(4) : "—")))))
      : h("p", { class: "muted" }, t("feed.nothing_yet_what_the")));
  }

  return { el, refresh };
}
