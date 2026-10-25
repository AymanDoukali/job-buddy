from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.config import MatchConfig
from app.matching import embeddings
from app.matching.normalize import contains_term, fold, is_negated, quote_supported
from app.matching.preferences import (
    check_preferences,
    contract_kinds,
    rule_deal_breakers,
    settle_location,
    yearly,
)
from app.matching.schemas import PrefCheck
from app.matching.scoring import DEAL_BREAKER_CAP, MAX_PENALTY, combine, verdict_for
from app.matching.skills import canon, skill_coverage, split_skills
from app.matching.texts import experience_months, profile_items
from app.profile_schema import Experience, Preferences, Profile, Project, SkillGroup


def job(**kw):
    base = dict(
        title="Ingénieur IA",
        description_text="",
        location=None,
        remote_mode=None,
        employment_type=None,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_period=None,
        confidence="high",
    )
    return SimpleNamespace(**{**base, **kw})


def check(checks, key):
    return next(c for c in checks if c.key == key)


# -- normalize --------------------------------------------------------------------------------
def test_fold_and_token_match():
    assert fold("  Île-de-France  ") == "ile-de-france"
    assert contains_term("c, c++ and rust", "c++")
    assert not contains_term("javascript", "java")
    assert contains_term("experience en python.", "python")


def test_negation_reaches_a_few_words_and_stops_at_contrast():
    def neg(sentence, term):
        f = fold(sentence)
        return is_negated(f, f.index(term))

    assert neg("Pas d'expérience en Kubernetes", "kubernetes")
    assert neg("Worked without any Docker", "docker")
    assert not neg("Pas de Java mais du Python", "python")  # "mais" ends the negation
    assert not neg("Used Kubernetes daily", "kubernetes")


def test_quote_supported_is_exact_or_nearly_but_never_invented():
    source = "Développement d'applications LLM avec FastAPI et mise en production sur Azure"
    assert quote_supported("développement d'applications LLM", source)
    assert not quote_supported(
        "mise en production sur Azure avec Docker Kubernetes et Terraform", source
    )
    assert quote_supported(
        "Développement des applications LLM avec FastAPI et mise en production", source
    )
    assert not quote_supported("Led a team of ten engineers at Google", source)
    assert not quote_supported("", source)
    assert not quote_supported("Kubernetes", source)  # short quotes must appear whole


