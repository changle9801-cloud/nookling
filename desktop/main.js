// The desktop shell for the small one in the corner of the screen (lively.md, 117): a see-through window with no
// frame, above the others, in the bottom right. What is in it is the home's own page (/static/pet.html); this only
// holds it: lets clicks through where she is not, moves with her when she is dragged, and has the menu (who to
// show, the home, quit) on a right click and in the tray.
//
//   npm install          once, in this folder
//   npm start            the home at http://127.0.0.1:8790
//   npm start -- --home=http://192.168.1.5:8790     another
//
// Or from the home itself: 设置 → 桌面小人 (lively.md, 119). The home starts this with --member (whom to show) and
// the session to start signed in with in NOOKLING_PET_COOKIE, and closes it by telling the page.
//
// Once a minute the page is told how many seconds the computer has been left alone (no key, no mouse), and tells
// the home: that is how the family knows the owner is at the computer (lively.md, 127). Only that number; and only
// while she is out, not hidden. 先别打扰 in the menu: nobody comes to find the owner for a while.

const { app, BrowserWindow, Menu, Tray, ipcMain, powerMonitor, screen, session, shell } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const arg = process.argv.find((a) => a.startsWith("--home="));
const HOME = (arg ? arg.slice(7) : process.env.NOOKLING_URL || "http://127.0.0.1:8790").replace(/\/+$/, "");
const MEMBER = "--member=";
const asked = (process.argv.find((a) => a.startsWith(MEMBER)) || "").slice(MEMBER.length);
const handed = process.env.NOOKLING_PET_COOKIE || ""; // name=value: a session the home made for this
delete process.env.NOOKLING_PET_COOKIE;
const KEPT = 400 * 86400; // seconds the handed session's cookie is kept (the home drops sessions long unused itself)
const WIDE = 240, HIGH = 330;
const GAP = 16; // px from the right edge of the screen
const RETRY = 5000; // ms: the home not up yet, try again
const IDLE_EVERY = 60 * 1000; // ms between telling the home how long the computer has been left alone

let pet = null, login = null, tray = null, people = [], current = "";

function savedPath() {
  return path.join(app.getPath("userData"), "pet.json");
}

function saved() {
  try {
    return JSON.parse(fs.readFileSync(savedPath(), "utf8"));
  } catch {
    return {};
  }
}

function save(more) {
  try {
    fs.writeFileSync(savedPath(), JSON.stringify({ ...saved(), ...more }));
  } catch {
    // not remembered; nothing else is lost
  }
}

// Where she stood last time, if that is still on a screen; else the bottom right of the main one.
function spot() {
  const s = saved(), area = screen.getPrimaryDisplay().workArea;
  if (Number.isFinite(s.x) && Number.isFinite(s.y)) {
    const on = screen.getDisplayMatching({ x: s.x, y: s.y, width: WIDE, height: HIGH }).workArea;
    const inside = s.x > on.x - WIDE / 2 && s.x < on.x + on.width - WIDE / 2 && s.y > on.y - HIGH / 2 && s.y < on.y + on.height - HIGH / 2;
    if (inside) return { x: s.x, y: s.y };
  }
  return { x: area.x + area.width - WIDE - GAP, y: area.y + area.height - HIGH };
}

function ours(url) {
  return url === HOME || url.startsWith(`${HOME}/`);
}

// Signed in already, when the home started this: its session goes into this window's cookies.
async function signIn() {
  const at = handed.indexOf("=");
  if (at < 1) return;
  await session.defaultSession.cookies.set({
    url: HOME, name: handed.slice(0, at), value: handed.slice(at + 1), httpOnly: true, sameSite: "lax",
    expirationDate: Date.now() / 1000 + KEPT,
  }).catch(() => {});
}

