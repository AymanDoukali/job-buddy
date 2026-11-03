"""Check application-form autofill against labelled fields. No AI, no database, nothing is written.

    uv run python -m app.apply_eval                      # the bundled benchmark
    uv run python -m app.apply_eval --file my_cases.json # your own labelled forms
    uv run python -m app.apply_eval template structure.txt -o my_cases.json
        # turn the extension's "Copy form structure" text into cases to label by hand

The exit code is 1 when there is a CRITICAL mistake (a value written where the user had to decide,
a wrong value, a consent box or a payment field not left alone): use it as a gate before changing
the rules. See app/apply/evaluation.py for the vocabulary.
"""

import argparse
import json
import sys
from pathlib import Path

from app.apply.evaluation import evaluate, parse_cases, parse_structure, render
from app.config import SERVER_DIR

DEFAULT_CASES = SERVER_DIR / "benchmark" / "forms.json"


def _run(path: Path) -> int:
    doc = json.loads(path.read_text(encoding="utf-8"))
    profile, company, cases = parse_cases(doc)
    report = evaluate(profile, company, cases)
    print(render(report))
    return 1 if report.critical else 0


def _template(source: Path, out: Path | None, profile_from: Path) -> int:
    cases = parse_structure(source.read_text(encoding="utf-8"))
    if not cases:
        print("No fields found: is this the text from 'Copy form structure'?", file=sys.stderr)
        return 2
    base = json.loads(profile_from.read_text(encoding="utf-8"))
    doc = {
        "about": "Fields copied from a real form. Set `expect` (value|ask|user|skip) and "
        "correct `key`; "
        'for `value` add the expected `value`. Cases left at "?" are ignored.',
        "company": base.get("company"),
        "profile": base["profile"],
        "cases": cases,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if out:
        out.write_text(text, encoding="utf-8")
        print(f"{len(cases)} fields written to {out}: now label them")
    else:
        print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.apply_eval", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd")
    parser.add_argument("--file", type=Path, default=DEFAULT_CASES, help="labelled cases (JSON)")
    tpl = sub.add_parser("template", help="turn 'Copy form structure' text into cases to label")
    tpl.add_argument("structure", type=Path)
    tpl.add_argument("-o", "--out", type=Path)
    tpl.add_argument(
        "--profile-from",
        type=Path,
        default=DEFAULT_CASES,
        help="file to take the test profile from",
    )
    args = parser.parse_args(argv)
    if args.cmd == "template":
        return _template(args.structure, args.out, args.profile_from)
    return _run(args.file)


if __name__ == "__main__":
    sys.exit(main())
