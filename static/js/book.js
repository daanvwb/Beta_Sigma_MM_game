// Renders the order book as a price ladder: asks on top (best ask lowest),
// bids below (best bid highest), the spread in between.

import { el } from "./ws.js";

const MAX_LEVELS = 8;

/**
 * @param {HTMLElement} root
 * @param {{bids: [string, number][], asks: [string, number][]}} book
 * @param {{bid: string|null, ask: string|null}} mine the player's own order prices
 * @param {{onPrice?: (side: string, price: string) => void}} opts
 */
export function renderBook(root, book, mine = { bid: null, ask: null }, opts = {}) {
  const asks = (book?.asks || []).slice(0, MAX_LEVELS).reverse();
  const bids = (book?.bids || []).slice(0, MAX_LEVELS);
  const row = (side, [price, size]) => {
    const own = mine[side] === price;
    return el(
      "button",
      {
        type: "button",
        class: `level ${side}${own ? " own" : ""}`,
        title: opts.onPrice ? `Use ${price}` : undefined,
        onclick: opts.onPrice ? () => opts.onPrice(side, price) : undefined,
      },
      el("span", { class: "size", text: side === "bid" ? String(size) : "" }),
      el("span", { class: "price", text: price }),
      el("span", { class: "size", text: side === "ask" ? String(size) : "" }),
      el("span", { class: "tag", text: own ? "you" : "" }),
    );
  };

  const bestBid = book?.bids?.[0]?.[0];
  const bestAsk = book?.asks?.[0]?.[0];
  let spread = "No market yet";
  if (bestBid && bestAsk) spread = `Spread ${(Number(bestAsk) - Number(bestBid)).toFixed(2).replace(/\.00$/, "")}`;
  else if (bestBid) spread = "No asks";
  else if (bestAsk) spread = "No bids";

  root.replaceChildren(
    el(
      "div",
      { class: "ladder-head" },
      el("span", { text: "Bids" }),
      el("span", { text: "Price" }),
      el("span", { text: "Asks" }),
      el("span"),
    ),
    ...asks.map((lvl) => row("ask", lvl)),
    el("div", { class: "spread", text: spread }),
    ...bids.map((lvl) => row("bid", lvl)),
  );
}

export function renderTape(root, tape) {
  root.replaceChildren(
    ...(tape || []).slice(0, 8).map((t) => el("li", { text: t.price })),
  );
  if (!tape || tape.length === 0) root.replaceChildren(el("li", { class: "muted", text: "No trades yet" }));
}
