"""Proposals: profile -> value, fitted to the control. No AI anywhere."""

import pytest

from app.apply.options import candidates, choose, level_candidates
from app.apply.plan import build_plan
from app.apply.rules import split_name
from app.apply.schemas import FormField
from app.profile_schema import Profile

PROFILE = Profile.model_validate(
    {
        "identity": {
            "full_name": "Camille DUPONT",
            "email": "camille@example.com",
            "phone": "+33 6 00 00 00 00",
            "location": "78140 Vélizy-Villacoublay, France",
            "links": [
                {"label": "LinkedIn", "url": "https://www.linkedin.com/in/camille"},
                {"label": "GitHub", "url": "https://github.com/camille"},
                {"label": "Portfolio", "url": "https://camille.example.com"},
            ],
        },
        "experiences": [
            {
                "id": "e1",
                "company": "Acme Corp",
                "title": "Data Engineer",
                "start": "2023-09",
                "end": None,
            },
            {
                "id": "e2",
                "company": "Old Inc",
                "title": "Intern",
                "start": "2022-01",
                "end": "2022-07",
            },
        ],
        "education": [
            {
                "id": "d1",
                "school": "Université de Test",
                "degree": "Master",
                "field": "Informatique",
                "start": "2021-09",
                "end": "2023-06",
            },
        ],
        "languages": [
            {"name": "Français", "level": "Natif"},
            {"name": "Anglais", "level": "Avancé (C1 - IELTS 7.5/9)"},
        ],
        "preferences": {
            "min_salary": 45000,
            "salary_currency": "EUR",
            "salary_period": "year",
            "notice_period": "Disponible dès mars",
        },
    }
)


def field(label="", kind="text", **kw) -> FormField:
    return FormField(id=kw.pop("id", "f0"), kind=kind, label=label, **kw)


def plan(*fields, company="Globex", profile=PROFILE):
    return {p.id: p for p in build_plan(list(fields), profile, company, 3).proposals}


def one(label="", kind="text", **kw):
    return plan(field(label, kind, id="x", **kw))["x"]


# ------------------------------------------------------- the real form from the user's screenshot


def test_the_french_career_form_is_filled_from_the_profile():
    out = plan(
        field("Prénom", id="a", required=True),
        field("Nom", id="b", required=True),
        field("Email", "email", id="c"),
        field("Téléphone", "tel", id="d"),
        field("Votre CV - Format : PDF, doc, jpg, png | max : 2 Mo", "file", id="e"),
    )
    assert (out["a"].value, out["a"].status) == ("Camille", "ready")
    assert (out["b"].value, out["b"].status) == ("DUPONT", "ready")
    assert (out["c"].value, out["c"].status) == ("camille@example.com", "ready")
    assert (out["d"].value, out["d"].status) == ("+33 6 00 00 00 00", "ready")
    assert out["e"].status == "needs_input"  # no tailored CV for this job yet
    assert "CV tab" in out["e"].note
    assert out["a"].source == "identity.full_name"
    assert out["c"].source == "identity.email"


# -------------------------------------------------------------------------- names


@pytest.mark.parametrize(
    ("full", "expected"),
    [
        ("Ayman DOUKALI", ("Ayman", "DOUKALI", True)),
        ("Jean-Pierre Martin", ("Jean-Pierre", "Martin", True)),
        ("Anne Marie De La Cruz", ("Anne", "Marie De La Cruz", False)),
        ("Prénom MARTIN DUPONT", ("Prénom", "MARTIN DUPONT", True)),
        ("Madonna", ("Madonna", "", False)),
    ],
)
def test_split_name(full, expected):
    assert split_name(full) == expected


def test_an_uncertain_name_split_is_flagged_for_review():
    p = Profile.model_validate({"identity": {"full_name": "Anne Marie De La Cruz"}})
    out = plan(field("Prénom", id="a"), profile=p)["a"]
    assert (out.value, out.status) == ("Anne", "review")


def test_full_name_and_preferred_name():
    assert one("Full name").value == "Camille DUPONT"
    pref = one("What's the name you'd prefer us to use?")
    assert (pref.value, pref.status) == ("Camille", "review")


# -------------------------------------------------------------------------- location and links


def test_location_pieces():
    assert one("Ville").value == "Vélizy-Villacoublay"
    assert one("Code postal").value == "78140"
    assert one("Current location").value == "78140 Vélizy-Villacoublay, France"


