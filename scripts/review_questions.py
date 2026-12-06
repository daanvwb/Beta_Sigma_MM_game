"""Review the built-in question bank.

    uv run python scripts/review_questions.py               # list unverified questions
    uv run python scripts/review_questions.py --all         # list every question
    uv run python scripts/review_questions.py --verify ID [ID ...]    # mark as checked
    uv run python scripts/review_questions.py --unverify ID [ID ...]  # undo

Check each answer against its source (and that the unit and "as of" date
are right) before marking it verified. Edit data/questions.json directly to
fix an answer, unit or source.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.questions import BANK_PATH, load_bank  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="list every question")
    group.add_argument("--verify", nargs="+", metavar="ID", help="mark questions as verified")
    group.add_argument("--unverify", nargs="+", metavar="ID", help="mark questions as unverified")
    args = parser.parse_args()

    if args.verify or args.unverify:
        ids = set(args.verify or args.unverify)
        data = json.loads(BANK_PATH.read_text(encoding="utf-8"))
        known = {item["id"] for item in data}
        unknown = ids - known
        if unknown:
            print(f"Unknown ids: {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        for item in data:
            if item["id"] in ids:
                item["verified"] = bool(args.verify)
        BANK_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        load_bank()  # make sure the file is still valid
        print(f"Marked {len(ids)} question(s) as {'verified' if args.verify else 'unverified'}.")
        return 0

    bank = load_bank()
    shown = bank if args.all else [q for q in bank if not q.verified]
    for q in shown:
        answer = f"{q.answer / 100:,.2f}".rstrip("0").rstrip(".")
        unit = f" {q.unit}" if q.unit else ""
        mark = "✓" if q.verified else " "
        print(f"[{mark}] {q.id}\n      {q.text}")
        print(f"      = {answer}{unit}  ({q.source}; as of {q.as_of})\n")
    verified = sum(q.verified for q in bank)
    print(f"{verified}/{len(bank)} verified, {len(bank) - verified} to check.")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # quiet exit when piped into `head`
    raise SystemExit(main())
