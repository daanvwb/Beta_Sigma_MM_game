"""Questions: the built-in bank and the queue a lobby draws from.

See docs/RULES.md, "Questions". The bank lives in ``mmgame/data/questions.json``
as a list of objects with these fields:

- ``id``: unique short string
- ``text``: the question, including the unit if it isn't obvious
- ``answer``: a positive number (the true value)
- ``category``: e.g. "finance", "belgium", "science"
- ``source``: where the answer comes from
- ``as_of``: optional reference date for answers that change over time
"""

from __future__ import annotations

import itertools
import json
import random
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from mmgame.orderbook import AmbiguousNumber, normalize_number_text

BANK_PATH = Path(__file__).parent / "data" / "questions.json"
MAX_TEXT_LENGTH = 300
MAX_ANSWER = Decimal("1e12")


class InvalidQuestion(ValueError):
    pass


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    answer: Decimal
    category: str = "custom"
    source: str = ""
    as_of: str = ""
    custom: bool = False


def parse_answer(value: object) -> Decimal:
    """A true value must be a positive, finite number, because prices are positive."""
    if isinstance(value, bool):
        raise InvalidQuestion("The answer must be a number.")
    try:
        answer = Decimal(normalize_number_text(str(value)))
    except AmbiguousNumber:
        raise InvalidQuestion("Use a dot for decimals, without thousands separators.") from None
    except (InvalidOperation, ValueError):
        raise InvalidQuestion("The answer must be a number.") from None
    if not answer.is_finite() or answer <= 0:
        raise InvalidQuestion("The answer must be a positive number.")
    if answer > MAX_ANSWER:
        raise InvalidQuestion("The answer is too large. Use a bigger unit, e.g. millions.")
    return answer


def clean_text(text: object) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        raise InvalidQuestion("The question can't be empty.")
    if len(text) > MAX_TEXT_LENGTH:
        raise InvalidQuestion(f"The question can be at most {MAX_TEXT_LENGTH} characters.")
    return text


def load_bank(path: Path = BANK_PATH) -> list[Question]:
    """Load and validate the built-in question bank."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    questions, seen = [], set()
    for item in raw:
        qid = str(item["id"])
        if qid in seen:
            raise InvalidQuestion(f"Duplicate question id {qid!r} in {path.name}")
        seen.add(qid)
        try:
            questions.append(
                Question(
                    id=qid,
                    text=clean_text(item["text"]),
                    answer=parse_answer(item["answer"]),
                    category=item.get("category", ""),
                    source=item.get("source", ""),
                    as_of=str(item.get("as_of", "")),
                )
            )
        except InvalidQuestion as e:
            raise InvalidQuestion(f"Question {qid!r}: {e}") from None
    return questions


class QuestionQueue:
    """Hands out questions for one lobby: custom ones first, then random bank ones.

    A question is never handed out twice in the same lobby.
    """

    def __init__(self, bank: list[Question], rng: random.Random | None = None):
        self._rng = rng or random.Random()
        self._bank = list(bank)
        self._used: set[str] = set()
        self.custom: list[Question] = []
        self._custom_ids = itertools.count(1)

    def add_custom(self, text: object, answer: object, source: object = "") -> Question:
        q = Question(
            id=f"custom-{next(self._custom_ids)}",
            text=clean_text(text),
            answer=parse_answer(answer),
            source=" ".join(str(source or "").split())[:MAX_TEXT_LENGTH],
            custom=True,
        )
        self.custom.append(q)
        return q

    def remove_custom(self, question_id: str) -> bool:
        before = len(self.custom)
        self.custom = [q for q in self.custom if q.id != question_id]
        return len(self.custom) < before

    @property
    def remaining(self) -> int:
        return len(self.custom) + sum(q.id not in self._used for q in self._bank)

    def next(self) -> Question | None:
        """The next question, or None if everything has been played."""
        if self.custom:
            q = self.custom.pop(0)
        else:
            unused = [q for q in self._bank if q.id not in self._used]
            if not unused:
                return None
            q = self._rng.choice(unused)
        self._used.add(q.id)
        return q