def test_country_is_matched_against_the_options_of_the_page():
    out = one("Pays de résidence", "select", options=["Belgique", "France", "Suisse"])
    assert (out.value, out.status) == ("France", "review")
    en = one("Country", "select", options=["Belgium", "France", "Switzerland"])
    assert en.value == "France"


def test_an_option_list_without_the_country_asks_the_user():
    out = one("Pays de résidence", "select", options=["Belgique", "Suisse"])
    assert out.status == "needs_input"
    assert out.alternatives == ["Belgique", "Suisse"]


def test_links_come_from_the_profile_links():
    assert one("LinkedIn URL").value == "https://www.linkedin.com/in/camille"
    assert one("GitHub URL").value == "https://github.com/camille"
    assert one("Portfolio URL").value == "https://camille.example.com"
    assert one("Site web personnel").value == "https://camille.example.com"


def test_a_missing_link_is_asked_not_invented():
    p = Profile.model_validate({"identity": {"full_name": "A B", "links": []}})
    assert plan(field("LinkedIn", id="a"), profile=p)["a"].status == "needs_input"


# -------------------------------------------------------------------------- work, education, pay


def test_current_job_and_company():
    assert one("Current company").value == "Acme Corp"
    assert one("Poste actuel").value == "Data Engineer"
    assert one("Current company").status == "ready"


def test_without_a_current_job_the_latest_one_is_offered_for_review():
    p = Profile.model_validate(
        {
            "experiences": [
                {
                    "id": "e",
                    "company": "Old Inc",
                    "title": "Intern",
                    "start": "2022-01",
                    "end": "2022-07",
                }
            ]
        }
    )
    out = plan(field("Current company", id="a"), profile=p)["a"]
    assert (out.value, out.status) == ("Old Inc", "review")


def test_total_years_of_experience_only_for_general_questions():
    general = one("Combien d'années d'expérience avez-vous ?", "number")
    assert general.value is not None and general.value.isdigit()
    assert general.status == "review"
    specific = one("How many years of B2B SaaS Experience do you have?", "number")
    assert specific.status == "needs_input"
    assert one("Years of professional experience", "number").value == general.value


def test_education_and_degree_option():
    assert one("School").value == "Université de Test"
    deg = one(
        "Diplôme le plus élevé", "select", options=["Bac", "Bac+3", "Bac+5 / Master", "Doctorat"]
    )
    assert deg.value == "Bac+5 / Master"


def test_salary_is_converted_to_the_asked_period():
    assert one("Prétentions salariales (brut annuel)").value == "45000"
    month = one("Monthly salary expectation")
    assert month.value == "3750"
    assert month.status == "review"
    assert one("Salary expectation (per day)").status == "needs_input"


def test_notice_period_is_the_profile_text():
    out = one("Préavis / disponibilité")
    assert out.value == "Disponible dès mars"
    assert out.status == "review"


def test_language_level_matches_a_cefr_option():
    opts = ["A1 - Beginner", "B2 - Upper intermediate", "C1 - Advanced", "C2 - Native"]
    out = one("English level", "select", options=opts)
    assert out.value == "C1 - Advanced"
    fr = one(
        "Niveau de français", "select", options=["Débutant", "Intermédiaire", "Courant", "Natif"]
    )
    assert fr.value == "Natif"


def test_languages_spoken_ticks_the_matching_boxes():
    out = one(
        "Which languages do you speak?", "checkbox-group", options=["French", "English", "German"]
    )
    assert sorted(out.values) == ["English", "French"]
    assert out.status == "review"


def test_previous_employee_is_a_fact_about_the_profile():
    same = plan(
        field("Have you previously worked at Acme?", "radio", id="a", options=["Yes", "No"]),
        company="Acme",
    )["a"]
    assert (same.value, same.status) == ("Yes", "review")
    other = plan(
        field("Have you previously worked at Globex?", "radio", id="a", options=["Yes", "No"]),
        company="Globex",
    )["a"]
    assert other.value == "No"
    unknown = plan(
        field("Have you previously worked here?", "radio", id="a", options=["Oui", "Non"]),
        company=None,
    )["a"]
    assert unknown.status == "needs_input"


# ---------------------------------------------------------------- never guessed, never filled


def test_sensitive_questions_are_left_to_the_user():
    for label in (
        "Are you legally authorized to work in the EU?",
        "Date de naissance",
        "Gender",
        "Nationalité",
    ):
        out = one(label, "select", options=["Yes", "No"])
        assert out.status == "needs_input"
        assert out.sensitive is True
        assert out.value is None


