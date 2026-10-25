from datetime import date
from types import SimpleNamespace

from app.matching import embeddings
from app.matching.normalize import contains_term, fold
from app.matching.preferences import check_preferences, contract_kinds, yearly
from app.matching.schemas import PrefCheck
from app.matching.scoring import DEAL_BREAKER_CAP, MAX_PENALTY, combine, verdict_for
from app.matching.skills import canon, skill_coverage, split_skills
from app.matching.texts import experience_months, profile_items
from app.profile_schema import Experience, Preferences, Profile, Project, SkillGroup


def job(**kw):
    base = dict(
        location=None,
        remote_mode=None,
        employment_type=None,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_period=None,
    )
    return SimpleNamespace(**{**base, **kw})


def status(checks, key):
    return next(c for c in checks if c.key == key)


# -- normalize --------------------------------------------------------------------------------
def test_fold_and_token_match():
    assert fold("  Île-de-France  ") == "ile-de-france"
    assert contains_term("c, c++ and rust", "c++")
    assert not contains_term("javascript", "java")
    assert contains_term("experience en python.", "python")


# -- skills -----------------------------------------------------------------------------------
PROFILE = Profile(
    summary="Ingénieur IA",
    experiences=[
        Experience(
            id="exp1",
            title="AI Engineer",
            bullets=["Mise en place de pipelines CI/CD et d'une API REST avec FastAPI"],
            skills=["Python", "Docker", "k8s"],
        )
    ],
    projects=[Project(id="p1", name="Chatbot", skills=["LangChain", "RAG"])],
    skills=[SkillGroup(id="sg1", name="Langages", items=["Python (pandas)", "SQL", "Go"])],
)


def test_canon_aliases_both_directions():
    assert canon("Kubernetes") == canon("K8s") == "kubernetes"
    assert canon("apprentissage automatique") == canon("Machine Learning")
    assert split_skills(["Python, SQL", "sql"]) == ["Python", "SQL"]


def test_coverage_matches_aliases_lists_and_text():
    cov = skill_coverage(
        ["Kubernetes", "Python", "CI/CD", "Rust"], ["Retrieval Augmented Generation"], PROFILE
    )
    matched = {m.skill: m for m in cov.required_matched}
    assert matched["Kubernetes"].via == "skill-list" and matched["Kubernetes"].evidence_ids == [
        "exp1"
    ]
    assert set(matched["Python"].evidence_ids) == {"exp1", "sg1"}  # "Python (pandas)" counts
    assert matched["CI/CD"].via == "text"  # only mentioned in a bullet
    assert cov.required_missing == ["Rust"]
    assert [m.skill for m in cov.nice_matched] == ["Retrieval Augmented Generation"]  # RAG alias
    # 3 of 4 required (one only by text, 0.85) + nice (weight 0.35): well under 100, well over 50
    assert 60 < cov.score < 95


def test_short_names_never_match_inside_sentences():
    p = Profile(summary="Let's go and take the rest of the AI day", experiences=[])
    cov = skill_coverage(["Go", "AI"], [], p)
    assert cov.required_missing == ["Go", "AI"]  # "go" / "ai" count only as listed skills
    assert skill_coverage(["Go"], [], PROFILE).required_matched[0].via == "skill-list"


def test_coverage_none_when_job_lists_no_skills():
    assert skill_coverage([], [], PROFILE).score is None


# -- preferences ------------------------------------------------------------------------------
def test_location():
    prefs = Preferences(locations=["Nancy", "Île-de-France"])
    assert status(check_preferences(job(location="Nancy (54)"), prefs), "location").status == "ok"
    assert status(check_preferences(job(remote_mode="remote"), prefs), "location").status == "ok"
    # A city inside a region cannot be decided by text: left for the AI.
    assert (
        status(check_preferences(job(location="Nanterre"), prefs), "location").status == "unknown"
    )
    assert status(check_preferences(job(), prefs), "location").status == "unknown"
    assert status(check_preferences(job(), Preferences()), "location").status == "n/a"


def test_work_mode_and_contract():
    prefs = Preferences(remote_modes=["hybrid", "remote"], contract_types=["CDI"])
    c = check_preferences(job(remote_mode="onsite", employment_type="CDD"), prefs)
    assert (status(c, "work_mode").status, status(c, "work_mode").penalty) == ("mismatch", 10)
    assert (status(c, "contract").status, status(c, "contract").penalty) == ("mismatch", 15)
    c = check_preferences(job(remote_mode="hybrid", employment_type="CDI temps plein"), prefs)
    assert status(c, "work_mode").status == status(c, "contract").status == "ok"
    c = check_preferences(job(employment_type="Full-time"), prefs)
    assert status(c, "contract").status == "unknown"


