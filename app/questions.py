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


class QuestionError(ValueError):
    """Invalid question or no questions left. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    text: str
    unit: str  # e.g. "millions"; empty if the answer is traded as-is
    answer: int  # cents, in the traded unit
    source: str = ""
    as_of: str = ""
    custom: bool = False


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
    """Load and validate the built-in question bank."""
    data = json.loads(path.read_text(encoding="utf-8"))
    questions: list[Question] = []
    seen: set[str] = set()
    for i, item in enumerate(data):
        qid = str(item.get("id", ""))
        if not qid or qid in seen:
            raise QuestionError(f"Question #{i} has a missing or duplicate id: {qid!r}")
        seen.add(qid)
        try:
            questions.append(
                make_question(
                    qid,
                    item["text"],
                    item.get("unit", ""),
                    item["answer"],
                    source=item.get("source", ""),
                    as_of=str(item.get("as_of", "")),
                )
            )
        except (KeyError, QuestionError) as exc:
            raise QuestionError(f"Question {qid!r} is invalid: {exc}") from None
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