def test_consent_is_never_pre_accepted():
    out = one("J'accepte la politique de confidentialité", "checkbox")
    assert out.status == "user_only"
    assert out.consent is True
    assert out.checked is None


def test_hard_skips_stay_skipped():
    out = one("Mot de passe", input_type="password")
    assert out.status == "skipped"
    assert out.skip == "password"
    assert one("Numéro de sécurité sociale").status == "skipped"


def test_unknown_and_open_questions_are_asked():
    assert one("Favourite colour").status == "needs_input"
    open_q = one("Pourquoi souhaitez-vous rejoindre notre entreprise ?", "textarea")
    assert open_q.status == "needs_input"
    assert open_q.ai == "draft"  # the AI can draft it, once the panel asks
    assert open_q.value is None


def test_already_filled_fields_are_offered_for_review_not_overwritten_silently():
    out = one("Prénom", has_value=True)
    assert out.status == "review"
    assert "already filled" in out.note


def test_an_answer_too_long_for_the_field_is_not_truncated():
    out = one("Ville", maxlength=5)  # "Vélizy-Villacoublay" does not fit
    assert out.status == "needs_input"
    assert "5 characters" in out.note


def test_a_number_field_gets_a_number_only():
    p = Profile.model_validate({"preferences": {"notice_period": "dès mars"}})
    out = plan(field("Préavis", "number", id="a"), profile=p)["a"]
    assert out.status == "needs_input"


def test_empty_profile_fields_are_asked():
    out = plan(field("Prénom", id="a"), field("Email", "email", id="b"), profile=Profile())
    assert out["a"].status == "needs_input"
    assert out["b"].status == "needs_input"


def test_the_plan_keeps_the_field_ids_and_the_profile_version():
    res = build_plan([field("Prénom", id="3:f0")], PROFILE, None, 7)
    assert res.profile_version == 7
    assert [p.id for p in res.proposals] == ["3:f0"]


# -------------------------------------------------------------------------- options


def test_choose_needs_exactly_one_fit():
    assert choose(["Oui", "Non"], candidates("Yes")) == "Oui"
    assert choose(["Yes, I consent", "No, I do not"], candidates("Yes")) == "Yes, I consent"
    assert choose(["Master 1", "Master 2"], ["master"]) is None  # ambiguous: left to the user
    assert choose(["A", "B"], ["c"]) is None


def test_short_country_codes_never_match_inside_a_longer_option():
    assert choose(["Pays de la Loire", "Île-de-France"], candidates("Germany")) is None
    assert choose(["DE", "FR"], candidates("France")) == "FR"


def test_level_wordings():
    assert "c1" in level_candidates("Avancé (C1 - IELTS 7.5/9)")
    assert "native" in level_candidates("Natif")


# -------------------------------------------------------------------------- API


def test_plan_endpoint(client):
    body = {
        "fields": [
            {"id": "0:f0", "kind": "text", "label": "Prénom"},
            {"id": "0:f1", "kind": "email", "label": "Email"},
            {"id": "0:f2", "kind": "text", "label": "Mot de passe", "input_type": "password"},
        ]
    }
    job = client.post(
        "/jobs",
        json={
            "source_url": "https://example.com/j/1",
            "canonical_url": "https://example.com/j/1",
            "site": "other",
            "title": "Dev",
            "company": "Globex",
            "description_text": "A job",
            "extractor": "heuristic",
            "confidence": "low",
        },
        headers=client.bearer,
    ).json()["job"]
    url = f"/jobs/{job['id']}/apply/plan"
    assert client.post(url, json=body).status_code == 401
    # no profile yet
    assert client.post(url, json=body, headers=client.bearer).status_code == 409
    assert (
        client.put(
            "/profile", json=PROFILE.model_dump(mode="json"), headers=client.bearer
        ).status_code
        == 200
    )
    res = client.post(url, json=body, headers=client.bearer)
    assert res.status_code == 200
    got = {p["id"]: p for p in res.json()["proposals"]}
    assert got["0:f0"]["value"] == "Camille"
    assert got["0:f1"]["value"] == "camille@example.com"
    assert got["0:f2"]["status"] == "skipped"
    assert client.post("/jobs/9999/apply/plan", json=body, headers=client.bearer).status_code == 404
