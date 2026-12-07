// The landing page: join a game, host a game, or open the big screen.

import { $, api, params, session, toast } from "/static/common.js";

function showTab(name) {
  for (const button of document.querySelectorAll("#tabs button")) {
    button.classList.toggle("active", button.dataset.tab === name);
  }
  for (const panel of document.querySelectorAll("[data-panel]")) {
    panel.hidden = panel.dataset.panel !== name;
  }
}

for (const button of document.querySelectorAll("#tabs button")) {
  button.addEventListener("click", () => showTab(button.dataset.tab));
}

const goPlay = (pin) => location.assign(`/play?pin=${encodeURIComponent(pin)}`);

// Arrived from the QR code (/?pin=1234): straight to the name box, or back into
// the game if this phone already joined it.
const pin = params.get("pin");
if (pin) {
  if (session.get(pin)) goPlay(pin);
  $("#join-pin").value = pin;
  $("#screen-pin").value = pin;
  $("#join-name").focus();
}
if (params.get("notice")) {
  $("#notice").textContent = params.get("notice");
  $("#notice").hidden = false;
}
$("#join-name").value = localStorage.getItem("mmgame:name") || "";
$("#host-name").value = localStorage.getItem("mmgame:name") || "";

async function withBusy(form, work) {
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  try { await work(); } catch (error) { toast(error.message, "error"); } finally { button.disabled = false; }
}

$("#join-form").addEventListener("submit", (event) => {
  event.preventDefault();
  withBusy(event.target, async () => {
    const pin = $("#join-pin").value.trim();
    const name = $("#join-name").value.trim();
    const result = await api(`/api/lobbies/${encodeURIComponent(pin)}/join`, { name });
    session.set(result.pin, { token: result.token, player_id: result.player_id });
    localStorage.setItem("mmgame:name", name);
    goPlay(result.pin);
  });
});

$("#host-form").addEventListener("submit", (event) => {
  event.preventDefault();
  withBusy(event.target, async () => {
    const name = $("#host-name").value.trim();
    const result = await api("/api/lobbies", {
      host_name: name,
      host_type: document.querySelector("input[name=host_type]:checked").value,
      settings: {
        num_rounds: $("#num-rounds").value,
        round_seconds: $("#round-seconds").value,
        hint_seconds: $("#hint-seconds").value,
        break_seconds: $("#break-seconds").value,
      },
    });
    session.set(result.pin, { token: result.token, player_id: result.player_id });
    localStorage.setItem("mmgame:name", name);
    goPlay(result.pin);
  });
});

$("#screen-form").addEventListener("submit", (event) => {
  event.preventDefault();
  withBusy(event.target, async () => {
    const pin = $("#screen-pin").value.trim();
    await api(`/api/lobbies/${encodeURIComponent(pin)}`);
    location.assign(`/screen?pin=${encodeURIComponent(pin)}`);
  });
});
