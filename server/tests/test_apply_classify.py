"""Form-field classification: rules only. The cases come from the real public forms of Greenhouse,
Lever and Teamtailor (labels, names, autocomplete tokens) plus typical French labels."""

import pytest

from app.apply.classify import classify_field, classify_form, fold, name_keys, skip_reason
from app.apply.schemas import FormField


def field(label="", kind="text", **kw) -> FormField:
    return FormField(id=kw.pop("id", "f0"), kind=kind, label=label, **kw)


def key(label="", kind="text", **kw) -> str:
    return classify_field(field(label, kind, **kw)).key


def test_fold_removes_accents_and_punctuation():
    assert fold("Prénom / Given-name *") == "prenom given name"
    assert fold("J’accepte") == "j accepte"


def test_name_keys_use_the_whole_name_and_the_last_bracket_part():
    assert name_keys("urls[LinkedIn]") == ["urlslinkedin", "linkedin"]
    assert name_keys("candidate[first_name]") == ["candidatefirstname", "firstname"]
    assert name_keys("legalNameSection_firstName") == ["legalnamesectionfirstname"]


# (label, kind, extra) -> expected key
STANDARD = [
    # Greenhouse
    ("First Name", "text", {"element_id": "first_name"}, "identity.first_name"),
    ("Last Name", "text", {"element_id": "last_name"}, "identity.last_name"),
    ("Email", "text", {"element_id": "email"}, "identity.email"),
    ("Phone", "tel", {"element_id": "phone"}, "identity.phone"),
    ("Resume/CV", "file", {"element_id": "resume"}, "documents.resume"),
    ("Cover Letter", "file", {"element_id": "cover_letter"}, "documents.cover_letter"),
    ("Cover Letter", "textarea", {"element_id": "cover_letter_text"}, "text.cover_letter"),
    ("What is your current country of residence?", "combobox", {}, "identity.country"),
    ("LinkedIn Profile", "text", {"element_id": "question_38115708002"}, "links.linkedin"),
    (
        "What's the name you'd prefer us to use throughout the interview process?",
        "text",
        {},
        "identity.preferred_name",
    ),
    (
        "Have you previously worked at or consulted for GitLab?",
        "combobox",
        {},
        "question.previous_employee",
    ),
    # Lever: one full name field, opaque custom question names
    ("Full name", "text", {"name": "name"}, "identity.full_name"),
    ("Current company", "text", {"name": "org"}, "work.current_company"),
    ("LinkedIn URL", "text", {"name": "urls[LinkedIn]"}, "links.linkedin"),
    ("GitHub URL", "text", {"name": "urls[GitHub]"}, "links.github"),
    ("Portfolio URL", "text", {"name": "urls[Portfolio]"}, "links.portfolio"),
    (
        "Add a cover letter or anything else you want to share.",
        "textarea",
        {"name": "comments"},
        "text.additional",
    ),
    (
        "How did you hear about this opportunity?",
        "select",
        {"name": "cards[a6197d84][field0]"},
        "source.how_heard",
    ),
    # Teamtailor: real autocomplete tokens and bracketed names
    (
        "First name",
        "text",
        {"autocomplete": "given-name", "name": "candidate[first_name]"},
        "identity.first_name",
    ),
    ("Last name", "text", {"autocomplete": "family-name"}, "identity.last_name"),
    ("Email", "email", {"autocomplete": "email"}, "identity.email"),
    # Workday: no name, stable automation id carried as element_id
    ("", "text", {"element_id": "legalNameSection_firstName"}, "identity.first_name"),
    # French labels
    ("Prénom", "text", {}, "identity.first_name"),
    ("Adresse e-mail", "text", {}, "identity.email"),
    ("Téléphone portable", "tel", {}, "identity.phone"),
    ("Ville", "text", {}, "identity.city"),
    ("Code postal", "text", {}, "identity.postal_code"),
    ("Pays de résidence", "select", {}, "identity.country"),
    ("Lieu de résidence", "text", {}, "identity.location"),
    ("Nom complet", "text", {}, "identity.full_name"),
    ("Préavis / disponibilité", "text", {}, "availability.start"),
    ("Prétentions salariales", "text", {}, "salary.expectation"),
    ("Quelles sont vos prétentions salariales (brut annuel) ?", "text", {}, "salary.expectation"),
    ("Lettre de motivation", "textarea", {}, "text.cover_letter"),
    ("Pourquoi souhaitez-vous rejoindre notre entreprise ?", "textarea", {}, "text.motivation"),
    ("Why do you want to work here?", "textarea", {}, "text.motivation"),
    ("Parlez-nous de vous", "textarea", {}, "text.about"),
    ("Comment avez-vous connu cette offre ?", "select", {}, "source.how_heard"),
    ("Niveau d'anglais", "select", {}, "language.level"),
    ("Combien d'années d'expérience avez-vous ?", "number", {}, "work.years_experience"),
    ("How many years of B2B SaaS Experience do you have?", "number", {}, "work.years_experience"),
    ("Diplôme le plus élevé", "select", {}, "education.degree"),
    ("Site web personnel", "text", {}, "links.website"),
]


