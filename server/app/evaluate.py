"""Check the matching score against YOUR judgement, before tuning anything.

    uv run python -m app.evaluate template   # list your scored jobs in data/match_labels.json
    # ... fill in "relevance" (0-3) for each job, and "violations" if you want penalties checked
    uv run python -m app.evaluate report     # ranking quality, saturation, penalties, bounds
    uv run python -m app.evaluate cases      # the bundled regression set (no database, no AI)

Never calls the AI and never writes to the database: it opens it read-only and reads the scores
already stored. Rate jobs you have scored in the panel (the more the better: 30+ for any tuning).
"""

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from app.config import REPO_DIR, SERVER_DIR, load_match_config, settings
from app.matching import evaluation as ev
from app.matching.preferences import check_preferences, rule_deal_breakers
from app.matching.scoring import SCORING_VERSION, WEIGHTS
from app.matching.skills import skill_coverage
from app.profile_schema import Profile

DEFAULT_LABELS = REPO_DIR / "data" / "match_labels.json"
DEFAULT_CASES = SERVER_DIR / "benchmark" / "cases.json"


# -- reading stored matches -------------------------------------------------------------------
def load_records(db_path: Path) -> tuple[list[dict], int]:
    """(newest current match of each job, number of rows skipped for an older scoring)."""
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)  # read-only
    try:
        rows = con.execute(
            "SELECT m.job_id, m.scoring_version, m.score, m.result, j.title, j.company "
            "FROM job_matches m JOIN jobs j ON j.id = m.job_id "
            "ORDER BY m.profile_version DESC"
        ).fetchall()
    finally:
        con.close()
    seen: set[int] = set()
    records, skipped = [], 0
    for job_id, version, score, result, title, company in rows:
        if job_id in seen:
            continue
        seen.add(job_id)
        if version != SCORING_VERSION:
            skipped += 1
            continue
        r = json.loads(result)
        prefs = r["preferences"]
        records.append(
            {
                "job_id": job_id,
                "title": title,
                "company": company or "",
                "score": score,
                "parts": {c["key"]: c["score"] for c in r["components"]},
                "cosine": r["similarity"]["mean_top_cosine"],
                "saturated": r["similarity"]["saturated"],
                "mismatches": {p["key"] for p in prefs if p["status"] == "mismatch"},
                "uncertain": {p["key"] for p in prefs if p["status"] == "uncertain"},
                "capped": r["capped"],
            }
        )
    return records, skipped


