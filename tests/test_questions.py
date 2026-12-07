import random
from decimal import Decimal

import pytest

from mmgame.questions import InvalidQuestion, Question, QuestionQueue, load_bank, parse_answer


def test_bank_loads_and_is_valid():
    bank = load_bank()
    assert len(bank) >= 100
    assert len({q.id for q in bank}) == len(bank)
    for q in bank:
        assert q.answer > 0
        assert q.text.endswith("?") or q.text.endswith(")"), q.id
        assert q.source, q.id
    categories = {q.category for q in bank}
    assert {"finance", "belgium", "leuven"} <= categories


@pytest.mark.parametrize("raw, expected", [("12", Decimal(12)), (" 3.5 ", Decimal("3.5")), ("0,25", Decimal("0.25")),
                                           (7, Decimal(7)), ("1e3", Decimal(1000))])
def test_parse_answer(raw, expected):
    assert parse_answer(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "-1", "0", "1,500", "nan", True, "1e13"])
def test_parse_answer_rejects(raw):
    with pytest.raises(InvalidQuestion):
        parse_answer(raw)


def test_queue_custom_first_then_random_without_repeats():
    bank = [Question(id=f"q{i}", text=f"Q{i}?", answer=Decimal(1)) for i in range(3)]
    queue = QuestionQueue(bank, rng=random.Random(1))
    c = queue.add_custom("  My   question? ", 42, "me")
    assert c.text == "My question?"
    assert queue.remaining == 4
    assert queue.next() == c
    drawn = {queue.next().id for _ in range(3)}
    assert drawn == {"q0", "q1", "q2"}
    assert queue.next() is None
    assert queue.remaining == 0


def test_queue_rejects_bad_custom_questions():
    queue = QuestionQueue([])
    with pytest.raises(InvalidQuestion):
        queue.add_custom("", 1)
    with pytest.raises(InvalidQuestion):
        queue.add_custom("x" * 301, 1)
    with pytest.raises(InvalidQuestion):
        queue.add_custom("Fine?", "lots")
