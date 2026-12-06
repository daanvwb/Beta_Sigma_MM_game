"""Question bank and per-lobby question queue."""

from __future__ import annotations

import json
import random
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from app.orderbook import OrderError, parse_price

BANK_PATH = Path(__file__).resolve().parent.parent / "data" / "questions.json"

MAX_TEXT = 300
MAX_UNIT = 40
# Bank answers must be sized for trading: pick a unit ("thousands", "millions")
# that keeps the number at or below this, so prices stay readable on a phone.
MAX_BANK_ANSWER = 10_000_000
BANK_FIELDS = {"id", "text", "unit", "answer", "source", "as_of", "verified"}


class QuestionError(ValueError):
    """Invalid question or no questions left. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    text: str
    unit: str  # e.g. "millions"; empty if the answer is traded as-is
    answer: int  # cents, in the traded unit
    source: str = ""
    as_of: str = ""  # year (or date) the answer refers to; "-" for timeless facts
    custom: bool = False
    verified: bool = False  # a person has checked the answer against the source


def parse_answer(raw: object) -> int:
    try:
        return parse_price(raw)  # type: ignore[arg-type]
    except OrderError:
        raise QuestionError(
            "Answer must be a positive number with at most 2 decimal places."
        ) from None


def make_question(
    qid: str,
    text: str,
    unit: str,
    answer: object,
    *,
    source: str = "",
    as_of: str = "",
    custom: bool = False,
) -> Question:
    text = " ".join(str(text).split())
    unit = " ".join(str(unit or "").split())
    if not text:
        raise QuestionError("Question text is required.")
    if len(text) > MAX_TEXT:
        raise QuestionError(f"Question text is limited to {MAX_TEXT} characters.")
    if len(unit) > MAX_UNIT:
        raise QuestionError(f"Unit is limited to {MAX_UNIT} characters.")
    return Question(qid, text, unit, parse_answer(answer), source, as_of, custom)


def load_bank(path: Path = BANK_PATH) -> list[Question]:
    """Load and validate the built-in question bank.

    Every entry needs: id, text, unit ("" if none), answer, source, as_of and
    verified. Ids and texts must be unique.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise QuestionError("The question bank must be a JSON list.")
    questions: list[Question] = []
    seen_ids: set[str] = set()
    seen_texts: set[str] = set()
    for i, item in enumerate(data):
        qid = str(item.get("id", "")) if isinstance(item, dict) else ""
        try:
            if not isinstance(item, dict):
                raise QuestionError("must be an object")
            missing = BANK_FIELDS - item.keys()
            unknown = item.keys() - BANK_FIELDS
            if missing:
                raise QuestionError(f"missing {sorted(missing)}")
            if unknown:
                raise QuestionError(f"unknown fields {sorted(unknown)}")
            if not qid or qid in seen_ids:
                raise QuestionError("missing or duplicate id")
            if isinstance(item["answer"], bool) or not isinstance(item["answer"], int | float):
                raise QuestionError("answer must be a number")
            if not str(item["source"]).strip() or not str(item["as_of"]).strip():
                raise QuestionError("source and as_of are required")
            if not isinstance(item["verified"], bool):
                raise QuestionError("verified must be true or false")
            q = make_question(
                qid,
                item["text"],
                item["unit"],
                item["answer"],
                source=str(item["source"]).strip(),
                as_of=str(item["as_of"]).strip(),
            )
            if q.answer > MAX_BANK_ANSWER * 100:
                raise QuestionError(f"answer above {MAX_BANK_ANSWER:,}: use a bigger unit")
            if q.text.casefold() in seen_texts:
                raise QuestionError("duplicate question text")
        except QuestionError as exc:
            raise QuestionError(f"Question #{i} ({qid or 'no id'}) is invalid: {exc}") from None
        seen_ids.add(qid)
        seen_texts.add(q.text.casefold())
        questions.append(
            Question(q.id, q.text, q.unit, q.answer, q.source, q.as_of, verified=item["verified"])
        )
    return questions


class QuestionQueue:
    """Custom questions first (FIFO), then random unused bank questions. No repeats."""

    def __init__(self, bank: list[Question], rng: random.Random | None = None) -> None:
        self._bank = list(bank)
        self._rng = rng or random.Random()
        self._used: set[str] = set()
        self.custom: deque[Question] = deque()
        self._next_custom = 1

    @property
    def bank_remaining(self) -> int:
        return sum(1 for q in self._bank if q.id not in self._used)

    def add_custom(self, text: str, unit: str, answer: object) -> Question:
        q = make_question(f"c{self._next_custom}", text, unit, answer, custom=True)
        self._next_custom += 1
        self.custom.append(q)
        return q

    def remove_custom(self, qid: str) -> bool:
        for q in self.custom:
            if q.id == qid:
                self.custom.remove(q)
                return True
        return False

    def next(self) -> Question:
        if self.custom:
            return self.custom.popleft()
        unused = [q for q in self._bank if q.id not in self._used]
        if not unused:
            raise QuestionError("No questions left in the bank.")
        q = self._rng.choice(unused)
        self._used.add(q.id)
        return q
