// Helpers shared by all pages: DOM building, number formatting, the API,
// the saved session and a WebSocket that reconnects by itself.

export const $ = (selector, root = document) => root.querySelector(selector);

// Build an element. Strings become text nodes (never HTML), so player names
// and custom questions can't inject markup.
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function setText(node, text) {
  const value = text ?? "";
  if (node.textContent !== String(value)) node.textContent = value;
}

// Replace a container's children only when the content actually changed,
// so lists don't flicker and buttons keep working between updates.
export function renderInto(node, key, build) {
  if (node.dataset.key === key) return;
  node.dataset.key = key;
  node.replaceChildren(...[build()].flat().filter((child) => child !== null && child !== undefined && child !== false));
}

// ------------------------------------------------------------- formatting

const priceFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const answerFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 });

export const fmt = (n) => (n === null || n === undefined ? "–" : priceFormat.format(n));
export const fmtAnswer = (n) => (n === null || n === undefined ? "–" : answerFormat.format(n));
export const fmtSigned = (n) => (n > 0 ? "+" : n < 0 ? "−" : "") + priceFormat.format(Math.abs(n));
export const fmtPosition = (n) => (n > 0 ? "+" + n : n < 0 ? "−" + Math.abs(n) : "0");

export function fmtTime(seconds) {
  if (seconds === null || seconds === undefined) return "";
  const s = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

export const ordinal = (n) => {
  const suffix = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th";
  return n + suffix;
};

// ----------------------------------------------------------------- timers

// A countdown the server sets with "seconds left"; the page interpolates.
export class Countdown {
  constructor() { this.deadline = null; this.frozen = null; }
  set(secondsLeft, paused) {
    if (secondsLeft === null || secondsLeft === undefined) { this.deadline = null; this.frozen = null; return; }
    this.frozen = paused ? secondsLeft : null;
    this.deadline = performance.now() + secondsLeft * 1000;
  }
  get left() {
    if (this.frozen !== null) return this.frozen;
    if (this.deadline === null) return null;
    return Math.max(0, (this.deadline - performance.now()) / 1000);
  }
}

// --------------------------------------------------------------- session

const KEY = (pin) => `mmgame:${pin}`;
export const session = {
  get: (pin) => { try { return JSON.parse(localStorage.getItem(KEY(pin))); } catch { return null; } },
  set: (pin, data) => localStorage.setItem(KEY(pin), JSON.stringify(data)),
  clear: (pin) => localStorage.removeItem(KEY(pin)),
};

export const params = new URLSearchParams(location.search);

// -------------------------------------------------------------------- API

export async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  let data = {};
  try { data = await response.json(); } catch { /* empty body */ }
  if (!response.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}

// ------------------------------------------------------------- websocket

// Opens /ws/<pin> and keeps it open: reconnects with backoff after a drop,
// and right away when a phone comes back from the lock screen.
export function connect(query, { onState, onMessage, onStatus, onFatal }) {
  const pin = params.get("pin");
  const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/${pin}?${query}`;
  let ws = null;
  let delay = 500;
  let dead = false;
  let timer = null;
  let nextId = 1;
  const pending = new Map();

  function open() {
    clearTimeout(timer);
    if (dead || (ws && ws.readyState <= 1)) return;
    ws = new WebSocket(url);
    ws.onopen = () => { delay = 500; onStatus?.(true); };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "state") onState(msg);
      else if (msg.type === "fatal") { dead = true; onFatal?.(msg.message); ws.close(); }
      else {
        if (msg.id !== undefined && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); }
        onMessage?.(msg);
      }
    };
    ws.onclose = () => {
      onStatus?.(false);
      if (dead) return;
      timer = setTimeout(open, delay);
      delay = Math.min(delay * 2, 5000);
    };
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { delay = 500; open(); }
  });
  open();

  return {
    // Returns a promise of the server's reply ({ok: true} or {type: "error"}).
    send(message) {
      if (!ws || ws.readyState !== 1) {
        toast("Not connected. Reconnecting…", "error");
        return Promise.resolve({ type: "error" });
      }
      const id = nextId++;
      ws.send(JSON.stringify({ ...message, id }));
      return new Promise((resolve) => pending.set(id, resolve));
    },
  };
}

// --------------------------------------------------------------- toasts

export function toast(message, kind = "") {
  let box = $("#toasts");
  if (!box) { box = el("div", { id: "toasts" }); document.body.append(box); }
  const node = el("div", { class: `toast ${kind}` }, message);
  box.append(node);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => node.remove(), kind === "error" ? 3500 : 2500);
}

// Keep the screen on while the game is open (where supported), so phones
// don't lock mid-round. Needs to be re-requested after the page is hidden.
export function keepAwake() {
  if (!("wakeLock" in navigator)) return;
  let lock = null;
  const request = async () => {
    if (lock || document.visibilityState !== "visible") return;
    try {
      lock = await navigator.wakeLock.request("screen");
      lock.addEventListener("release", () => { lock = null; });
    } catch { /* not allowed yet; retry on the next tap */ }
  };
  request();
  document.addEventListener("visibilitychange", request);
  document.addEventListener("click", request);
}
