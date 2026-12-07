"""WebSocket message protocol.

Every message is a JSON object with a "type" field.

Client -> server (validated here):
  hello          {token?, host_token?, name?}   must be the first message
  order          {side: "bid"|"ask", price}     place/replace a 1-lot order
  cancel         {side: "bid"|"ask"|"both"}
  start_round    {}                             host only
  add_question   {text, unit?, answer}          passive host only
  remove_question{id}                           passive host only
  kick           {player_id}                    host only
  new_game       {}                             host only; after the last round
  ping           {t?}                           clock sync; answered with pong

Server -> client (built in lobby.py):
  welcome, lobby, round, book, you, hint, results, queue, pong, error, kicked
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

MAX_MESSAGE_CHARS = 4096

Number = Annotated[str | int | float, Field(union_mode="left_to_right")]


class _Msg(BaseModel):
    model_config = ConfigDict(extra="ignore", str_max_length=500)


class Hello(_Msg):
    type: Literal["hello"]
    token: str | None = None
    host_token: str | None = None
    name: str | None = None


class PlaceOrder(_Msg):
    type: Literal["order"]
    side: Literal["bid", "ask"]
    price: Number


class Cancel(_Msg):
    type: Literal["cancel"]
    side: Literal["bid", "ask", "both"]


class StartRound(_Msg):
    type: Literal["start_round"]


class SkipRound(_Msg):
    type: Literal["skip_round"]


class AddQuestion(_Msg):
    type: Literal["add_question"]
    text: str
    unit: str = ""
    answer: Number


class RemoveQuestion(_Msg):
    type: Literal["remove_question"]
    id: str


class Kick(_Msg):
    type: Literal["kick"]
    player_id: str


class NewGame(_Msg):
    type: Literal["new_game"]


class Ping(_Msg):
    type: Literal["ping"]
    t: float | None = None


ClientMessage = Annotated[
    Hello
    | PlaceOrder
    | Cancel
    | StartRound
    | SkipRound
    | AddQuestion
    | RemoveQuestion
    | Kick
    | NewGame
    | Ping,
    Field(discriminator="type"),
]
_adapter: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class ProtocolError(ValueError):
    pass


def parse_client_message(raw: str) -> ClientMessage:
    if len(raw) > MAX_MESSAGE_CHARS:
        raise ProtocolError("Message too large.")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise ProtocolError("Invalid JSON.") from None
    try:
        return _adapter.validate_python(data)
    except ValidationError:
        raise ProtocolError("Invalid message.") from None
