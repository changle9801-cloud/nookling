// What changes at home, as it happens: a WebSocket that the server pushes news down. On every (re)connect the
// server first sends the whole picture ("hello"), so nothing missed while away is lost. When the WebSocket
// can't connect at all (a proxy that won't pass it, say), the page asks every few seconds instead, and keeps
// trying the WebSocket now and then.

const TRIES_BEFORE_ASKING = 3;

// onHello(picture), onEvent(event): what to do with news. poll(): ask once, returning ms until the next ask.
// signedOut(): the session ended.
export function live({ onHello, onEvent, poll, signedOut }) {
  let socket = null;
  let failures = 0;
  let asking = null;
  let stopped = false;
  let retry = null;
  const state = { mode: "connecting" };

  function connect() {
    if (stopped) return;
    const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`;
    let opened = false;
    socket = new WebSocket(url);
    socket.onopen = () => {
      opened = true;
      failures = 0;
      state.mode = "live";
      stopAsking();
    };
    socket.onmessage = (e) => {
      const event = JSON.parse(e.data);
      if (event.type === "hello") onHello(event);
      else if (event.type === "resync") { socket.close(); } // too far behind: start over
      else onEvent(event);
    };
    socket.onclose = (e) => {
      socket = null;
      if (stopped) return;
      if (e.code === 4401) { stopped = true; signedOut(); return; }
      failures = opened ? 1 : failures + 1;
      if (failures >= TRIES_BEFORE_ASKING) startAsking();
      const wait = asking ? 30000 : Math.min(10000, 500 * 2 ** failures);
      retry = setTimeout(connect, wait);
    };
  }

  async function ask() {
    if (!asking || stopped) return;
    let next = 5000;
    try {
      next = await poll();
    } catch (err) {
      if (err.status === 401) { stop(); signedOut(); return; }
    }
    if (asking) asking = setTimeout(ask, next);
  }

  function startAsking() {
    if (asking) return;
    state.mode = "asking";
    asking = setTimeout(ask, 0);
  }

  function stopAsking() {
    clearTimeout(asking);
    asking = null;
  }

  function stop() {
    stopped = true;
    stopAsking();
    clearTimeout(retry);
    socket?.close();
  }

  connect();
  return { stop, state };
}
