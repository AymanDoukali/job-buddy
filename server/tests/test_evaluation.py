import json
import sqlite3

import pytest

from app.config import settings
from app.evaluate import (
    DEFAULT_CASES,
    build_report,
    format_cases,
    load_labels,
    load_records,
    main,
    run_cases,
    write_template,
)
from app.matching import evaluation as ev
from app.matching.scoring import WEIGHTS, combine
from tests.test_matching_api import PROFILE, FakeAI, post, save_job, save_profile


# -- metrics ----------------------------------------------------------------------------------
def test_ranks_share_the_average_rank_of_ties():
    assert ev.ranks([10, 20, 20, 30]) == [1, 2.5, 2.5, 4]


def test_spearman_perfect_reversed_and_constant():
    assert ev.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert ev.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # Every score saturated at 100: the correlation is undefined, not "perfect" or "zero".
    assert ev.spearman([100, 100, 100, 100], [0, 1, 2, 3]) is None
    assert ev.spearman([1, 2], [1, 2]) is None  # too few points


def test_pairwise_accuracy_counts_ties_as_half_and_skips_equal_ratings():
    acc, pairs = ev.pairwise_accuracy([90, 70, 50], [3, 2, 1])
    assert (acc, pairs) == (1.0, 3)
    acc, pairs = ev.pairwise_accuracy([50, 50, 10], [3, 2, 2])
    assert pairs == 2 and acc == pytest.approx(
        (0.5 + 1.0) / 2
    ) 
    assert ev.pairwise_accuracy([1, 2], [1, 1]) == (None, 0)


def test_saturation_error_lists_and_means():
    assert ev.saturation_rate([0, 3, 50, 96, 100]) == {"low": 0.4, "high": 0.4}
    fp, fn = ev.error_lists([80, 70, 30, 90], [0, 1, 3, 3])
    assert fp == [0, 1] and fn == [2]
    assert ev.mean_by_rating([10, 30, 80], [0, 0, 3]) == {0: 20, 3: 80}


def test_penalty_accuracy():
    got = ev.penalty_accuracy(
        [{"contract"}, {"salary"}, set()], [{"contract"}, set(), {"location"}]
    )
    assert (got["tp"], got["fp"], got["fn"]) == (1, 1, 1)
    assert got["precision"] == 0.5 and got["recall"] == 0.5


def test_recommended_bounds_avoid_saturation_by_construction():
    cosines = [0.30, 0.32, 0.34, 0.50, 0.52, 0.54]
    ratings = [0, 1, 0, 3, 3, 3]
    rec = ev.recommend_bounds(cosines, ratings)
    low, high = rec["cosine_low"], rec["cosine_high"]
    assert (rec["median_irrelevant"], rec["median_excellent"]) == (0.32, 0.52)

    def score(c):
        return 100 * (c - low) / (high - low)

    assert score(0.32) == pytest.approx(10, abs=0.5) and score(0.52) == pytest.approx(85, abs=0.5)
    assert 0 < score(0.54) < 100 and score(0.30) > 0  # headroom at both ends
    # Not enough jobs per group, or excellent jobs are not closer than irrelevant ones.
    assert ev.recommend_bounds([0.3, 0.5], [0, 3]) is None
    assert ev.recommend_bounds([0.5, 0.5, 0.5, 0.3, 0.3, 0.3], [0, 0, 0, 3, 3, 3]) is None


def test_base_score_matches_the_scoring_module():
    parts = {"similarity": 80, "coverage": None, "rubric": 60}
    assert round(ev.base_score(parts, WEIGHTS)) == combine(parts, []).base
    assert ev.base_score({"similarity": None}, WEIGHTS) is None


def test_weight_search_prefers_the_informative_component_and_keeps_every_weight():
    ratings = [0, 1, 2, 3, 0, 1, 2, 3]
    noisy_coverage = [50, 10, 90, 30, 70, 20, 80, 40]
    parts = [
        {"similarity": 50, "coverage": c, "rubric": 10 + 25 * r}  # only the AI part tracks ratings
        for c, r in zip(noisy_coverage, ratings, strict=True)
    ]
    res = ev.weight_search(parts, ratings, WEIGHTS)
    best_rho, best_w = res["best"][0]
    assert best_rho > res["current"]
    assert best_w["rubric"] == max(best_w.values()) == 0.8
    assert all(w >= 0.1 for w in best_w.values()) and sum(best_w.values()) == pytest.approx(1.0)


