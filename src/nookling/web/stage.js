// The page once signed in: the whole window is the house, with a few buttons over it, the chat in a window of
// its own at the bottom left (a round button on a phone; layout.md, 1), and round buttons down the right
// edge (a row along the bottom on a phone; layout.md, 2), each opening its panel (动态, 布置) or its
// page (记忆, 家人, 模型, 扩展, 设置).
// Everything that changes arrives through live.js.

import { furnitureWords, t } from "/static/i18n.js";
import { arranger } from "/static/arrange.js";
import { extensionsPage } from "/static/extensions.js";
import { feedPanel } from "/static/feed.js";
import { settingsPage } from "/static/settings.js";
import { HouseView } from "/static/house3d.js";
import { HomeClock } from "/static/homeclock.js";
import { clockPanel } from "/static/clock-settings.js";
import { memoryPanel } from "/static/memory.js";
import { drillPeek, familyPeek, foldPeek, memoryPeek } from "/static/peeks.js";
import { repairsPage } from "/static/repairs.js";
import { happeningsPage } from "/static/happenings.js";
import { modelPage } from "/static/models.js";
import { notesCard } from "/static/notes.js";
import { live } from "/static/live.js";
import { easel } from "/static/paintview.js";
import { icon } from "/static/icons.js";
import { api, h, hint, iconButton } from "/static/ui.js";

// The rooms every house starts with, as they are named until the owner renames them (catalog.SHARED_ROOMS).
const FIRST_NAMES = { living: "客厅", kitchen: "厨房", study: "书房", fun: "娱乐室", storage: "储物间" };

// The house as the page draws it, with the built-in furniture, and the rooms nobody has renamed, named in the
// owner's language.
function houseData(data) {
  furnitureWords(data.kinds);
  for (const r of data.rooms || []) {
    const owner = r.auto_name && (data.people || []).find((m) => m.id === r.owner);
    if (owner) r.name = t("room.bedroom", { a: owner.name });
    else if (FIRST_NAMES[r.id] === r.name) r.name = t(`room.${r.id}`);
  }
  return data;
}

const QUALITY = "nookling.quality";
const SKY = "nookling.sky"; // "follow" (the light follows the clock) or "day"
const SOUTH = "nookling.south"; // "1": the seasons of the southern hemisphere
const PANEL = "nookling.panel";
const CHAT = "nookling.chat"; // "open" or "folded"
const CHAT_BIG = "nookling.chat.big";
const PEEK_MS = 5000; // how long a new line shows beside the folded chat
const NARROW = matchMedia("(max-width: 760px)");

function remembered(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // a private window: just for now
  }
}

function remember(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* a private window: just for now */
  }
}

