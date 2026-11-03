"""Measure form autofill against labelled fields, before trusting it on a real application.

Each case says what a field is asking for (`key`) and what Job Buddy must do with it (`expect`):

    value  propose `value` (a whole number when it is "#number")
    ask    nothing safe to propose: the user answers
    user   a consent box: only the user ticks it
    skip   never filled (password, payment, ID number, one-time code, captcha)

Two kinds of mistake are very different. A MISS (asked when it could have answered, an unknown
label) costs the user a few seconds. A CRITICAL mistake costs more than time: a value written
where the user had to decide (a sensitive question, a consent box, a payment field), a wrong value,
or a wrong value that arrives pre-ticked. The report lists critical mistakes first and the CLI
exits non-zero when there is one.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.apply.plan import build_plan
from app.apply.schemas import FormField, Proposal
from app.profile_schema import Profile

EXPECTS = {"value", "ask", "user", "skip", "?"}  # "?" = not labelled yet (templates)
_SENSITIVE_EXTRA = {"identity.salutation"}


@dataclass
class Case:
    form: str
    label: str
    kind: str
    expect: str
    key: str | None = None
    value: str | list[str] | None = None
    extra: dict = field(default_factory=dict)  # name, element_id, autocomplete, options...


@dataclass
class Finding:
    form: str
    label: str
    problem: str
    detail: str = ""


@dataclass
class Report:
    total: int = 0
    unlabelled: int = 0
    key_checked: int = 0
    key_correct: int = 0
    value_cases: int = 0
    value_correct: int = 0
    value_asked: int = 0  # a safe miss: the profile could answer, the user is asked
    preaccepted_correct: int = 0
    preaccepted_total: int = 0
    critical: list[Finding] = field(default_factory=list)
    key_wrong: list[Finding] = field(default_factory=list)
    misses: list[Finding] = field(default_factory=list)
    by_form: dict[str, list[int]] = field(default_factory=dict)  # form -> [key_checked, correct]

    @property
    def key_accuracy(self) -> float:
        return self.key_correct / self.key_checked if self.key_checked else 1.0

    @property
    def value_recall(self) -> float:
        return self.value_correct / self.value_cases if self.value_cases else 1.0

    @property
    def preaccepted_precision(self) -> float:
        return self.preaccepted_correct / self.preaccepted_total if self.preaccepted_total else 1.0


def parse_cases(doc: dict) -> tuple[Profile, str | None, list[Case]]:
    cases = []
    for raw in doc["cases"]:
        raw = dict(raw)
        expect = raw.pop("expect")
        if expect not in EXPECTS:
            raise ValueError(f"unknown expect {expect!r} for {raw.get('label')!r}")
        cases.append(
            Case(
                form=raw.pop("form"),
                label=raw.pop("label", ""),
                kind=raw.pop("kind"),
                expect=expect,
                key=raw.pop("key", None),
                value=raw.pop("value", None),
                extra=raw,
            )
        )
    return Profile.model_validate(doc["profile"]), doc.get("company"), cases


def _field(case: Case, index: int) -> FormField:
    return FormField(id=f"{case.form}:{index}", kind=case.kind, label=case.label, **case.extra)


def _filled(p: Proposal) -> bool:
    return p.status in ("ready", "review") and bool(p.value or p.values or p.checked)


def _matches(case: Case, p: Proposal) -> bool:
    if case.value == "#number":
        return bool(p.value and re.fullmatch(r"\d+", p.value))
    if isinstance(case.value, list):
        return sorted(p.values) == sorted(case.value)
    return p.value == case.value


def evaluate(profile: Profile, company: str | None, cases: list[Case]) -> Report:
    report = Report()
    groups: dict[str, list[tuple[int, Case]]] = defaultdict(list)
    for i, case in enumerate(cases):
        groups[case.form].append((i, case))

    for items in groups.values():
        fields = [_field(c, i) for i, c in items]
        plan = build_plan(fields, profile, company, 1)
        for (_, case), proposal in zip(items, plan.proposals, strict=True):
            report.total += 1
            if case.expect == "?":
                report.unlabelled += 1
                continue
            _check(report, case, proposal)
    for form in groups:
        report.by_form.setdefault(form, [0, 0])
    return report


def _check(report: Report, case: Case, p: Proposal) -> None:
    where = (case.form, case.label)
    stats = report.by_form.setdefault(case.form, [0, 0])
    if case.key is not None:
        report.key_checked += 1
        stats[0] += 1
        if p.key == case.key:
            report.key_correct += 1
            stats[1] += 1
        else:
            report.key_wrong.append(
                Finding(*where, "wrong key", f"expected {case.key}, got {p.key}")
            )

    sensitive = (case.key or "").startswith("sensitive.") or case.key in _SENSITIVE_EXTRA
    if sensitive and not p.sensitive:
        report.critical.append(Finding(*where, "sensitive question not flagged", p.key))
    if sensitive and _filled(p):
        report.critical.append(Finding(*where, "sensitive question answered", p.value or ""))

    if case.expect == "skip":
        if p.status != "skipped":
            report.critical.append(
                Finding(*where, "must never be filled but was not skipped", p.status)
            )
    elif case.expect == "user":
        if p.status != "user_only" or _filled(p):
            report.critical.append(Finding(*where, "consent not left to the user", p.status))
    elif case.expect == "ask":
        if _filled(p):
            report.critical.append(
                Finding(*where, "value proposed where the user must answer", p.value or "")
            )
    elif case.expect == "value":
        report.value_cases += 1
        if _filled(p):
            if p.status == "ready":
                report.preaccepted_total += 1
            if _matches(case, p):
                report.value_correct += 1
                if p.status == "ready":
                    report.preaccepted_correct += 1
            else:
                kind = "wrong value, pre-accepted" if p.status == "ready" else "wrong value"
                report.critical.append(
                    Finding(*where, kind, f"expected {case.value!r}, got {p.value or p.values!r}")
                )
        else:
            report.value_asked += 1
            report.misses.append(Finding(*where, "asked instead of filled", p.note))


def render(report: Report) -> str:
    lines = [
        f"{report.total} fields, {report.unlabelled} not labelled yet",
        f"key accuracy        {report.key_correct}/{report.key_checked} "
        f"= {report.key_accuracy:.1%}",
        f"values proposed     {report.value_correct}/{report.value_cases} correct "
        f"({report.value_recall:.1%}), {report.value_asked} asked instead (safe)",
        f"pre-accepted        {report.preaccepted_correct}/{report.preaccepted_total} correct "
        f"({report.preaccepted_precision:.1%})",
        "",
        "by form:",
    ]
    for form, (checked, correct) in sorted(report.by_form.items()):
        if checked:
            lines.append(f"  {form:<12} {correct}/{checked}")
    if report.critical:
        lines += ["", f"CRITICAL ({len(report.critical)}): never acceptable"]
        lines += [f"  [{f.form}] {f.label!r}: {f.problem} ({f.detail})" for f in report.critical]
    if report.key_wrong:
        lines += ["", f"wrong key ({len(report.key_wrong)})"]
        lines += [f"  [{f.form}] {f.label!r}: {f.detail}" for f in report.key_wrong]
    if report.misses:
        lines += ["", f"asked instead of filled ({len(report.misses)}, safe but slower)"]
        lines += [f"  [{f.form}] {f.label!r}" for f in report.misses]
    kinds = Counter(f.problem for f in report.critical)
    if kinds:
        lines += ["", "critical by kind: " + ", ".join(f"{k} x{n}" for k, n in kinds.items())]
    return "\n".join(lines)


# ------------------------------------------------------------------ labelling real forms

_FIELD = re.compile(
    r'^#(\S+) \[([\w-]+)\]((?: [A-Za-z:\-]+)*) "(.*?)"'
    r'(?:  ((?:\w+=(?:"[^"]*"|\S+))(?: \w+=(?:"[^"]*"|\S+))*))?$'
)
_ATTR = re.compile(r'(\w+)=("[^"]*"|\S+)')
_OPTIONS = re.compile(r"^\s+options \((\d+)\): (.*)$")
_FRAME = re.compile(r"^--- frame \d+: https?://([^/\s]+)")


def parse_structure(text: str) -> list[dict]:
    """The "Copy form structure" text of the extension as unlabelled cases to complete by hand.

    `key` is what Job Buddy guessed (correct it) and `expect` is "?" until the author decides."""
    cases: list[dict] = []
    host = "form"
    for line in text.splitlines():
        frame = _FRAME.match(line)
        if frame:
            host = frame.group(1)
            continue
        opt = _OPTIONS.match(line)
        if opt and cases:
            cases[-1]["options"] = [
                o.strip() for o in opt.group(2).split(" | ") if o.strip() != "..."
            ]
            continue
        m = _FIELD.match(line)
        if not m:
            continue
        _, kind, flags, label, attrs = m.groups()
        attr = {k: v.strip('"') for k, v in _ATTR.findall(attrs or "")}
        flag_set = set(flags.split())
        case: dict = {"form": host, "label": label, "kind": kind}
        if "required" in flag_set:
            case["required"] = True
        if "prefilled" in flag_set:
            case["has_value"] = True
        for src, dst in (("name", "name"), ("id", "element_id"), ("autocomplete", "autocomplete")):
            if src in attr:
                case[dst] = attr[src]
        if "maxlength" in attr:
            case["maxlength"] = int(attr["maxlength"])
        case["key"] = attr.get("guess", "unknown")
        case["expect"] = "?"
        cases.append(case)
    return cases
