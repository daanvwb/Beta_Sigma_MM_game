// WebSocket connection to a lobby: hello handshake, auto-reconnect with
// backoff, and server clock sync (so every countdown shows the same time).

const PING_EVERY_MS = 10_000;

export const storage = {
  token: (code) => localStorage.getItem(`mm:${code}:token`),
  setToken: (code, token) => localStorage.setItem(`mm:${code}:token`, token),
  clearToken: (code) => localStorage.removeItem(`mm:${code}:token`),
  hostToken: (code) => localStorage.getItem(`mm:${code}:host`),
  setHostToken: (code, token) => localStorage.setItem(`mm:${code}:host`, token),
  name: () => localStorage.getItem("mm:name") || "",
  setName: (name) => localStorage.setItem("mm:name", name),
};

export class GameSocket {
  /**
   * @param {string} code lobby code
   * @param {{onMessage: (msg: object) => void, onStatus?: (status: string) => void}} handlers
   */
  constructor(code, { onMessage, onStatus = () => {} }) {
    this.code = code;
    this.onMessage = onMessage;
    this.onStatus = onStatus;
    this.ws = null;
    this.hello = null; // the hello message to (re)send on connect
    this.welcomed = false;
    this.stopped = false;
    this.retryMs = 500;
    this.offset = 0; // serverTime - localTime, in seconds
    this.bestRtt = Infinity;
    this.pingTimer = null;
  }

  /** Connect (or reconnect) and introduce ourselves with `hello`. */
  connect(hello) {
    this.hello = { type: "hello", ...hello };
    this.stopped = false;
    this._open();
  }

  /** Stop for good (kicked, lobby gone). */
  stop() {
    this.stopped = true;
    clearInterval(this.pingTimer);
    if (this.ws) this.ws.close();
  }

  send(msg) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
      return true;
    }
    return false;
  }

  /** Current server time in seconds (epoch). */
  serverNow() {
    return Date.now() / 1000 + this.offset;
  }

  _open() {
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
    }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/${encodeURIComponent(this.code)}`);
    this.ws = ws;
    this.welcomed = false;
    this.onStatus("connecting");

    ws.onopen = () => {
      ws.send(JSON.stringify(this.hello));
    };

    ws.onmessage = (event) => {
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch {
        return;
      }
      if (msg.type === "pong") {
        this._syncClock(msg);
        return;
      }
      if (msg.type === "welcome") {
        this.welcomed = true;
        this.retryMs = 500;
        if (this.bestRtt === Infinity) this.offset = msg.server_now - Date.now() / 1000;
        this.onStatus("online");
        // Only ping once we're in: a ping before the hello is accepted would be refused.
        this._ping();
        clearInterval(this.pingTimer);
        this.pingTimer = setInterval(() => this._ping(), PING_EVERY_MS);
      }
      if (msg.type === "kicked" || (msg.type === "error" && msg.fatal)) {
        this.stopped = true;
      }
      this.onMessage(msg);
    };

    ws.onclose = () => {
      clearInterval(this.pingTimer);
      if (this.stopped) {
        this.onStatus("closed");
        return;
      }
      this.onStatus("offline");
      setTimeout(() => {
        if (!this.stopped) this._open();
      }, this.retryMs);
      this.retryMs = Math.min(this.retryMs * 2, 5000);
    };
  }

  _ping() {
    this.send({ type: "ping", t: Date.now() / 1000 });
  }

  _syncClock(msg) {
    if (typeof msg.t !== "number") return;
    const now = Date.now() / 1000;
    const rtt = now - msg.t;
    // Keep the sample with the smallest round trip: it's the most accurate.
    if (rtt < this.bestRtt * 1.5) {
      this.bestRtt = Math.min(this.bestRtt, rtt);
      this.offset = msg.server_now + rtt / 2 - now;
    }
  }
}

// ---- small DOM helpers (always textContent, never innerHTML for user data) ----

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export const $ = (selector, root = document) => root.querySelector(selector);

export function formatClock(seconds) {
  const s = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function signed(value) {
  // value is a decimal string from the server, e.g. "-4.50" or "12"
  return value.startsWith("-") ? value.replace("-", "−") : value === "0" ? "0" : `+${value}`;
}

export function pnlClass(value) {
  if (value === null || value === undefined) return "";
  if (value.startsWith("-")) return "neg";
  return value === "0" ? "" : "pos";
}

export function questionText(q) {
  return q.unit ? `${q.text} (in ${q.unit})` : q.text;
}

let toastTimer = null;
export function toast(message, kind = "error") {
  let node = $("#toast");
  if (!node) {
    node = el("div", { id: "toast", role: "status", "aria-live": "polite" });
    document.body.append(node);
  }
  node.textContent = message;
  node.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 3000);
}