async function openPet() {
  await signIn();
  const { x, y } = spot(), s = saved();
  current = asked || s.member || "";
  pet = new BrowserWindow({
    x, y, width: WIDE, height: HIGH,
    frame: false, transparent: true, backgroundColor: "#00000000", hasShadow: false,
    resizable: false, maximizable: false, fullscreenable: false, skipTaskbar: true,
    alwaysOnTop: s.onTop !== false,
    title: "小窝",
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  pet.setMinimumSize(WIDE, HIGH); // never any bigger or smaller, however it is moved
  pet.setMaximumSize(WIDE, HIGH);
  pet.setIgnoreMouseEvents(true, { forward: true }); // the page says when the mouse is over her
  pet.webContents.on("will-navigate", (e, url) => { if (!ours(url)) e.preventDefault(); });
  pet.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  pet.webContents.on("did-fail-load", (_e, _code, _desc, url, main) => {
    if (main) setTimeout(() => pet && !pet.isDestroyed() && pet.loadURL(url), RETRY);
  });
  pet.on("moved", () => {
    const [px, py] = pet.getPosition();
    save({ x: px, y: py });
  });
  pet.on("show", dressTray);
  pet.on("hide", dressTray);
  pet.on("closed", () => { pet = null; });
  pet.webContents.on("did-finish-load", tellIdle);
  pet.loadURL(`${HOME}/static/pet.html${current ? `?member=${encodeURIComponent(current)}` : ""}`);
}

// How long the computer has been left alone, for the home (lively.md, 127): only while she is out.
function tellIdle() {
  if (pet && !pet.isDestroyed() && pet.isVisible()) pet.webContents.send("idle", powerMonitor.getSystemIdleTime());
}

function openLogin() {
  if (login && !login.isDestroyed()) { login.focus(); return; }
  login = new BrowserWindow({ width: 1100, height: 760, title: "登录小窝", autoHideMenuBar: true });
  login.webContents.on("will-navigate", (e, url) => { if (!ours(url)) e.preventDefault(); });
  login.on("closed", () => { login = null; });
  login.loadURL(`${HOME}/`);
}

function choose(id) {
  current = id;
  save({ member: id });
  pet?.webContents.send("choose", id);
  dressTray();
}

function menu() {
  const top = pet ? pet.isAlwaysOnTop() : true;
  return Menu.buildFromTemplate([
    ...people.map((p) => ({ label: p.name, type: "radio", checked: p.id === current, click: () => choose(p.id) })),
    ...(people.length ? [{ type: "separator" }] : []),
    { label: pet?.isVisible() ? "藏起来" : "出来", click: () => (pet?.isVisible() ? pet.hide() : pet?.showInactive()) },
    { label: "视角复位", click: () => pet?.webContents.send("reset-view") },
    {
      label: "先别打扰",
      submenu: [
        { label: "一小时", click: () => pet?.webContents.send("quiet", 60) },
        { label: "到明天早上", click: () => pet?.webContents.send("quiet", "day") },
        { label: "可以来找我了", click: () => pet?.webContents.send("quiet", 0) },
      ],
    },
    { label: "一直在最上面", type: "checkbox", checked: top, click: (item) => { pet?.setAlwaysOnTop(item.checked); save({ onTop: item.checked }); } },
    {
      label: "回到右下角",
      click: () => {
        save({ x: null, y: null });
        const { x, y } = spot();
        moveTo(x, y);
      },
    },
    { label: "打开小窝", click: () => shell.openExternal(`${HOME}/`) },
    { type: "separator" },
    { label: "退出", click: () => app.quit() },
  ]);
}

function dressTray() {
  if (!tray) return;
  const who = people.find((p) => p.id === current);
  tray.setToolTip(who ? `小窝 · ${who.name}` : "小窝");
  tray.setContextMenu(menu());
}

const from = (e) => pet && !pet.isDestroyed() && e.sender === pet.webContents;

ipcMain.on("interactive", (e, yes) => { if (from(e)) pet.setIgnoreMouseEvents(!yes, { forward: true }); });
// Moved with its size given each time: on a screen scaled above 100 %, Windows grew a window a little with every
// setPosition, and held down and dragged she slowly got bigger (lively.md, 120).
function moveTo(x, y) {
  pet?.setBounds({ x: Math.round(x), y: Math.round(y), width: WIDE, height: HIGH });
}

ipcMain.on("drag", (e, dx, dy) => {
  if (!from(e)) return;
  const [x, y] = pet.getPosition();
  moveTo(x + dx, y + dy);
});
ipcMain.on("members", (e, list, chosen) => {
  if (!from(e)) return;
  people = (Array.isArray(list) ? list : []).slice(0, 30).map((p) => ({ id: String(p?.id || ""), name: String(p?.name || "") }));
  current = String(chosen || "");
  save({ member: current });
  dressTray();
});
ipcMain.on("menu", (e) => { if (from(e)) menu().popup({ window: pet }); });
ipcMain.on("login", (e) => { if (from(e)) openLogin(); });
ipcMain.on("logged-in", (e) => { if (from(e)) login?.close(); });
ipcMain.on("quit", (e) => { if (from(e)) app.quit(); }); // turned off in 设置
ipcMain.on("front", (e) => { if (from(e) && pet.isVisible()) pet.moveTop(); }); // she came to find the owner

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", (_e, argv) => { // started again (from the home, say): the one running shows, as asked
    const who = (argv.find((a) => a.startsWith(MEMBER)) || "").slice(MEMBER.length);
    if (who) choose(who);
    pet?.showInactive();
  });
  app.on("window-all-closed", () => {}); // the login window closing leaves her; only 退出 quits
  app.whenReady().then(() => {
    tray = new Tray(path.join(__dirname, "icon.png"));
    tray.on("click", () => (pet?.isVisible() ? pet.hide() : pet?.showInactive()));
    dressTray();
    openPet();
    setInterval(tellIdle, IDLE_EVERY);
  });
}
