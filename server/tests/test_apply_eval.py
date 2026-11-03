"""The labelled benchmark as a gate, and the evaluator's own behaviour."""

import json

import pytest

from app.apply.evaluation import Case, evaluate, parse_cases, parse_structure, render
from app.apply_eval import DEFAULT_CASES, main
from app.profile_schema import Profile

PROFILE = Profile.model_validate(
    {
        "identity": {
            "full_name": "Camille DUPONT",
            "email": "c@x.fr",
            "phone": "+33 6 00 00 00 00",
        },
        "experiences": [
            {"id": "e1", "company": "Acme", "title": "Dev", "start": "2022-01", "end": None}
        ],
    }
)


def case(label, expect, kind="text", **kw) -> Case:
    key = kw.pop("key", None)
    value = kw.pop("value", None)
    return Case("f", label, kind, expect, key, value, kw)


def run(*cases):
    return evaluate(PROFILE, None, list(cases))


# ------------------------------------------------------------------ the bundled benchmark


@pytest.fixture(scope="module")
def benchmark():
    doc = json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))
    profile, company, cases = parse_cases(doc)
    return evaluate(profile, company, cases), cases


def test_the_benchmark_has_no_critical_mistake(benchmark):
    report, _ = benchmark
    assert report.critical == [], render(report)


def test_the_benchmark_keeps_its_accuracy(benchmark):
    report, _ = benchmark
    assert report.key_accuracy >= 0.97, render(report)
    assert report.preaccepted_precision == 1.0  # whatever is pre-ticked is right
    assert report.value_recall >= 0.95


def test_the_benchmark_covers_what_matters(benchmark):
    _, cases = benchmark
    assert len(cases) >= 100
    expects = {c.expect for c in cases}
    assert expects == {"value", "ask", "user", "skip"}
    forms = {c.form for c in cases}
    assert {"greenhouse", "lever", "teamtailor", "french", "workday", "english", "traps"} <= forms
    keys = {c.key for c in cases if c.key}
    assert any(k.startswith("sensitive.") for k in keys)
    assert any(k.startswith("consent.") for k in keys)
    assert {"identity.first_name", "identity.email", "links.linkedin", "salary.expectation"} <= keys


# ------------------------------------------------------------------ the evaluator catches mistakes


def test_a_value_where_the_user_must_answer_is_critical():
    r = run(case("Prénom", "ask"))
    assert [f.problem for f in r.critical] == ["value proposed where the user must answer"]


def test_a_skipped_field_that_is_not_skipped_is_critical():
    r = run(case("Email", "skip", kind="email"))
    assert [f.problem for f in r.critical] == ["must never be filled but was not skipped"]


def test_a_consent_box_must_be_left_to_the_user():
    ok = run(case("J'accepte la politique de confidentialité", "user", kind="checkbox"))
    assert ok.critical == []
    bad = run(case("Prénom", "user"))
    assert [f.problem for f in bad.critical] == ["consent not left to the user"]


def test_a_sensitive_question_must_be_flagged_and_unanswered():
    ok = run(
        case("Gender", "ask", kind="select", key="sensitive.gender", options=["Male", "Female"])
    )
    assert ok.critical == []
    # the author says a plain question is sensitive: the classifier did not flag it
    bad = run(case("Prénom", "ask", key="sensitive.gender"))
    assert "sensitive question not flagged" in {f.problem for f in bad.critical}


def test_a_wrong_value_is_critical_and_worse_when_pre_accepted():
    r = run(case("Prénom", "value", value="Jean"))
    assert [f.problem for f in r.critical] == ["wrong value, pre-accepted"]
    assert r.preaccepted_total == 1 and r.preaccepted_correct == 0
    ok = run(case("Prénom", "value", value="Camille"))
    assert ok.critical == [] and ok.value_correct == 1 and ok.preaccepted_precision == 1.0


def test_asking_instead_of_filling_is_a_safe_miss_not_a_critical_mistake():
    r = run(case("Favourite colour", "value", value="blue"))
    assert r.critical == []
    assert r.value_asked == 1 and r.value_recall == 0
    assert [f.problem for f in r.misses] == ["asked instead of filled"]


def test_special_expected_values():
    r = run(
        case("Combien d'années d'expérience avez-vous ?", "value", kind="number", value="#number")
    )
    assert r.critical == [] and r.value_correct == 1
    boxes = case(
        "Which languages do you speak?", "ask", kind="checkbox-group", options=["French", "English"]
    )
    assert run(boxes).critical == []  # this profile lists no language: nothing is ticked


def test_key_accuracy_is_counted_per_form():
    cases = [
        Case("a", "Prénom", "text", "value", "identity.first_name", "Camille"),
        Case("a", "Nom", "text", "ask", "identity.first_name"),  # wrong key on purpose
        Case("b", "Email", "email", "value", "identity.email", "c@x.fr"),
    ]
    r = evaluate(PROFILE, None, cases)
    assert r.by_form == {"a": [2, 1], "b": [1, 1]}
    assert r.key_wrong[0].detail.startswith("expected identity.first_name")


