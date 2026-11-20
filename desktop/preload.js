// What the pet page (web/pet.js) may ask of the shell, and nothing more.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("pet", {
  interactive: (yes) => ipcRenderer.send("interactive", Boolean(yes)),
  dragBy: (dx, dy) => ipcRenderer.send("drag", Number(dx) || 0, Number(dy) || 0),
  members: (list, current) => ipcRenderer.send("members", list, current),
  menu: () => ipcRenderer.send("menu"),
  login: () => ipcRenderer.send("login"),
  loggedIn: () => ipcRenderer.send("logged-in"),
  quit: () => ipcRenderer.send("quit"),
  onChoose: (fn) => ipcRenderer.on("choose", (_event, id) => fn(String(id))),
  onResetView: (fn) => ipcRenderer.on("reset-view", () => fn()),
});