# -- skills -----------------------------------------------------------------------------------
PROFILE = Profile(
    summary="Ingénieur IA passionné par le NLP",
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


def levels(cov):
    return {m.skill: m.level for m in [*cov.required_matched, *cov.nice_matched]}


def test_canon_aliases_both_directions():
    assert canon("Kubernetes") == canon("K8s") == "kubernetes"
    assert canon("apprentissage automatique") == canon("Machine Learning")
    assert split_skills(["Python, SQL", "sql"]) == ["Python", "SQL"]


def test_evidence_levels_from_strongest_to_none():
    cov = skill_coverage(
        ["Kubernetes", "Python", "SQL", "NLP", "CI/CD", "Rust"],
        ["Retrieval Augmented Generation"],
        PROFILE,
    )
    assert levels(cov) == {
        "Kubernetes": "demonstrated",  # k8s in an experience's skills
        "Python": "demonstrated",  # experience beats the skills group
        "SQL": "listed",  # only declared in a skills group
        "NLP": "mentioned",  # only in the summary
        "CI/CD": "demonstrated",  # in a bullet
        "Retrieval Augmented Generation": "demonstrated",  # RAG listed on a project
    }
    python = next(m for m in cov.required_matched if m.skill == "Python")
    assert python.evidence_ids[0] == "exp1" and "sg1" in python.evidence_ids
    ci = next(m for m in cov.required_matched if m.skill == "CI/CD")
    assert "CI/CD" in ci.snippet and ci.evidence_ids == ["exp1"]
    assert cov.required_undocumented == ["Rust"] and cov.contradicted == []


def test_coverage_score_weights_evidence_strength():
    full = skill_coverage(["Python"], [], PROFILE)
    listed = skill_coverage(["SQL"], [], PROFILE)
    mentioned = skill_coverage(["NLP"], [], PROFILE)
    none = skill_coverage(["Rust"], [], PROFILE)
    assert (full.score, listed.score, mentioned.score, none.score) == (100, 85, 50, 0)
    # required counts 1, nice-to-have 0.35: one demonstrated required + one undocumented nice
    assert skill_coverage(["Python"], ["Rust"], PROFILE).score == round(100 * 1 / 1.35)


def test_coverage_none_when_job_lists_no_skills():
    assert skill_coverage([], [], PROFILE).score is None


def test_negated_mentions_do_not_count_and_are_reported_as_contradicted():
    p = Profile(
        experiences=[
            Experience(
                id="e",
                bullets=[
                    "Pas d'expérience en Kubernetes mais Docker au quotidien",
                    "Worked without Terraform",
                ],
            )
        ]
    )
    cov = skill_coverage(["Kubernetes", "Docker", "Terraform", "Ansible"], [], p)
    assert levels(cov) == {"Docker": "demonstrated"}
    assert set(cov.contradicted) == {"Kubernetes", "Terraform"}  # the profile says it lacks them
    assert "Ansible" in cov.required_undocumented and "Ansible" not in cov.contradicted


def test_ambiguous_short_names_need_case_and_a_technical_neighbour():
    noise = Profile(
        summary="J'ai appris vite. Let's go to the market. Équipe R&D. Plan C en cas de besoin.",
        experiences=[Experience(id="e", bullets=["Go live du projet", "Gestion de la rest area"])],
    )
    cov = skill_coverage(["Go", "R", "AI", "C"], [], noise)
    assert cov.required_undocumented == ["Go", "R", "AI", "C"]  # none of that is technology

    real = Profile(
        experiences=[
            Experience(
                id="e",
                bullets=[
                    "Analyses statistiques avec Python, R et SQL",
                    "Service développé en Go avec Docker",
                    "Chef de projet AI Engineer sur des modèles LLM",
                ],
            )
        ]
    )
    assert levels(skill_coverage(["R", "Go", "AI"], [], real)) == {
        "R": "demonstrated",
        "Go": "demonstrated",
        "AI": "demonstrated",
    }


def test_ambiguous_names_in_skills_lists_match_only_the_whole_entry():
    listed = Profile(skills=[SkillGroup(id="g", name="", items=["R", "Go, C"])])
    assert levels(skill_coverage(["R", "Go", "C"], [], listed)) == {
        "R": "listed",
        "Go": "listed",
        "C": "listed",
    }
    not_listed = Profile(skills=[SkillGroup(id="g", name="", items=["Go-to-market", "R&D"])])
    assert skill_coverage(["Go", "R"], [], not_listed).required_undocumented == ["Go", "R"]


def test_whole_token_matching_avoids_substring_false_positives():
    p = Profile(skills=[SkillGroup(id="g", name="", items=["JavaScript", "Spark Plug design"])])
    cov = skill_coverage(["Java", "Spark"], [], p)
    assert cov.required_undocumented == ["Java", "Spark"]


# -- preferences ------------------------------------------------------------------------------
def test_location():
    prefs = Preferences(locations=["Nancy", "Île-de-France"])
    assert check(check_preferences(job(location="Nancy (54)"), prefs), "location").status == "ok"
    assert check(check_preferences(job(remote_mode="remote"), prefs), "location").status == "ok"
    # A city inside a region cannot be decided by text: uncertain, left for the AI.
    nanterre = check(check_preferences(job(location="Nanterre"), prefs), "location")
    assert (nanterre.status, nanterre.penalty) == ("uncertain", 0)
    assert check(check_preferences(job(), prefs), "location").status == "unknown"
    assert check(check_preferences(job(), Preferences()), "location").status == "n/a"


def test_ai_location_verdicts_are_penalised_less_and_only_with_stated_presence():
    prefs = Preferences(locations=["Nancy"])

    def pending(j):
        return check(check_preferences(j, prefs), "location")

    onsite = job(location="Lyon", remote_mode="onsite")
    settled = settle_location(pending(onsite), onsite, "no_match")
    assert (settled.status, settled.penalty, settled.basis) == ("mismatch", 8, "ai")
    silent = job(location="Lyon")  # the posting does not say presence is required
    settled = settle_location(pending(silent), silent, "no_match")
    assert (settled.status, settled.penalty) == ("uncertain", 0)
    assert settle_location(pending(silent), silent, "match").status == "ok"
    assert settle_location(pending(silent), silent, "unknown").status == "uncertain"
    guessed = job(location="Lyon", remote_mode="onsite", confidence="low")
    assert settle_location(pending(guessed), guessed, "no_match").penalty == 0


def test_work_mode_and_contract_penalise_only_confirmed_mismatches():
    prefs = Preferences(remote_modes=["hybrid", "remote"], contract_types=["CDI"])
    c = check_preferences(job(remote_mode="onsite", employment_type="CDD"), prefs)
    assert (check(c, "work_mode").status, check(c, "work_mode").penalty) == ("mismatch", 10)
    assert (check(c, "contract").status, check(c, "contract").penalty) == ("mismatch", 15)
    assert check(c, "contract").basis == "rule"
    c = check_preferences(job(remote_mode="hybrid", employment_type="CDI temps plein"), prefs)
    assert check(c, "work_mode").status == check(c, "contract").status == "ok"
    assert (
        check(check_preferences(job(employment_type="Full-time"), prefs), "contract").status
        == "unknown"
    )


def test_guessed_fields_never_cost_points():
    prefs = Preferences(remote_modes=["remote"], contract_types=["CDI"], min_salary=45000)
    guessed = job(
        confidence="low",
        remote_mode="onsite",
        employment_type="CDD",
        salary_max=20000,
        salary_period="year",
    )
    for c in check_preferences(guessed, prefs):
        if c.key in ("work_mode", "contract", "salary"):
            assert (c.status, c.penalty) == ("uncertain", 0), c.key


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
        check(ok, "salary").status == "ok" and "bottom of the range" in check(ok, "salary").detail
    )
    near = check_preferences(job(salary_min=41000, salary_max=42000, salary_period="year"), prefs)
    assert (check(near, "salary").status, check(near, "salary").penalty) == ("mismatch", 15)
    far = check_preferences(job(salary_max=3000, salary_period="month"), prefs)  # 36 000 / year
    assert check(far, "salary").penalty == 25
    assert check(check_preferences(job(), prefs), "salary").status == "unknown"
    usd = check_preferences(
        job(salary_max=90000, salary_currency="USD", salary_period="year"), prefs
    )
    assert check(usd, "salary").status == "unknown"  # no currency conversion