// talk: the chat panel. fam: the family page. settings(signOut): the kinds of settings. hooks: filled in here, for the chat to
// tell the house who said what and who is thinking.
export async function stage({ app, about, talk, fam, settings, plugins, hooks, signedOut }) {
  document.body.classList.add("house-page");
  app.className = "stage-page";
  const stageEl = h("div", { class: "house-stage" });
  const status = h("p", { class: "house-status muted" }, t("stage.bringing_the_home_out"));
  const phone = matchMedia("(pointer: coarse)").matches || NARROW.matches;
  let quality = remembered(QUALITY) || (phone ? "low" : "high");
  const view = new HouseView(stageEl, { quality });
  window.nookling = { view }; // for looking around from the browser console
  hooks.heard = (m) => {
    if (m.speaker === "owner") return;
    view.say(m.speaker, m.text);
    unheard(m);
  };
  hooks.thinks = (list) => {
    view.thinking(list.map((t) => t.id));
    pill.classList.toggle("thinking", list.length > 0);
    winThinking.textContent = list.length ? t("stage.a_thinking", { a: list.map((t) => t.name).join(t("list.sep")) }) : "";
  };

  // ---- the chat, in a window of its own (layout.md, 1) ----
  let chatOpen = remembered(CHAT) !== "folded";
  let reopenChat = false; // folded for arranging: comes back after, unless the owner opened it themselves
  let unread = 0;
  let peekTimer = null;
  const winThinking = h("span", { class: "chat-win-thinking muted small" });
  const bigBtn = h("button", { type: "button", class: "chat-win-btn", onclick: () => setBig(!win.classList.contains("big")) });
  const win = h("section", { class: "chat-win", "aria-label": t("stage.chat") },
    h("header", { class: "chat-win-head" }, h("strong", {}, t("stage.chat")), winThinking,
      bigBtn,
      h("button", { type: "button", class: "chat-win-btn", title: t("stage.fold"), "aria-label": t("stage.fold"), onclick: () => setChat(false) }, "–")),
    h("div", { class: "chat-win-body" }, talk.panel));
  const count = h("span", { class: "chat-pill-count", hidden: true });
  const peek = h("span", { class: "chat-pill-peek", hidden: true });
  const pill = h("button", { type: "button", class: "chat-pill", "aria-label": t("stage.open_the_chat"), onclick: () => { reopenChat = false; setChat(true); } },
    h("span", { class: "chat-pill-icon", "aria-hidden": "true" }, "💬"), h("span", { class: "chat-pill-name" }, t("stage.chat")), count, peek);

  function setBig(big) {
    win.classList.toggle("big", big);
    bigBtn.textContent = big ? "▭" : "▢";
    bigBtn.title = big ? t("stage.smaller") : t("stage.bigger");
    bigBtn.setAttribute("aria-label", bigBtn.title);
    remember(CHAT_BIG, big ? "1" : "");
    talk.showing();
  }

  function setChat(on, keep = true) { // keep: remembered for next time (not when arranging folds it for a while)
    chatOpen = on;
    if (keep) remember(CHAT, on ? "open" : "folded");
    win.hidden = !on;
    pill.hidden = on;
    if (on) {
      unread = 0;
      count.hidden = true;
      peek.hidden = true;
      pill.classList.remove("flash");
      if (NARROW.matches && open !== "closed") show("closed"); // on a phone, one at a time
      talk.showing();
    }
  }

  // A member said something while the chat is folded: the count goes up, the button flashes, the line peeks out.
  function unheard(m) {
    if (chatOpen) return;
    unread += 1;
    count.textContent = unread > 99 ? "99+" : String(unread);
    count.hidden = false;
    pill.classList.remove("flash");
    void pill.offsetWidth; // start the flashing over
    pill.classList.add("flash");
    if (!NARROW.matches) {
      const line = m.text || (m.image ? t("stage.picture") : "");
      peek.textContent = `${m.name}：${line.length > 28 ? `${line.slice(0, 28)}…` : line}`;
      peek.hidden = false;
      clearTimeout(peekTimer);
      peekTimer = setTimeout(() => { peek.hidden = true; }, PEEK_MS);
    }
  }

  // ---- over the house: who is home, floors, turning, quality ----
  const who = h("span", { class: "house-who" });
  const stopped = h("span", { class: "house-chip house-stopped", hidden: true });
  hooks.budget = (b) => {
    stopped.hidden = !b?.stopped;
    stopped.textContent = b?.stopped ? t("stage.background_paused_a", { a: b.stopped }) : "";
  };
  const floors = h("span", { class: "house-group" });
  const qualityBtn = h("button", { class: "house-chip", type: "button" });
  // The light follows the shared home clock. ?at=... is only a visual preview.
  const homeTime = new HomeClock();
  let previewTime = null;
  const clockLabel = h("button", {
    type: "button", class: "house-chip house-time", "aria-label": t("clock.adjust"),
    "aria-expanded": "false", "aria-controls": "house-clock", onclick: () => toggleClock(clockDock.hidden),
  });
  const quickTime = clockPanel({ compact: true, changed: value => hooks.clock?.(value), preview: local => {
    if (local) {
      remember(SKY, "follow");
      if (lookAt) {
        lookAt = null;
        const url = new URL(location.href);
        url.searchParams.delete("at");
        history.replaceState(history.state, "", url);
      }
    }
    previewTime = local ? new Date(local) : null;
    showTime();
    applySky();
  } });
  const clockDock = h("section", { id: "house-clock", class: "house-clock", hidden: true, "aria-label": t("clock.adjust") },
    h("div", { class: "house-clock-head" }, h("div", { class: "house-clock-title" }, icon("clock", 17), h("strong", {}, t("clock.title"))),
      h("button", { type: "button", "aria-label": t("clock.close"), onclick: () => { toggleClock(false); clockLabel.focus(); } }, "×")),
    quickTime.el);
  // A separate floating layer: its size never contributes to the house's camera inset.
  function positionClock() {
    if (clockDock.hidden) return;
    const anchor = clockLabel.getBoundingClientRect();
    const bottom = innerHeight - (NARROW.matches ? 74 : 12);
    clockDock.style.left = `${Math.max(12, Math.min(anchor.left, innerWidth - clockDock.offsetWidth - 12))}px`;
    clockDock.style.top = `${Math.max(12, Math.min(bar.getBoundingClientRect().bottom + 10, bottom - clockDock.offsetHeight))}px`;
  }
  function toggleClock(on) {
    clockDock.hidden = !on;
    clockLabel.setAttribute("aria-expanded", String(on));
    if (on) {
      positionClock();
      quickTime.refresh().catch(err => say(err.message, true));
    }
    if (!on) quickTime.flush();
  }
  const clockKey = e => {
    if (e.key === "Escape" && !clockDock.hidden) { toggleClock(false); clockLabel.focus(); }
  };
  document.addEventListener("keydown", clockKey);
  const showTime = () => {
    hooks.clockTick?.();
    quickTime.tick();
    clockLabel.textContent = `${t("clock.title")} · ${(previewTime || homeTime.date()).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}`;
    clockLabel.title = `${t("clock.adjust")} · ${t(homeTime.snapshot?.mode === "custom" ? "clock.custom" : "clock.system")}`;
  };
  let lookAt = new URLSearchParams(location.search).get("at");
  const skyBtn = h("button", { class: "house-chip", type: "button" });
  const southBtn = h("button", { class: "house-chip", type: "button" });
  const applySky = () => {
    const follow = previewTime !== null || remembered(SKY) !== "day", south = remembered(SOUTH) === "1";
    skyBtn.textContent = follow ? t("stage.sky_follow") : t("stage.sky_day");
    southBtn.textContent = south ? t("stage.south") : t("stage.north");
    view.setSky({ follow, south, scrubbing: previewTime !== null,
      now: () => previewTime || (lookAt ? new Date(lookAt) : homeTime.date()) });
  };
  hooks.clock = value => {
    if (!value) return;
    homeTime.set(value);
    quickTime.sync(value);
    hooks.clockShown?.(value);
    showTime();
    applySky();
  };
  const clockTimer = setInterval(showTime, 1000);
  const syncClock = async () => hooks.clock(await api("GET", "/api/clock").catch(() => null));
  const clockVisible = () => { if (!document.hidden) syncClock(); };
  document.addEventListener("visibilitychange", clockVisible);
  skyBtn.onclick = () => { remember(SKY, remembered(SKY) === "day" ? "follow" : "day"); applySky(); };
  southBtn.onclick = () => { remember(SOUTH, remembered(SOUTH) === "1" ? "0" : "1"); applySky(); };
  applySky();
  const showQuality = () => { qualityBtn.textContent = quality === "high" ? t("stage.quality_high") : t("stage.quality_low"); };
  qualityBtn.onclick = () => {
    quality = quality === "high" ? "low" : "high";
    remember(QUALITY, quality);
    view.setQuality(quality);
    showQuality();
  };
  showQuality();
  const bar = h("header", { class: "house-bar" },
    h("span", { class: "house-chip house-brand" }, t("stage.nook")), clockLabel, who, stopped, floors,
    h("span", { class: "house-group" },
      h("button", { class: "house-chip", type: "button", title: t("stage.turn_left"), "aria-label": t("stage.turn_left"), onclick: () => view.turn(-1) }, "⟲"),
      h("button", { class: "house-chip", type: "button", title: t("stage.turn_right"), "aria-label": t("stage.turn_right"), onclick: () => view.turn(1) }, "⟳"),
      h("button", { class: "house-chip", type: "button", title: t("stage.see_the_whole_home"), onclick: () => view.fit(view.azimuth()) }, t("stage.whole_home"))));
  const clockLayout = new ResizeObserver(positionClock);
  clockLayout.observe(bar);
  clockLayout.observe(clockDock);
  window.addEventListener("resize", positionClock);

  function showWho(people, where) {
    fam.whereabouts(where, data?.rooms);
    const home = people.filter((p) => p.at_home && where?.[p.id]?.pose !== "out");
    const away = people.filter((p) => !home.includes(p));
    who.replaceChildren(...(people.length
      ? [h("span", { class: "house-chip house-who-chip" },
        home.length ? t("stage.home_a", { a: home.map((p) => p.name).join(t("list.sep")) }) : t("stage.nobody_home"),
        away.length ? h("span", { class: "muted" }, t("stage.a_away", { a: away.map((p) => p.name).join(t("list.sep")) })) : null)]
      : []));
  }

  function floorButtons(list) {
    floors.replaceChildren(...(list.length < 2 ? [] : [...list].sort((a, b) => a.level - b.level).map((f) =>
      h("button", {
        type: "button", class: `house-chip${f.level === view.level ? " on" : ""}`,
        onclick: () => { view.setLevel(f.level); floorButtons(list); },
      }, f.name))));
  }

  // A short message over the house: what went wrong, or what was just done.
  const toast = h("p", { class: "house-toast", role: "status", hidden: true });
  let toastTimer = null;
  function say(text, bad = false) {
    toast.textContent = text;
    toast.classList.toggle("bad", bad);
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, bad ? 4000 : 2500);
  }

  // ---- the side panel ----
  async function move(path) {
    const data = await api("POST", path, {});
    await view.setPeople(data);
  }
  const arr = arranger({ view, data: () => view.data, say });
  view.onShow = () => arr.refresh();

  // A desk clicked in the house: the notes written there. 布置 has its own use for a click, and a drag is the camera.
  let noteCard = null, pressed = null;
  const dropNotes = () => { noteCard?.remove(); noteCard = null; };
  const canvas = view.renderer?.domElement;
  canvas?.addEventListener("pointerdown", (e) => { pressed = e.button === 0 ? { x: e.clientX, y: e.clientY } : null; });
  canvas?.addEventListener("pointerup", async (e) => {
    const from = pressed;
    pressed = null;
    if (!from || open === "arrange" || Math.hypot(e.clientX - from.x, e.clientY - from.y) > 6) return;
    const id = view.pieceAt(e);
    if (!id) return;
    try {
      const card = await notesCard(id, dropNotes);
      if (!card) return;
      dropNotes();
      noteCard = card;
      app.append(card);
    } catch (err) {
      say(err.message, true);
    }
  });

  // A thing's sign clicked (a plant): what it is and how it is, and what the owner can do to it (浇水).
  let card = null;
  const dropCard = () => { card?.remove(); card = null; };
  view.onThing = (thing, sign) => {
    dropCard();
    if (!thing) return;
    const at = sign.getBoundingClientRect();
    const acts = Object.entries(thing.acts || {}).map(([word, label]) => h("button", {
      type: "button",
      onclick: async () => {
        try {
          view.setThings((await api("POST", `/api/things/${thing.id}/${word}`)).things);
          say(t("stage.a_done", { a: label }));
        } catch (err) {
          say(err.message, true);
        }
        dropCard();
      },
    }, label));
    // On the page itself, not in the house: the house is under the chat window, and the card must not be.
    card = h("div", { class: "thing-card", style: `left:${at.left + at.width / 2}px;top:${at.top}px` },
      h("b", {}, `${thing.icon} ${thing.title || thing.name ? `《${thing.title || thing.name}》` : thing.kind}`),
      thing.picture ? h("img", { class: "thing-picture", src: thing.picture, alt: thing.title || "", onload: () => fit() }) : null, // what hangs in a frame
      h("p", {}, thing.say),
      acts.length ? h("div", { class: "row-buttons" }, acts) : null);
    document.body.append(card);
    // It sits over the sign; with a picture in it, it is tall, so near the top of the page it goes under the sign.
    const mine = card;
    function fit() {
      if (card !== mine) return;
      mine.style.top = `${at.top}px`;
      if (mine.getBoundingClientRect().top < 8) mine.style.top = `${at.bottom + mine.offsetHeight + 16}px`;
    }
    fit();
  };
  document.addEventListener("pointerdown", (e) => { if (card && !card.contains(e.target)) dropCard(); });
  arr.extra([
    h("details", { class: "shelf" }, h("summary", {}, t("stage.family_and_quality"), hint(t("stage.when_there_s_talk"))),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: () => move("/api/house/gather") }, t("stage.call_everyone_to_the")),
        h("button", { type: "button", onclick: () => move("/api/house/home") }, t("stage.everyone_to_their_rooms"))),
      h("div", { class: "row-buttons" }, qualityBtn, skyBtn, southBtn)),
  ]);
  // 模型管理: a page of its own over the house (models.md).
  const models = modelPage({ family: fam.list, refreshFamily: () => fam.refresh(), changed: () => reload() });
  document.addEventListener("open-models", (e) => models.open(e.detail?.tab || e.detail || "furniture", e.detail?.kind));
  // Another part of the page opens a panel: {key, part} (part: which of 扩展's parts).
  document.addEventListener("open-panel", (e) => {
    if (e.detail.key === "extensions") return ext.open(e.detail.part); // a page of its own (pages.md, 5)
    show(e.detail.key);
    if (e.detail.key === "arrange" && e.detail.piece) arr.pick(e.detail.piece);
  });
  arr.tools([iconButton("models", `${t("stage.models")}：${t("stage.what_furniture_is_for")}`, () => models.open("furniture"))]);
  const arrange = h("section", { class: "panel" }, arr.panel);
  const painting = easel(); // one of them painting with the 画笔, watched as she goes (lively.md, 129)
  const news = feedPanel({ family: fam.list, dot: (on) => tabButtons.find((b) => b.dataset.key === "feed")?.classList.toggle("dot-on", on) });
  const minds = memoryPanel({ family: fam.list });
  // A red dot on 布置 while wishes wait for an answer, and on 报修 while repairs and asks do.
  const markWishes = (n) => tabButtons.find((b) => b.dataset.key === "arrange")?.classList.toggle("dot-on", n > 0);
  const wishDot = async () => {
    const r = await api("GET", "/api/wishes").catch(() => null);
    if (r) markWishes(r.wishes.filter((w) => w.status === "open").length);
  };
  const markRepairs = (n) => tabButtons.find((b) => b.dataset.key === "repairs")?.classList.toggle("dot-on", n > 0);
  const fixes = repairsPage({ dot: markRepairs });
  // 事件: what happens in the home by itself (lively.md, 66); rain and snow are drawn over the house (67).
  const happ = happeningsPage({ sky: (kind) => view.setWeather(kind), cats: (list) => view.setCats(list) });
  const ext = extensionsPage(plugins);
  const setParts = settings(() => leave());
  const setPage = settingsPage(setParts);
  const memPeek = memoryPeek();
  const famPeek = familyPeek({ list: fam.list, refresh: () => fam.refresh(), interests: fam.interests, open: (id) => fam.open(id),
    add: () => fam.add() });
  const modelsMenu = foldPeek([
    { key: "furniture", icon: "arrange", label: t("models.tab.furniture"), cards: () => models.peek("furniture") },
    { key: "people", icon: "family", label: t("models.tab.people"), cards: () => models.peek("people") },
    { key: "actions", icon: "try", label: t("people.group.actions"), cards: () => models.peek("actions") },
  ]);
  const extMenu = foldPeek([
    { key: "plugins", icon: "extensions", label: t("ext.tab.plugins"), cards: () => ext.peek("plugins") },
    { key: "sources", icon: "plug", label: t("ext.tab.sources"), cards: () => ext.peek("sources") },
    { key: "overview", icon: "list", label: t("ext.tab.overview"), cards: () => ext.peek("overview") },
  ]);
  // 连接 and 阅读 fill a page of their own; the rest are read and changed right in the panel.
  const setMenu = drillPeek(setParts.map((p) => (p.fills ? { icon: p.icon, label: p.label, onclick: () => setPage.open(p.key) } : p)));
  // key, name, panel, what its ⓘ beside the name says, the page of its own that 展开 opens, what to do on opening
  const tabs = [
    ["feed", t("stage.feed"), news.panel, t("feed.what_the_family_did")],
    ["memory", t("stage.memory"), memPeek.panel, t("memory.what_the_family_remembers"), () => minds.open(), memPeek.shown],
    ["family", t("stage.family"), famPeek.panel, "", () => fam.open(), famPeek.shown],
    ["arrange", t("stage.arrange"), arrange, t("arrange.click_furniture_to_pick")],
    ["repairs", t("repairs.title"), fixes.panel, t("repairs.about"), () => fixes.open(), () => fixes.refresh()],
    ["happenings", t("happen.title"), happ.panel, t("happen.about"), () => happ.open(), () => happ.refresh()],
    ["models", t("stage.models"), modelsMenu.panel, "", () => models.open(modelsMenu.part() || "furniture"), modelsMenu.shown],
    ["extensions", t("stage.extensions"), extMenu.panel, "", () => ext.open(extMenu.part() || "plugins"), extMenu.shown],
    ["settings", t("stage.settings"), setMenu.panel, "", () => setPage.open(setMenu.part()?.key), setMenu.shown],
  ];
  const RAIL_WORD = { models: t("stage.models_2"), repairs: t("repairs.rail") }; // a shorter word under the button
  let open = remembered(PANEL) || "closed";
  if (open !== "closed" && !tabs.some(([k]) => k === open)) open = "closed"; // the chat was a tab once
  // The round buttons (layout.md, 2): one opens its panel, again closes it. Those with a page of their own open the
  // panel too, and 展开 in its head goes on to the page.
  const tabButtons = tabs.map(([key, label]) => h("button", {
    type: "button", class: "rail-btn", "data-key": key, title: label, "aria-label": label,
    onclick: () => show(open === key ? "closed" : key),
  }, icon(key, 22), h("span", { class: "rail-label" }, RAIL_WORD[key] || label)));
  const rail = h("nav", { class: "rail", "aria-label": t("stage.panels") }, ...tabButtons);
  const title = h("strong", { class: "side-title" });
  const body = h("div", { class: "side-body" });
  const closeBtn = h("button", { type: "button", class: "side-close", title: t("stage.fold_away"), "aria-label": t("stage.fold_away"), onclick: () => show("closed") }, "×");
  const expandBtn = h("button", { type: "button", class: "side-expand", title: t("stage.expand"), "aria-label": t("stage.expand"),
    onclick: () => tabs.find(([k]) => k === open)?.[4]?.() }, icon("expand", 16), h("span", {}, t("stage.expand")));
  const side = h("aside", { class: "side" }, h("div", { class: "side-head" }, title, expandBtn, closeBtn), body);

  function show(key) {
    open = key;
    remember(PANEL, key);
    if (key !== "closed") remember(PANEL + ".last", key);
    if (key !== "closed" && NARROW.matches && chatOpen) setChat(false); // on a phone, one at a time
    // Arranging, the house moves to the left, where the chat is: it folds until the arranging is done.
    if (key === "arrange" && chatOpen) {
      reopenChat = true;
      setChat(false, false);
    } else if (key !== "arrange" && reopenChat) {
      reopenChat = false;
      setChat(true);
    }
    side.classList.toggle("closed", key === "closed");
    for (const b of tabButtons) b.classList.toggle("on", b.dataset.key === key);
    const tab = tabs.find(([k]) => k === key);
    if (tab) {
      body.replaceChildren(tab[2]);
      title.replaceChildren(tab[1], tab[3] ? hint(tab[3]) : "");
      title.hidden = body.querySelector("h2")?.textContent === tab[1]; // the panel says it itself
      expandBtn.hidden = !tab[4];
      tab[5]?.();
    }
    arr.setActive(key === "arrange");
    news.setOpen(key === "feed");
    requestAnimationFrame(inset);
  }

  for (const word of ["page-closed", "peek-changed"]) document.addEventListener(word, () => tabs.find(([k]) => k === open)?.[5]?.());

  // The panels float over the house, which stays put; only 布置, where things in the house are picked, has the
  // house move aside for it (layout.md, 3).
  function inset() {
    const r = side.getBoundingClientRect(), top = bar.getBoundingClientRect().bottom;
    const aside = open === "arrange" && !side.classList.contains("closed");
    if (NARROW.matches) view.setInset({ bottom: aside ? Math.max(0, innerHeight - r.top) : rail.offsetHeight, top });
    else view.setInset({ right: aside ? innerWidth - r.left : 0, top: top / 2 });
  }
  new ResizeObserver(inset).observe(side);
  new ResizeObserver(inset).observe(rail);
  new ResizeObserver(inset).observe(bar);
  NARROW.addEventListener("change", () => show(open));

  app.replaceChildren(stageEl, bar, rail, side, win, pill, status, toast, clockDock, painting.box);
  setBig(remembered(CHAT_BIG) === "1");
  setChat(chatOpen && !(NARROW.matches && open !== "closed"));
  if (open === "arrange" && chatOpen) { // came back to arranging: the same as opening it
    reopenChat = true;
    setChat(false, false);
  }
  show(open);

  // ---- the house, then the news ----
  let data = houseData(await api("GET", "/api/house"));
  hooks.clock(data.clock);
  floorButtons(data.floors);
  showWho(data.people, data.where);
  await view.show(data);
  status.hidden = true;

  async function reload() {
    data = houseData(await api("GET", "/api/house"));
    hooks.clock(data.clock);
    floorButtons(data.floors);
    showWho(data.people, data.where);
    await view.show(data);
  }

  let asked = false;
  const feed = live({
    onHello: async (e) => {
      hooks.clock(e.clock);
      talk.hello(e.chat);
      hooks.budget(e.budget);
      if (e.feed) news.hello(e.feed);
      markWishes(e.wishes);
      markRepairs(e.repairs);
      happ.refresh(); // what is falling now, if anything
      if (e.revision !== data.revision) await reload();
      else { showWho(e.people, e.where); await view.setPeople(e); }
    },
    onEvent: async (e) => {
      if (e.type === "clock") hooks.clock(e.clock);
      else if (e.type === "people") { showWho(e.people, e.where); await view.setPeople(e); }
      else if (e.type === "house") await reload();
      else if (e.type === "say") view.say(e.member, e.text); // two talking in private: bubbles, not the chat
      else if (e.type === "doing") view.doing(e.member, e.text); // busy on her own: a quiet line over her head
      else if (e.type === "things") view.setThings(e.things); // a plant grew, or someone watered it
      else if (e.type === "left") { data.left = e.left; view.setLeft(e.left); arr.refresh(); } // a small thing put down or taken away
      else if (e.type === "carry") view.carry(e); // she picked a piece up in the storage room: it goes with her
      else if (e.type === "activity") { news.add(e.activity); view.done(e.activity.member); }
      else if (e.type === "painting") painting.show(e); // she is painting with the 画笔: her sheet in a corner
      else if (e.type === "wishes") { wishDot(); arr.refresh(); fixes.refresh(); }
      else if (e.type === "happenings") happ.refresh(); // something happened, or one of them went out to it
      else if (e.type === "memories") {
        if (minds.showing()) minds.refresh();
        if (open === "memory") memPeek.shown();
      }
      else talk.apply(e);
    },
    poll: async () => {
      let next = 3000;
      if (asked) next = await talk.poll();
      else talk.hello(await api("GET", "/api/chat")); // the first ask is the whole picture, as on connecting
      asked = true;
      const fresh = houseData(await api("GET", "/api/house"));
      hooks.clock(fresh.clock);
      if (fresh.revision !== data.revision) await reload();
      else { showWho(fresh.people, fresh.where); await view.setPeople(fresh); }
      return next;
    },
    signedOut: () => leave(true),
  });

  async function leave(already = false) {
    quickTime.dispose();
    clockLayout.disconnect();
    window.removeEventListener("resize", positionClock);
    clearInterval(clockTimer);
    document.removeEventListener("keydown", clockKey);
    document.removeEventListener("visibilitychange", clockVisible);
    feed.stop();
    view.dispose();
    document.body.classList.remove("house-page");
    if (!already) await api("POST", "/api/logout").catch(() => {});
    signedOut();
  }

  return { view, about };
}