@pytest.mark.parametrize(("label", "kind", "extra", "expected"), STANDARD)
def test_standard_fields(label, kind, extra, expected):
    assert key(label, kind, **extra) == expected


SENSITIVE = [
    (
        "Will you now or in the future require sponsorship for a visa to remain employed?",
        "sensitive.work_authorization",
    ),
    ("Êtes-vous autorisé à travailler en France ?", "sensitive.work_authorization"),
    ("Are you legally authorized to work in the EU?", "sensitive.work_authorization"),
    ("Gender", "sensitive.gender"),
    ("Civilité", "sensitive.gender"),
    ("Date de naissance", "sensitive.birthdate"),
    ("Nationalité", "sensitive.nationality"),
    ("Are you a protected veteran?", "sensitive.veteran"),
    ("Situation de handicap (RQTH)", "sensitive.disability"),
    (
        "Please let us know if there are any adjustments we can make for your interview",
        "sensitive.disability",
    ),
    ("Race / Ethnicity", "sensitive.ethnicity"),
    ("Salaire actuel", "sensitive.salary_history"),
    ("Casier judiciaire", "sensitive.criminal_record"),
]


@pytest.mark.parametrize(("label", "expected"), SENSITIVE)
def test_sensitive_questions_are_flagged_and_never_guessed(label, expected):
    g = classify_field(field(label, "select"))
    assert g.key == expected
    assert g.sensitive is True


def test_civility_via_autocomplete_is_sensitive_too():
    g = classify_field(field("Title", "select", autocomplete="honorific-prefix"))
    assert g.key == "identity.salutation"
    assert g.sensitive is True


CONSENT = [
    ("J'accepte la politique de confidentialité", "consent.privacy"),
    ("I agree to the processing of my personal data (GDPR)", "consent.privacy"),
    ("I accept the Terms and Conditions", "consent.terms"),
    ("Je souhaite recevoir la newsletter", "consent.marketing"),
    ("Keep my data for future job opportunities", "consent.future_jobs"),
    ("I certify that the information above is true and accurate", "consent.accuracy"),
]


@pytest.mark.parametrize(("label", "expected"), CONSENT)
def test_consent_checkboxes(label, expected):
    g = classify_field(field(label, "checkbox"))
    assert g.key == expected
    assert g.consent is True


@pytest.mark.parametrize(
    "label",
    [
        "Have you worked with Python in production?",
        "Have you ever worked with Docker?",
        "Have you worked on large codebases?",
    ],
)
def test_experience_questions_are_not_the_previous_employee_question(label):
    assert key(label, "radio") == "unknown"


@pytest.mark.parametrize(
    "label",
    [
        "Have you previously worked at Acme?",
        "Have you ever worked for us?",
        "Have you been employed here before?",
        "Avez-vous déjà travaillé chez nous ?",
        "Are you a former employee?",
    ],
)
def test_the_previous_employee_question_is_still_recognised(label):
    assert key(label, "radio") == "question.previous_employee"


def test_unrelated_checkbox_is_not_consent():
    assert key("Open to relocation", "checkbox") == "pref.relocation"


UNKNOWN = [
    "What is your GitLab username?".replace("GitLab", "Acme"),
    "Do you reside in the United States or Canada?",
    "Are you subject to any employment agreements and/or post-employment restrictions?",
    "Favourite colour",
]


@pytest.mark.parametrize("label", UNKNOWN)
def test_what_nothing_recognises_is_unknown(label):
    g = classify_field(field(label, "select"))
    assert g.key == "unknown"
    assert g.confidence == 0


def test_an_open_textarea_without_a_known_question_is_an_open_question():
    g = classify_field(field("Describe a project you are proud of", "textarea"))
    assert g.key == "text.open"
    assert g.confidence <= 0.5


def test_negative_patterns_avoid_wrong_matches():
    assert key("Company name") != "identity.first_name"
    assert key("Email du recruteur") != "identity.email"
    assert key("Prénom du parrain") != "identity.first_name"
    assert key("Phone country code") == "identity.phone_country"