def test_keyword_deal_breakers_need_an_unnegated_mention_in_the_posting():
    db = ["astreinte", "Poste sans réelle dimension technique (conception / développement)"]
    hit = job(description_text="Missions variées. Astreinte une semaine sur deux. Télétravail.")
    assert rule_deal_breakers(hit, db) == [("astreinte", "Astreinte une semaine sur deux.")]
    assert rule_deal_breakers(job(description_text="Pas d'astreinte, jamais."), db) == []
    assert rule_deal_breakers(job(description_text="Nous développons des API."), db) == []
    # A long descriptive deal-breaker is never matched by words: only a quoting AI can raise it.
    assert rule_deal_breakers(job(description_text=db[1]), db) == []


# -- scoring ----------------------------------------------------------------------------------
def test_combine_weights_and_redistribution():
    c = combine({"similarity": 80, "coverage": 60, "rubric": 70}, [])
    assert c.base == c.score == round(80 * 0.25 + 60 * 0.35 + 70 * 0.40)
    assert (c.penalty, c.capped, c.weights_adjusted, c.notes) == (0, False, False, [])
    assert round(sum(x.weight for x in c.components), 3) == 1.0
    assert round(sum(x.points for x in c.components)) == c.base  # points add up to the base


def test_unavailable_components_are_disclosed_and_reweighted():
    c = combine(
        {"similarity": 80, "coverage": None, "rubric": 60},
        [],
        {"coverage": "the posting lists no specific skills"},
    )
    assert c.base == round((80 * 0.25 + 60 * 0.40) / 0.65)
    cov = next(x for x in c.components if x.key == "coverage")
    assert (cov.available, cov.weight, cov.default_weight, cov.points) == (False, 0.0, 0.35, 0.0)
    assert c.weights_adjusted
    assert "Skill coverage is unavailable (the posting lists no specific skills)." in c.notes
    assert any("reweighted" in n and "38.5%" in n and "61.5%" in n for n in c.notes)