# -- the bundled regression set -------------------------------------------------------------------
def test_bundled_cases_all_pass_and_cover_the_known_traps():
    data = json.loads(DEFAULT_CASES.read_text(encoding="utf-8"))
    res = run_cases(data)
    assert res.failures == [], "\n".join(res.failures)
    assert (res.fp, res.fn) == (0, 0)  # no false penalty, no missed one
    assert res.skill_total >= 15 and res.rule_total == 3
    text = format_cases(res, len(data["cases"]))
    assert "Penalties  precision 1.00  recall 1.00" in text


def test_cases_command_exit_code(capsys):
    assert main(["cases"]) == 0
    assert "Regression cases" in capsys.readouterr().out


# -- report, on stored matches ---------------------------------------------------------------------
def synthetic(n=24):
    """Rated jobs whose coverage and cosine track the rating; the AI part is noisy."""
    records, labels = [], {}
    for i in range(n):
        rating = i % 4
        cosine = 0.30 + 0.07 * rating + 0.005 * (i % 3)
        records.append(
            {
                "job_id": i + 1,
                "title": f"Job {i + 1}",
                "company": "Acme",
                "score": 20 + 20 * rating + (i % 3),
                "parts": {
                    "similarity": 20 * rating + 5,
                    "coverage": 25 * rating,
                    "rubric": 40 + (i % 5) * 10,
                },
                "cosine": cosine,
                "saturated": None,
                "mismatches": {"contract"} if i % 8 == 0 else set(),
                "uncertain": set(),
                "capped": False,
            }
        )
        labels[i + 1] = {"relevance": rating, "violations": ["contract"] if i % 8 == 0 else []}
    return records, labels


def test_report_sections_and_numbers():
    records, labels = synthetic()
    text = build_report(records, labels, (0.3, 0.7))
    for section in (
        "Ranking quality",
        "Saturation",
        "Errors",
        "Penalties",
        "Overlap",
        "Calibration",
    ):
        assert section in text
    assert "Rated jobs with a current score: 24" in text
    assert "Precision 1.00   Recall 1.00" in text
    assert "cosine_low:" in text and "cosine_high:" in text
    assert "WARNING" not in text  # 24 >= 20 rated jobs
    # Fewer than the weight-tuning minimum: it must not push a weight change.
    assert "Keep the current weights" in text


def test_report_refuses_to_conclude_from_almost_nothing():
    records, labels = synthetic(2)
    assert "Not enough rated jobs" in build_report(records, labels, (0.3, 0.7))
    records, labels = synthetic(8)
    assert "WARNING: fewer than 20" in build_report(records, labels, (0.3, 0.7))


def test_report_flags_overlapping_components():
    records, labels = synthetic()
    for r in records:  # coverage and similarity now say exactly the same thing
        r["parts"]["similarity"] = r["parts"]["coverage"]
    assert "they may be repeating each other" in build_report(records, labels, (0.3, 0.7))


def test_labels_template_never_overwrites_ratings(tmp_path):
    path = tmp_path / "labels.json"
    records = [
        {"job_id": 1, "title": "A", "company": "X"},
        {"job_id": 2, "title": "B", "company": ""},
    ]
    assert write_template(records, path) == 2
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["ratings"]["1"]["relevance"] = 3
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert write_template([*records, {"job_id": 3, "title": "C", "company": ""}], path) == 1
    assert load_labels(path) == {1: doc["ratings"]["1"]}  # only rated ones are used, rating kept


# -- on a real stored match, through the API --------------------------------------------------
def test_records_are_read_from_the_database_read_only(client, tmp_path):
    client.app.state.ai = FakeAI()
    save_profile(client, PROFILE)
    job_id = save_job(client)
    assert post(client, f"/jobs/{job_id}/match").status_code == 200

    records, skipped = load_records(settings.db_path)
    assert skipped == 0 and len(records) == 1
    r = records[0]
    assert r["job_id"] == job_id and set(r["parts"]) == {"similarity", "coverage", "rubric"}
    assert r["cosine"] is not None and r["mismatches"] == set()

    # Read-only: the connection used cannot write.
    con = sqlite3.connect(f"file:{settings.db_path.as_posix()}?mode=ro", uri=True)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM job_matches")
    con.close()

    # Rows written by an older scoring are skipped and counted.
    con = sqlite3.connect(settings.db_path)
    con.execute("UPDATE job_matches SET scoring_version = 1")
    con.commit()
    con.close()
    assert load_records(settings.db_path) == ([], 1)


def test_report_command_needs_labels(client, tmp_path, capsys):
    labels = tmp_path / "none.json"
    assert main(["report", "--db", str(settings.db_path), "--labels", str(labels)]) == 2
    assert "template" in capsys.readouterr().out