@pytest.mark.parametrize(
    ("label", "kind"),
    [
        ("Emergency contact phone", "tel"),
        ("Manager's phone number", "tel"),
        ("Referee phone number", "tel"),
        ("Téléphone de la personne à contacter en cas d'urgence", "tel"),
        ("Recruiter's email", "email"),
        ("Email du référent", "email"),
        ("Manager's email", "email"),
        ("Company email", "email"),
        ("Company city", "text"),
        ("Ville de l'entreprise", "text"),
        ("Nom du recruteur", "text"),
    ],
)
def test_someone_elses_details_are_never_the_candidates(label, kind):
    """An email- or phone-typed field that names another person or the company must not get the
    candidate's own email or phone, whatever its control type says."""
    g = classify_field(field(label, kind))
    assert g.key not in {
        "identity.email",
        "identity.phone",
        "identity.city",
        "identity.last_name",
        "identity.first_name",
    }


def test_the_control_type_still_answers_when_the_label_says_nothing_about_someone_else():
    assert key("Contact", "email") == "identity.email"
    assert key("", "tel") == "identity.phone"
    assert key("Your phone", "tel") == "identity.phone"


@pytest.mark.parametrize(
    "label",
    ["City of birth", "Place of birth", "Birthplace", "Country of birth", "Ville de naissance"],
)
def test_the_place_of_birth_is_a_sensitive_question(label):
    g = classify_field(field(label))
    assert g.sensitive is True
    assert g.key == "sensitive.other"


def test_a_bare_name_is_settled_with_the_rest_of_the_form():
    alone = classify_form([field("Name", id="a")])
    assert alone[0].key == "identity.full_name"
    fr = classify_form([field("Prénom", id="a"), field("Nom", id="b")])
    assert [g.key for g in fr] == ["identity.first_name", "identity.last_name"]
    assert classify_form([field("Nom", id="a")])[0].key == "identity.full_name"


def test_confirmation_email_is_noted():
    g = classify_field(field("Confirmez votre e-mail", "text"))
    assert g.key == "identity.email"
    assert g.note == "confirmation"


def test_label_beats_the_weak_name_attribute():
    # `name` alone would mean "full name"; this label says it is the company.
    assert key("Company you work for", name="name") != "identity.full_name"


def test_long_labels_are_less_certain():
    long = "Please tell us about the city " + "x" * 150 + " where you live"
    assert classify_field(field(long)).confidence <= 0.7


def test_opaque_names_are_ignored():
    g = classify_field(field("", name="cards[1c719ca9-5069-4afe-9e82-39ca420e0edb][field0]"))
    assert g.key == "unknown"


# -------------------------------------------------------------------------- hard skips


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"input_type": "password"}, "password"),
        ({"label": "Mot de passe"}, "password"),
        ({"autocomplete": "new-password"}, "password"),
        ({"autocomplete": "one-time-code"}, "otp"),
        ({"label": "Code de vérification"}, "otp"),
        ({"autocomplete": "cc-number"}, "payment"),
        ({"label": "Numéro de carte bancaire"}, "payment"),
        ({"label": "IBAN"}, "payment"),
        ({"name": "cardNumber"}, "payment"),
        ({"label": "Numéro de sécurité sociale"}, "identity-number"),
        ({"label": "Passport number"}, "identity-number"),
        ({"label": "Carte d'identité"}, "identity-number"),
        ({"name": "h-captcha-response"}, "captcha"),
    ],
)
def test_hard_skips(kw, reason):
    f = FormField(id="x", kind="text", **kw)
    assert skip_reason(f) == reason
    g = classify_field(f)
    assert g.skip == reason
    assert g.key == f"skip.{reason}"


def test_the_client_flag_is_respected_even_for_innocent_labels():
    g = classify_field(field("Email", skip="disabled"))
    assert g.skip == "disabled"


def test_ordinary_fields_are_not_skipped():
    for label in (
        "Email",
        "Prénom",
        "Pays de résidence",
        "Date de naissance",
        "Salary expectation",
    ):
        assert skip_reason(field(label)) is None


# -------------------------------------------------------------------------- API


def test_classify_endpoint_needs_the_token_and_returns_guesses(client):
    body = {
        "fields": [
            {"id": "f0", "kind": "text", "label": "Prénom"},
            {"id": "f1", "kind": "text", "label": "Mot de passe", "input_type": "password"},
        ]
    }
    assert client.post("/apply/classify", json=body).status_code == 401
    res = client.post("/apply/classify", json=body, headers=client.bearer)
    assert res.status_code == 200
    guesses = {g["id"]: g for g in res.json()["guesses"]}
    assert guesses["f0"]["key"] == "identity.first_name"
    assert guesses["f1"]["skip"] == "password"


def test_classify_endpoint_rejects_an_oversized_form(client):
    fields = [{"id": f"f{i}", "kind": "text"} for i in range(401)]
    res = client.post("/apply/classify", json={"fields": fields}, headers=client.bearer)
    assert res.status_code == 422