def test_only_confirmed_mismatches_cost_points_and_cap():
    mismatch = PrefCheck(key="contract", status="mismatch", detail="", penalty=15)
    uncertain = PrefCheck(key="salary", status="uncertain", detail="", penalty=15)
    c = combine({"rubric": 90}, [mismatch, uncertain])
    assert (c.penalty, c.score) == (
        15,
        75,
    )  # the uncertain one is ignored even if it carries points
    four = combine({"rubric": 90}, [mismatch] * 4)
    assert (four.base, four.penalty, four.score, four.capped) == (90, MAX_PENALTY, 50, False)

    cap = PrefCheck(key="deal_breakers", status="mismatch", detail="", caps_score=True)
    c = combine({"rubric": 90}, [cap])
    assert (c.score, c.capped, c.cap, c.score_before_cap) == (DEAL_BREAKER_CAP, True, 25, 90)
    maybe = PrefCheck(key="deal_breakers", status="uncertain", detail="", caps_score=True)
    c = combine({"rubric": 90}, [maybe])
    assert (c.score, c.capped, c.cap) == (90, False, None)  # an unconfirmed claim never caps
    assert [verdict_for(s) for s in (80, 65, 45, 10)] == ["strong", "good", "partial", "weak"]


# -- texts and embeddings helpers -------------------------------------------------------------
def test_profile_items_exclude_identity_and_do_not_embed_the_skills_list():
    p = PROFILE.model_copy(deep=True)
    p.identity.full_name = "Secret Name"
    p.identity.email = "secret@example.com"
    items = profile_items(p)
    assert {i.id for i in items} >= {"summary", "exp1", "p1", "skills"}
    assert "Secret" not in " ".join(i.text for i in items) + " ".join(i.label for i in items)
    # The bare keyword list is shown to the AI but not embedded: coverage already counts it.
    assert {i.id for i in items if i.embed} == {"summary", "exp1", "p1"}


def test_experience_months_counts_overlap_once_and_can_be_restricted():
    p = Profile(
        experiences=[
            Experience(id="a", start="2024-01", end="2024-06"),
            Experience(id="b", start="2024-05", end="2024-08"),
            Experience(id="c", start="2025-01", end=None),
        ]
    )
    today = date(2025, 3, 15)
    assert experience_months(p, today=today) == 8 + 3  # Jan-Aug 2024, Jan-Mar 2025
    assert experience_months(p, today=today, only_ids={"c"}) == 3
    assert experience_months(p, today=today, only_ids=set()) == 0


def test_cosine_mapping_is_configurable_and_reports_saturation():
    assert embeddings.cosine([1, 0], [1, 0]) == 1.0 and embeddings.cosine([1, 0], [0, 1]) == 0.0
    assert embeddings.cosine([0, 0], [1, 1]) == 0.0
    assert embeddings.cosine_to_score(0.1, 0.3, 0.7) == 0
    assert embeddings.cosine_to_score(0.9, 0.3, 0.7) == 100
    assert embeddings.cosine_to_score(0.5, 0.3, 0.7) == 50
    assert embeddings.cosine_to_score(0.5, 0.2, 0.9) == round(100 * 0.3 / 0.7)  # other bounds
    assert embeddings.saturation(0.85, 0.3, 0.7) == "high"
    assert embeddings.saturation(0.2, 0.3, 0.7) == "low"
    assert embeddings.saturation(0.5, 0.3, 0.7) is None


def test_match_config_validates_bounds():
    assert MatchConfig().cosine_low == 0.30 and MatchConfig().top_k == 3
    with pytest.raises(ValidationError):
        MatchConfig(cosine_low=0.7, cosine_high=0.3)
    with pytest.raises(ValidationError):
        MatchConfig(top_k=0)