def load_labels(path: Path) -> dict[int, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for key, value in (raw.get("ratings") or {}).items():
        rel = value.get("relevance")
        if isinstance(rel, int) and 0 <= rel <= 3:
            out[int(key)] = value
    return out


# -- the report -------------------------------------------------------------------------------
def _fmt(x: float | None, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def build_report(records: list[dict], labels: dict[int, dict], bounds: tuple[float, float]) -> str:
    rated = [(r, labels[r["job_id"]]) for r in records if r["job_id"] in labels]
    out: list[str] = []
    n = len(rated)
    out.append(f"Rated jobs with a current score: {n}  (relevance: {ev.RELEVANCE_SCALE})")
    if n < 3:
        return "\n".join(out + ["Not enough rated jobs to say anything. Rate at least 20."])
    if n < ev.MIN_RATED:
        out.append(
            f"WARNING: fewer than {ev.MIN_RATED} rated jobs: everything below is indicative only."
        )

    scores = [r["score"] for r, _ in rated]
    rel = [lab["relevance"] for _, lab in rated]

    out.append("\n== Ranking quality (does the score order jobs like you do?)")
    acc, pairs = ev.pairwise_accuracy(scores, rel)
    out.append(f"Spearman, final score vs rating:   {_fmt(ev.spearman(scores, rel))}")
    out.append(f"Pairwise accuracy:                 {_fmt(acc)}  ({pairs} pairs rated differently)")
    for key, label in (
        ("similarity", "semantic relevance"),
        ("coverage", "skill coverage"),
        ("rubric", "AI assessment"),
    ):
        pts = [
            (r["parts"][key], lab["relevance"])
            for r, lab in rated
            if r["parts"].get(key) is not None
        ]
        rho = ev.spearman([p for p, _ in pts], [x for _, x in pts]) if pts else None
        out.append(f"  alone, {label:<20} Spearman {_fmt(rho)}  (n={len(pts)})")
    out.append(
        "Mean score by your rating (should rise with the rating): "
        + ", ".join(f"{k}: {v:.0f}" for k, v in ev.mean_by_rating(scores, rel).items())
    )  # noqa: E501

    out.append("\n== Saturation (where differences disappear)")
    sat = ev.saturation_rate(scores)
    out.append(f"Final score <=5: {sat['low']:.0%}   >=95: {sat['high']:.0%}")
    sims = [r for r, _ in rated if r["cosine"] is not None]
    clamped = sum(1 for r in sims if r["saturated"])
    out.append(f"Semantic relevance outside its bounds {bounds}: {clamped}/{len(sims)} jobs")
    if sims and clamped / len(sims) > 0.25:
        out.append("  -> many clamped values: the bounds are too tight for your data (see below).")

    out.append("\n== Errors")
    fp, fn = ev.error_lists(scores, rel)
    out.append(f"False positives (rated 0-1, scored >=60): {len(fp)}")
    for i in fp:
        out.append(
            f"   #{rated[i][0]['job_id']} {rated[i][0]['title'][:50]}  score {scores[i]}  rating {rel[i]}"
        )
    out.append(f"False negatives (rated 3, scored <40): {len(fn)}")
    for i in fn:
        out.append(
            f"   #{rated[i][0]['job_id']} {rated[i][0]['title'][:50]}  score {scores[i]}  rating {rel[i]}"
        )

    labelled = [(r, lab) for r, lab in rated if "violations" in lab]
    out.append("\n== Penalties (against the violations you listed)")
    if labelled:
        acc_p = ev.penalty_accuracy(
            [r["mismatches"] for r, _ in labelled], [set(lab["violations"]) for _, lab in labelled]
        )
        out.append(
            f"Jobs with a violations list: {len(labelled)}.  Penalised and real: {acc_p['tp']}, "
            f"penalised but not real: {acc_p['fp']}, real but not penalised: {acc_p['fn']}"
        )
        out.append(f"Precision {_fmt(acc_p['precision'])}   Recall {_fmt(acc_p['recall'])}")
        out.append(
            "  (a real violation found only as 'uncertain' counts as not penalised on purpose)"
        )
    else:
        out.append('No job has a "violations" list in the labels: nothing to check.')

    out.append("\n== Overlap between the three parts (double-counting check)")
    keys = ["similarity", "coverage", "rubric"]
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            pts = [
                (r["parts"][a], r["parts"][b])
                for r, _ in rated
                if r["parts"].get(a) is not None and r["parts"].get(b) is not None
            ]
            rho = ev.spearman([p for p, _ in pts], [q for _, q in pts]) if pts else None
            flag = (
                "  <- high: they may be repeating each other"
                if rho is not None and rho > 0.85
                else ""
            )
            out.append(f"  {a} vs {b}: Spearman {_fmt(rho)}  (n={len(pts)}){flag}")

    out.append("\n== Calibration")
    rec = ev.recommend_bounds(
        [r["cosine"] for r, _ in rated if r["cosine"] is not None],
        [lab["relevance"] for r, lab in rated if r["cosine"] is not None],
    )
    if rec is None:
        out.append(
            "Cosine bounds: not enough rated jobs in both groups (0-1 and 3), or your excellent"
        )
        out.append(
            "  jobs are not closer than your irrelevant ones (the semantic part adds no signal)."
        )
    else:
        out.append(
            f"Median cosine: irrelevant {rec['median_irrelevant']}, excellent {rec['median_excellent']}"
        )
        out.append("Suggested config.yaml (puts irrelevant near 10 and excellent near 85):")
        out.append(
            f"  match:\n    cosine_low: {rec['cosine_low']}\n    cosine_high: {rec['cosine_high']}"
        )
        if n < ev.MIN_FOR_TUNING:
            out.append(
                f"  (only {n} rated jobs: apply with caution, {ev.MIN_FOR_TUNING}+ recommended)"
            )
    search = ev.weight_search([r["parts"] for r, _ in rated], rel, WEIGHTS)
    out.append(f"Component weights: current {WEIGHTS} -> Spearman {_fmt(search['current'])}")
    for value, weights in search["best"]:
        out.append(f"  grid best: {weights} -> {value}")
    best = search["best"][0][0] if search["best"] else None
    gain = (best - search["current"]) if best is not None and search["current"] is not None else 0
    if n >= ev.MIN_FOR_TUNING and gain >= 0.05:
        out.append(
            "  Gain is meaningful: consider these weights (scoring.py WEIGHTS, bump SCORING_VERSION)."
        )
    else:
        out.append("  Keep the current weights: not enough data, or no meaningful gain.")
    return "\n".join(out)


def write_template(records: list[dict], path: Path) -> int:
    """Add the scored jobs that are not in the labels file yet. Never removes or edits a rating."""
    existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    ratings = existing.get("ratings", {})
    added = 0
    for r in records:
        if str(r["job_id"]) not in ratings:
            ratings[str(r["job_id"])] = {
                "title": r["title"],
                "company": r["company"],
                "relevance": None,
                "violations": None,
            }
            added += 1
    doc = {
        "instructions": (
            "relevance: 0 not relevant, 1 weak, 2 good, 3 excellent (your own judgement of the job "
            "for you, not the app's score). violations: optional list of preferences this job really "
            "breaks, among location, work_mode, contract, salary, deal_breakers (use [] for none); "
            "leave null to skip."
        ),
        "ratings": ratings,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return added


# -- the bundled regression set ---------------------------------------------------------------
JOB_DEFAULTS = {
    "title": "Poste",
    "description_text": "",
    "location": None,
    "remote_mode": None,
    "employment_type": None,
    "salary_min": None,
    "salary_max": None,
    "salary_currency": None,
    "salary_period": None,
    "confidence": "high",
}


@dataclass
class CaseResult:
    skill_total: int = 0
    skill_ok: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    uncertain_total: int = 0
    uncertain_ok: int = 0
    rule_total: int = 0
    rule_ok: int = 0
    failures: list[str] | None = None


def run_cases(data: dict) -> CaseResult:
    """Deterministic parts only (skill evidence, preference statuses, keyword deal-breakers), on
    cases written and labelled by the author. A regression guard and a sanity check, not a measure
    of how well the score ranks real jobs: that needs your ratings (`report`)."""
    profile = Profile.model_validate(data["profile"])
    res = CaseResult(failures=[])
    for case in data["cases"]:
        job = SimpleNamespace(**{**JOB_DEFAULTS, **case["job"]})
        want = case.get("expect", {})

        req = case.get("requirements", {})
        cov = skill_coverage(req.get("required", []), req.get("nice", []), profile)
        got: dict[str, str] = {m.skill: m.level for m in [*cov.required_matched, *cov.nice_matched]}
        for s in [*cov.required_undocumented, *cov.nice_undocumented]:
            got[s] = "contradicted" if s in cov.contradicted else "undocumented"
        for skill, expected in want.get("skills", {}).items():
            res.skill_total += 1
            if got.get(skill) == expected:
                res.skill_ok += 1
            else:
                res.failures.append(
                    f"{case['id']}: skill {skill}: expected {expected}, got {got.get(skill)}"
                )

        checks = check_preferences(job, profile.preferences)
        mismatch = {c.key for c in checks if c.status == "mismatch"}
        uncertain = {c.key for c in checks if c.status == "uncertain"}
        expected_mismatch = set(want.get("penalties", []))
        res.tp += len(mismatch & expected_mismatch)
        res.fp += len(mismatch - expected_mismatch)
        res.fn += len(expected_mismatch - mismatch)
        if mismatch != expected_mismatch:
            res.failures.append(
                f"{case['id']}: penalties expected {sorted(expected_mismatch)}, got {sorted(mismatch)}"
            )
        if "uncertain" in want:
            res.uncertain_total += 1
            if uncertain == set(want["uncertain"]):
                res.uncertain_ok += 1
            else:
                res.failures.append(
                    f"{case['id']}: uncertain expected {sorted(want['uncertain'])}, got {sorted(uncertain)}"
                )

        if "deal_breaker_rule" in want:
            res.rule_total += 1
            hits = sorted(d for d, _ in rule_deal_breakers(job, profile.preferences.deal_breakers))
            if hits == sorted(want["deal_breaker_rule"]):
                res.rule_ok += 1
            else:
                res.failures.append(
                    f"{case['id']}: deal-breaker rule expected {want['deal_breaker_rule']}, got {hits}"
                )
    return res


def format_cases(res: CaseResult, n_cases: int) -> str:
    prec = res.tp / (res.tp + res.fp) if res.tp + res.fp else None
    rec = res.tp / (res.tp + res.fn) if res.tp + res.fn else None
    lines = [
        f"Regression cases (author-labelled, deterministic parts only): {n_cases}",
        f"Skill evidence level correct:   {res.skill_ok}/{res.skill_total}",
        f"Penalties  precision {_fmt(prec)}  recall {_fmt(rec)}  (false penalties: {res.fp}, missed: {res.fn})",
        f"Uncertain statuses correct:     {res.uncertain_ok}/{res.uncertain_total}",
        f"Keyword deal-breakers correct:  {res.rule_ok}/{res.rule_total}",
    ]
    lines += [f"  FAIL {f}" for f in res.failures or []]
    return "\n".join(lines)


# -- command line -----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluate", description=__doc__.split("\n")[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("template", "report"):
        p = sub.add_parser(name)
        p.add_argument("--db", type=Path, default=settings.db_path, help="SQLite file (read-only)")
        p.add_argument("--labels", type=Path, default=DEFAULT_LABELS)
    cases = sub.add_parser("cases")
    cases.add_argument("--file", type=Path, default=DEFAULT_CASES)
    args = parser.parse_args(argv)

    if args.command == "cases":
        data = json.loads(args.file.read_text(encoding="utf-8"))
        res = run_cases(data)
        print(format_cases(res, len(data["cases"])))
        return 1 if res.failures else 0

    records, skipped = load_records(args.db)
    if skipped:
        print(
            f"({skipped} stored score(s) come from an older scoring and are ignored: score those jobs again)"
        )
    if args.command == "template":
        added = write_template(records, args.labels)
        print(
            f"{len(records)} scored job(s); {added} added to {args.labels}. Fill in 'relevance' (0-3)."
        )
        return 0
    if not args.labels.exists():
        print(f"No labels file at {args.labels}. Run: python -m app.evaluate template")
        return 2
    cfg = load_match_config()
    print(build_report(records, load_labels(args.labels), (cfg.cosine_low, cfg.cosine_high)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