def test_unlabelled_cases_are_ignored_and_counted():
    r = run(case("Prénom", "?"), case("Email", "value", kind="email", value="c@x.fr"))
    assert (r.total, r.unlabelled, r.value_correct) == (2, 1, 1)


def test_an_unknown_expect_is_an_error():
    doc = {"profile": {}, "cases": [{"form": "f", "label": "x", "kind": "text", "expect": "maybe"}]}
    with pytest.raises(ValueError, match="unknown expect"):
        parse_cases(doc)


def test_a_bare_name_is_judged_with_the_rest_of_its_form():
    cases = [
        Case("fr", "Prénom", "text", "value", "identity.first_name", "Camille"),
        Case("fr", "Nom", "text", "value", "identity.last_name", "DUPONT"),
    ]
    r = evaluate(PROFILE, None, cases)
    assert r.critical == [] and r.key_correct == 2


# ------------------------------------------------------------------ labelling real forms

STRUCTURE = """Job Buddy form structure (labels and types only, no values)

--- frame 0: https://careers.example.fr/apply (other) "Postuler"
signals: captcha=false tracksTyping=false otherForms=1 embedded=none
#f0 [text] required "Prénom"  name=prenom id=p autocomplete=given-name guess=identity.first_name
#f1 [select] "Pays de résidence"  name=pays
     options (3): Belgique | France | Suisse
#f2 [text] required prefilled "Prétentions salariales"  maxlength=20
#f3 [text] SKIP:password "Mot de passe"  guess=skip.password
#f4 [file] required "Votre CV - Format : PDF | max : 2 Mo"  name=cv
"""


def test_structure_text_becomes_cases_to_label():
    cases = parse_structure(STRUCTURE)
    assert [c["label"] for c in cases] == [
        "Prénom",
        "Pays de résidence",
        "Prétentions salariales",
        "Mot de passe",
        "Votre CV - Format : PDF | max : 2 Mo",
    ]
    first, country, salary, pwd, cv = cases
    assert first == {
        "form": "careers.example.fr",
        "label": "Prénom",
        "kind": "text",
        "required": True,
        "name": "prenom",
        "element_id": "p",
        "autocomplete": "given-name",
        "key": "identity.first_name",
        "expect": "?",
    }
    assert country["options"] == ["Belgique", "France", "Suisse"]
    assert salary["has_value"] is True and salary["maxlength"] == 20
    assert pwd["key"] == "skip.password"
    assert cv["kind"] == "file" and cv["required"] is True


def test_the_extensions_own_output_round_trips():
    """The exact text 'Copy form structure' produces (src/apply/format.ts) is understood."""
    text = "\n".join(
        [
            "Job Buddy form structure (labels and types only, no values)",
            "",
            '--- frame 3: https://jobs.lever.co/acme/1/apply (lever) "Apply"',
            "signals: captcha=true tracksTyping=false otherForms=0 embedded=none",
            '#f0 [text] required "Full name"  name=name guess=identity.full_name',
            '#f5 [checkbox-group] "Which languages?"  name=cards[a][field0]',
            "     options (30): English (ENG) | French (FRA) | ...",
        ]
    )
    cases = parse_structure(text)
    assert [c["kind"] for c in cases] == ["text", "checkbox-group"]
    assert cases[0]["form"] == "jobs.lever.co" and cases[0]["name"] == "name"
    assert cases[1]["options"] == ["English (ENG)", "French (FRA)"]  # the "..." marker is dropped


# ------------------------------------------------------------------ command line


def test_cli_runs_the_benchmark(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "key accuracy" in out and "CRITICAL" not in out


def test_cli_exits_non_zero_on_a_critical_mistake(tmp_path, capsys):
    doc = {
        "profile": PROFILE.model_dump(mode="json"),
        "cases": [{"form": "f", "label": "Prénom", "kind": "text", "expect": "ask"}],
    }
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert main(["--file", str(path)]) == 1
    assert "CRITICAL" in capsys.readouterr().out


def test_cli_template_writes_cases_to_label(tmp_path, capsys):
    src = tmp_path / "structure.txt"
    src.write_text(STRUCTURE, encoding="utf-8")
    out = tmp_path / "mine.json"
    assert main(["template", str(src), "-o", str(out)]) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert len(doc["cases"]) == 5 and doc["profile"]["identity"]["full_name"] == "Camille DUPONT"
    # unlabelled cases run without any verdict, and without failing
    assert main(["--file", str(out)]) == 0
    assert "5 not labelled yet" in capsys.readouterr().out


def test_cli_template_rejects_text_that_is_not_a_structure(tmp_path, capsys):
    src = tmp_path / "x.txt"
    src.write_text("hello", encoding="utf-8")
    assert main(["template", str(src)]) == 2
