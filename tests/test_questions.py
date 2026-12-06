import json
import random

import pytest

from app.questions import QuestionError, QuestionQueue, load_bank, make_question


def test_built_in_bank_is_valid_and_large():
    bank = load_bank()
    assert len(bank) >= 100
    assert all(q.source and q.as_of for q in bank)
    assert len({q.id for q in bank}) == len(bank)


def write(tmp_path, items):
    path = tmp_path / "bank.json"
    path.write_text(json.dumps(items))
    return path


GOOD = {
    "id": "q1",
    "text": "How tall?",
    "unit": "metres",
    "answer": 12.5,
    "source": "Somewhere",
    "as_of": "2024",
    "verified": True,
}


def test_loads_good_question(tmp_path):
    [q] = load_bank(write(tmp_path, [GOOD]))
    assert (q.id, q.answer, q.unit, q.verified) == ("q1", 1250, "metres", True)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"source": ""}, "source and as_of"),
        ({"answer": "12"}, "answer must be a number"),
        ({"answer": 1.234}, "2 decimal"),
        ({"answer": 0}, "positive"),
        ({"answer": 20_000_000}, "bigger unit"),
        ({"verified": "yes"}, "verified"),
        ({"text": "   "}, "text is required"),
        ({"extra": 1}, "unknown fields"),
    ],
)
def test_rejects_bad_questions(tmp_path, change, message):
    with pytest.raises(QuestionError, match=message):
        load_bank(write(tmp_path, [{**GOOD, **change}]))


def test_rejects_missing_field(tmp_path):
    item = dict(GOOD)
    del item["as_of"]
    with pytest.raises(QuestionError, match="missing"):
        load_bank(write(tmp_path, [item]))


def test_rejects_duplicates(tmp_path):
    with pytest.raises(QuestionError, match="duplicate id"):
        load_bank(write(tmp_path, [GOOD, GOOD]))
    with pytest.raises(QuestionError, match="duplicate question text"):
        load_bank(write(tmp_path, [GOOD, {**GOOD, "id": "q2", "text": "how  TALL?"}]))


def test_queue_custom_first_then_bank_without_repeats():
    bank = [make_question(f"b{i}", f"Q{i}?", "", i + 1) for i in range(3)]
    queue = QuestionQueue(bank, random.Random(1))
    custom = queue.add_custom("Mine?", "kg", "7")
    assert queue.next() == custom
    drawn = {queue.next().id for _ in range(3)}
    assert drawn == {"b0", "b1", "b2"}
    assert queue.bank_remaining == 0
    with pytest.raises(QuestionError, match="No questions left"):
        queue.next()


def test_remove_custom():
    queue = QuestionQueue([])
    q = queue.add_custom("Mine?", "", 1)
    assert queue.remove_custom(q.id) and not queue.remove_custom(q.id)