def test_contract_kinds_does_not_confuse_cdi_and_cdd():
    assert contract_kinds("Contrat à durée indéterminée") == {"CDI"}
    assert contract_kinds("Contrat à durée déterminée") == {"CDD"}
    assert contract_kinds("Stage de fin d'études") == {"Stage"}
    assert contract_kinds("Alternance / contrat d'apprentissage") == {"Alternance"}


def test_salary_conversion_and_comparison():
    assert (
        yearly(3500, "month") == 42000 and yearly(50000, None) == 50000 and yearly(30, None) is None
    )
    prefs = Preferences(min_salary=45000)
    ok = check_preferences(job(salary_min=40000, salary_max=50000, salary_period="year"), prefs)
    assert (
        status(ok, "salary").status == "ok" and "bottom of the range" in status(ok, "salary").detail
    )
    near = check_preferences(job(salary_min=41000, salary_max=42000, salary_period="year"), prefs)
    assert (status(near, "salary").status, status(near, "salary").penalty) == ("mismatch", 15)
    far = check_preferences(job(salary_max=3000, salary_period="month"), prefs)  # 36 000 / year
    assert status(far, "salary").penalty == 25
    assert status(check_preferences(job(), prefs), "salary").status == "unknown"
    usd = check_preferences(
        job(salary_max=90000, salary_currency="USD", salary_period="year"), prefs
    )
    assert status(usd, "salary").status == "unknown"  # no currency conversion


# -- scoring ----------------------------------------------------------------------------------
def test_combine_weights_and_redistribution():
    score, base, penalty, capped, comps = combine(
        {"similarity": 80, "coverage": 60, "rubric": 70}, []
    )
    assert base == score == round(80 * 0.25 + 60 * 0.35 + 70 * 0.40) and (penalty, capped) == (
        0,
        False,
    )
    assert round(sum(c.weight for c in comps), 3) == 1.0
    # A missing part hands its weight to the others instead of counting as zero.
    _, base, *_, comps = combine({"similarity": 80, "coverage": None, "rubric": 60}, [])
    assert base == round((80 * 0.25 + 60 * 0.40) / 0.65)
    assert next(c for c in comps if c.key == "coverage").weight == 0.0


def test_combine_penalties_and_deal_breaker_cap():
    checks = [PrefCheck(key="contract", status="mismatch", detail="", penalty=15)] * 4
    score, base, penalty, capped, _ = combine({"rubric": 90}, checks)
    assert (base, penalty, score, capped) == (90, MAX_PENALTY, 50, False)
    breaker = PrefCheck(key="deal_breakers", status="mismatch", detail="", caps_score=True)
    score, _, _, capped, _ = combine({"rubric": 90}, [breaker])
    assert (score, capped) == (DEAL_BREAKER_CAP, True)
    assert [verdict_for(s) for s in (80, 65, 45, 10)] == ["strong", "good", "partial", "weak"]


# -- texts and embeddings helpers -------------------------------------------------------------
def test_profile_items_exclude_identity_and_cover_sections():
    p = PROFILE.model_copy(deep=True)
    p.identity.full_name = "Secret Name"
    p.identity.email = "secret@example.com"
    items = profile_items(p)
    assert {i.id for i in items} >= {"summary", "exp1", "p1", "skills"}
    assert "Secret" not in " ".join(i.text for i in items) + " ".join(i.label for i in items)


def test_experience_months_counts_overlap_once():
    p = Profile(
        experiences=[
            Experience(id="a", start="2024-01", end="2024-06"),
            Experience(id="b", start="2024-05", end="2024-08"),
            Experience(id="c", start="2025-01", end=None),
        ]
    )
    # Jan-Aug 2024 = 8 months; Jan 2025 to Mar 2025 (inclusive) = 3 months
    assert experience_months(p, today=date(2025, 3, 15)) == 11


def test_cosine_mapping():
    assert embeddings.cosine([1, 0], [1, 0]) == 1.0 and embeddings.cosine([1, 0], [0, 1]) == 0.0
    assert embeddings.cosine([0, 0], [1, 1]) == 0.0
    assert embeddings.cosine_to_score(0.1) == 0 and embeddings.cosine_to_score(0.9) == 100
    assert embeddings.cosine_to_score(0.5) == 50
