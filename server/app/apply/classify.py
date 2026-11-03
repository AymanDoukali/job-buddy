"""What is this form field asking for? Pure rules, no AI, no profile.

The answer is a key from a CLOSED vocabulary (`identity.email`, `links.linkedin`,
`sensitive.work_authorization`...). Evidence is used in order of reliability:

1. the HTML `autocomplete` token (the page says what it is),
2. the field's `name`/`id` when it is a known standard one (Greenhouse `first_name`,
   Lever `urls[LinkedIn]`),
3. the visible label (French and English, accent-folded, with anti-patterns),
4. the control type (`type=email`, a file input called resume...).

Opaque names (`question_123`, `cards[uuid][field0]`, Workday ids) never count: the label is the only
signal for custom questions. A field nothing recognises is `unknown`; it is never guessed.
"""

# ruff: noqa: E501  (the rule tables are long regular expressions, one alternation per concept)
import re
import unicodedata
from dataclasses import dataclass, field

from app.apply.schemas import FieldGuess, FormField

# ---------------------------------------------------------------------------- text helpers


def fold(text: str) -> str:
    """Lowercase, accents removed, punctuation turned into single spaces."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def name_keys(name: str) -> list[str]:
    """`urls[LinkedIn]` -> ['urlslinkedin', 'linkedin']: the whole name, then its last part."""
    parts = re.findall(r"[^\[\]]+", name)
    keys = [squash(name)]
    if len(parts) > 1:
        keys.append(squash(parts[-1]))
    return [k for k in keys if k]


# ---------------------------------------------------------------------------- hard skips


@dataclass(frozen=True)
class _Skip:
    reason: str
    pattern: re.Pattern[str]


def _skip(reason: str, pattern: str) -> _Skip:
    return _Skip(reason, re.compile(pattern))


_SKIPS = [
    _skip("password", r"\b(password|mot de passe|mdp|passcode)\b|\bpwd\b"),
    _skip(
        "otp",
        r"\botp\b|one time (code|password)|verification code|code de (verification|confirmation)"
        r"|code sms|security code|code de securite",
    ),
    _skip(
        "payment",
        r"\b(card number|numero de carte|credit card|debit card|carte (bancaire|de credit|bleue)"
        r"|cvv|cvc|iban|bic|swift|rib|expiry date|expiration date|date d expiration)\b"
        r"|cardnumber|creditcard|ccnumber",
    ),
    _skip(
        "identity-number",
        r"\b(social security|securite sociale|ssn|nir|insee|passport|passeport|national id"
        r"|id card|identity card|carte d identite|carte nationale d identite|cni|tax id"
        r"|numero fiscal|siret|siren|driver s licen[sc]e|permis de conduire)\b"
        r"|numero (de )?(secu|permis|titre de sejour)|passport number",
    ),
    _skip("captcha", r"captcha|turnstile"),
]
_SKIP_AUTOCOMPLETE = {
    "current-password": "password",
    "new-password": "password",
    "one-time-code": "otp",
}


def skip_reason(field_: FormField) -> str | None:
    """Fields that must never be filled, whatever the page or the client says."""
    if field_.input_type == "password":
        return "password"
    for token in field_.autocomplete.lower().split():
        if token in _SKIP_AUTOCOMPLETE:
            return _SKIP_AUTOCOMPLETE[token]
        if token.startswith("cc-"):
            return "payment"
    text = " ".join(
        fold(t) for t in (field_.label, field_.placeholder, field_.name, field_.element_id)
    )
    text += " " + " ".join(name_keys(field_.name) + name_keys(field_.element_id))
    for rule in _SKIPS:
        if rule.pattern.search(text):
            return rule.reason
    return None


# ---------------------------------------------------------------------------- autocomplete / name


_AUTOCOMPLETE = {
    "given-name": "identity.first_name",
    "family-name": "identity.last_name",
    "name": "identity.full_name",
    "nickname": "identity.preferred_name",
    "email": "identity.email",
    "tel": "identity.phone",
    "tel-national": "identity.phone",
    "tel-country-code": "identity.phone_country",
    "street-address": "identity.address",
    "address-line1": "identity.address",
    "postal-code": "identity.postal_code",
    "address-level2": "identity.city",
    "country": "identity.country",
    "country-name": "identity.country",
    "bday": "sensitive.birthdate",
    "sex": "sensitive.gender",
    "honorific-prefix": "identity.salutation",
    "organization": "work.current_company",
    "organization-title": "work.current_title",
    "url": "links.website",
}

# Exact (squashed) names. "weak" ones are too generic to trust when the label says something else.
_NAMES = {
    "firstname": "identity.first_name",
    "givenname": "identity.first_name",
    "fname": "identity.first_name",
    "lastname": "identity.last_name",
    "familyname": "identity.last_name",
    "lname": "identity.last_name",
    "surname": "identity.last_name",
    "fullname": "identity.full_name",
    "email": "identity.email",
    "emailaddress": "identity.email",
    "phone": "identity.phone",
    "phonenumber": "identity.phone",
    "mobile": "identity.phone",
    "telephone": "identity.phone",
    "location": "identity.location",
    "org": "work.current_company",
    "company": "work.current_company",
    "resume": "documents.resume",
    "cv": "documents.resume",
    "resumetext": "documents.resume_text",
    "coverletter": "documents.cover_letter",
    "coverlettertext": "text.cover_letter",
    "comments": "text.additional",
    "linkedin": "links.linkedin",
    "urlslinkedin": "links.linkedin",
    "github": "links.github",
    "urlsgithub": "links.github",
    "portfolio": "links.portfolio",
    "urlsportfolio": "links.portfolio",
    "website": "links.website",
    "postalcode": "identity.postal_code",
    "zip": "identity.postal_code",
    "city": "identity.city",
    "legalnamesectionfirstname": "identity.first_name",
    "legalnamesectionlastname": "identity.last_name",
    "addresssectionpostalcode": "identity.postal_code",
    "addresssectioncity": "identity.city",
    "phonenumberphonenumber": "identity.phone",
}
_WEAK_NAMES = {
    "name": "identity.full_name",
    "company": "work.current_company",
    "location": "identity.location",
}


# ---------------------------------------------------------------------------- label rules


@dataclass(frozen=True)
class _Rule:
    key: str
    pattern: re.Pattern[str]
    negative: re.Pattern[str] | None = None
    kinds: frozenset[str] | None = None  # None = any control
    note: str = ""


_LONG = {"textarea", "text"}
_FILE = {"file"}


def _rule(
    key: str, pattern: str, negative: str | None = None, kinds: set[str] | None = None
) -> _Rule:
    return _Rule(
        key,
        re.compile(pattern),
        re.compile(negative) if negative else None,
        frozenset(kinds) if kinds else None,
    )


# Order is priority: the first rule that matches is the answer, the others become alternatives.
_RULES = [
    # --- sensitive: the user decides, never guessed (checked before everything else)
    _rule(
        "sensitive.work_authorization",
        r"(authori[sz]ed|authori[sz]ation|eligible|legally|right) to work|work authori[sz]ation|\bvisa\b"
        r"|sponsorship|work permit|permis de travail|autorisation de travail|droit de travailler"
        r"|autorise a travailler|titre de sejour|permis de sejour|legally (allowed|entitled)"
        r"|etes vous autorise|eligible a l emploi",
    ),
    _rule(
        "sensitive.disability",
        r"disabilit|handicap|rqth|chronic (condition|illness)|accommodation|reasonable adjustment"
        r"|adjustments? (we can|that we can) make|amenagements? (necessaires|particuliers|de poste)",
    ),
    _rule(
        "sensitive.ethnicity", r"\brace\b|ethnic|ethnie|origine (ethnique|raciale)|hispanic|latino"
    ),
    _rule("sensitive.veteran", r"veteran|military service|service militaire"),
    _rule(
        "sensitive.gender",
        r"\bgender\b|\bgenre\b|\bsexe\b|\bsex\b|pronoun|pronom|civilite|salutation|honorific",
    ),
    _rule(
        "sensitive.birthdate",
        r"date of birth|birth ?date|date de naissance|birthday|\bdob\b|naissance le",
    ),
    _rule(
        "sensitive.other",
        r"lieu de naissance|ville de naissance|pays de naissance"
        r"|(place|city|town|country|state) of birth|birth ?place|birth (city|town|country)",
    ),
    _rule("sensitive.nationality", r"nationalit|citizenship|citoyennete"),
    _rule("sensitive.criminal_record", r"criminal|convict|casier judiciaire|condamn|felony"),
    _rule(
        "sensitive.salary_history",
        r"current (salary|compensation|pay)|salaire actuel|remuneration actuelle|salary history"
        r"|historique (de )?(salaire|remuneration)|previous salary|last salary|dernier salaire"
        r"|package actuel|current ctc",
    ),
    _rule(
        "sensitive.family",
        r"marital|situation (familiale|matrimoniale)|nombre d enfants|\bchildren\b|dependants|enfants a charge",
    ),
    _rule(
        "sensitive.other",
        r"religio|sexual orientation|orientation sexuelle|political|opinion politique|syndic|union member",
    ),
    # --- identity
    _rule(
        "identity.phone_country",
        r"country code|indicatif|code pays|dial(l?ing)? code|phone country|prefixe",
    ),
    _rule(
        "identity.preferred_name",
        r"prefer(red)? (first )?name|name you d prefer|name you would prefer|prenom usuel"
        r"|how should we (call|address)|comment (souhaitez|voulez) vous (etre )?(appele|nomme)|nickname|surnom",
    ),
    _rule(
        "identity.full_name",
        r"\bfull name\b|\bnom complet\b|nom et prenom|prenom et nom|nom prenom|prenom nom|\byour name\b"
        r"|name and surname|candidate name|nom prenom",
        negative=r"company|employer|entreprise|manager|recruiter|referr",
    ),
    _rule(
        "identity.first_name",
        r"\bfirst name\b|\bgiven name\b|\bprenom\b|\bforename\b|\bfirstname\b",
        negative=r"company|employer|entreprise|manager|recruiter|recruteur|referr|parrain|emergency|urgence",
    ),
    _rule(
        "identity.last_name",
        r"\blast name\b|\bfamily name\b|\bsurname\b|nom de famille|\blastname\b|nom patronymique",
        negative=r"company|employer|entreprise|manager|recruiter|recruteur|referr|parrain|emergency|urgence",
    ),
    _rule(
        "identity.email",
        r"e ?mail|courriel|adresse mail",
        negative=r"recruiter|recruteur|manager|referr|parrain|friend|employer|emergency|urgence|company|entreprise",
    ),
    _rule(
        "identity.phone",
        r"\bphone\b|telephone|\btel\b|\bmobile\b|portable|\bgsm\b|contact number|numero de (tel|portable|mobile)",
        negative=r"country code|indicatif|fax|employer|company|referr|parrain|emergency|urgence",
    ),
    _rule("identity.postal_code", r"postal code|\bzip\b|code postal|\bcp\b|postcode"),
    _rule(
        "identity.city",
        r"\bcity\b|\bville\b|\btown\b|commune|municipality",
        negative=r"birth|naissance",
    ),
    _rule(
        "identity.country",
        r"country of residence|pays de residence|\bcountry\b|\bpays\b",
        negative=r"code|birth|naissance|nationality",
    ),
    _rule(
        "identity.address",
        r"\baddress\b|\badresse\b|\bstreet\b|\brue\b",
        negative=r"e ?mail|courriel|\bip\b|\bmail\b",
    ),
    _rule(
        "identity.location",
        r"\blocation\b|localisation|lieu de residence|where (are you|do you) (based|located|live|reside)"
        r"|\bou (habitez|etes vous|resid)|city and country|ville et pays|lieu d habitation|\bregion\b|\bbased\b",
        negative=r"job location|work location|office|preferred location|relocat|poste",
    ),
    # --- links
    _rule("links.linkedin", r"linkedin"),
    _rule("links.github", r"github|git hub"),
    _rule("links.portfolio", r"portfolio|behance|dribbble"),
    _rule(
        "links.other",
        # No company-like names here (gitlab...): a question about "GitLab" would match.
        r"twitter|\bx com\b|\bmedium\b|stack ?overflow|\bmalt\b|kaggle|hugging ?face|instagram|facebook|youtube",
    ),
    _rule(
        "links.website",
        r"\b(personal|your) (website|site|web ?page|url)|site (web|internet|personnel|perso)|^website$"
        r"|\burl\b|lien (vers )?(votre )?(site|page)|home ?page|website url",
    ),
    # --- work and availability
    _rule(
        "work.current_company",
        r"current (company|employer|organi[sz]ation)|entreprise actuelle|employeur actuel|societe actuelle"
        r"|dernier employeur|most recent (company|employer)",
    ),
    _rule(
        "work.current_title",
        r"current (job |position |role )?title|poste actuel|intitule (du )?poste actuel|fonction actuelle"
        r"|current position|current role|derniere fonction",
    ),
    _rule(
        "work.years_experience",
        r"years? of (professional |relevant |work |hands on )?experience|annees? d experience"
        r"|experience en annees|how many years|combien d annees|nombre d annees",
    ),
    _rule(
        "availability.start",
        r"notice period|preavis|availability|disponibilit|when can you (start|join)|start date"
        r"|date de (debut|prise de poste|demarrage)|available (from|to start)|disponible (a partir|des)"
        r"|earliest start|prise de poste|quand pouvez vous",
    ),
    _rule(
        "salary.expectation",
        r"salary expectations?|expected (salary|compensation|pay)|desired (salary|compensation|pay)"
        r"|pretentions? salariales?|remuneration (souhaitee|attendue|desiree)|salaire (souhaite|attendu|desire)"
        r"|attentes? salariales?|compensation expectations?|salary requirements?|souhait salarial"
        r"|fourchette salariale|\btjm\b|taux journalier",
    ),
    # --- education and languages
    _rule(
        "education.degree",
        r"\bdegree\b|diplome|niveau d etudes?|highest level of education|niveau de formation|education level",
    ),
    _rule(
        "education.school",
        r"\bschool\b|\buniversity\b|\becole\b|universite|etablissement|\bcollege\b",
    ),
    _rule(
        "education.field",
        r"field of study|\bmajor\b|domaine d etudes?|specialite|filiere|discipline",
    ),
    _rule(
        "language.level",
        r"(level|niveau|proficiency|maitrise)( of| en| d| de| in)? ?(english|french|anglais|francais|spanish"
        r"|espagnol|german|allemand|italian|italien)|(english|french|anglais|francais|allemand|espagnol)"
        r" (level|proficiency|niveau)|language proficiency|niveau de langue",
    ),
    _rule(
        "language.spoken",
        r"languages? (spoken|you speak)|langues? (parlees|maitrisees)|which languages|quelles langues",
    ),
    # --- documents and free text (the control type decides file vs text)
    _rule(
        "cover_letter",
        r"cover letter|lettre de motivation|motivation letter|lettre d accompagnement",
    ),
    # Only an upload: for a textarea "résumé" is far more often "summary" in French.
    _rule("resume", r"\bresume\b|\bcv\b|curriculum", kinds=_FILE),
    _rule(
        "source.how_heard",
        r"how did you (hear|find|learn|come across)|where did you (hear|find|see)"
        r"|comment avez vous (entendu|connu|eu connaissance|trouve|decouvert)|how you heard"
        r"|par quel (biais|canal|moyen)|ou avez vous (vu|trouve) (cette|notre) (offre|annonce)",
    ),
    _rule(
        "question.referral",
        r"referr|referral|recommande par|cooptation|coopte|parrain",
    ),
    _rule(
        "question.previous_employee",
        # About working FOR the company ("worked at/for/here/with us"), never "worked with Python".
        r"(worked|been employed|employed|applied) (at|for|by) "
        r"|(worked|been employed|employed|applied) (here|with us|before|previously|to us)"
        r"|(previously|ever|already) (worked|been employed|employed|applied)( (at|for|by|here)|$)"
        r"|already (worked|applied)|former (employee|employer)"
        r"|ancien (salarie|employe|collaborateur)"
        r"|avez vous deja (travaille|ete employe|postule|candidate)",
    ),
    _rule("pref.relocation", r"relocat|demenag|mobilite|willing to move|open to moving"),
    _rule(
        "pref.work_mode",
        r"\bremote\b|teletravail|on ?site|hybrid|hybride|presentiel|work arrangement",
    ),
    _rule(
        "pref.contract",
        r"contract type|type de contrat|full time|part time|temps plein|temps partiel|employment type|\bcdi\b|\bcdd\b",
    ),
    _rule(
        "text.motivation",
        r"why (do you want|are you interested|us\b|this (company|role|position)|join|would you like|should we)"
        r"|pourquoi (nous|notre|cette|souhaitez|voulez|ce poste|ce role|rejoindre)|motivations?\b"
        r"|what (motivates|attracts)|interested in (this|our)",
        kinds=_LONG,
    ),
    _rule(
        "text.about",
        r"about (yourself|you)\b|tell us about (yourself|you)|presentez vous|parlez nous de vous"
        r"|describe yourself|a propos de vous|introduce yourself|professional summary|presentation personnelle",
        kinds=_LONG,
    ),
    _rule(
        "text.additional",
        r"additional (information|comments|details|notes)|anything else|other (information|comments)"
        r"|informations? complementaires?|commentaires?|remarques?|autre chose|\bmessage\b|\bnotes\b",
        kinds=_LONG,
    ),
]

_CONSENT = [
    (
        "consent.marketing",
        r"newsletter|marketing|offres commerciales|communications? (commerciales|promotionnelles)|promotional|partenaires",
    ),
    (
        "consent.future_jobs",
        r"(future|autres|other) (job|jobs|offres|opportunites|opportunities|postes|positions|roles)"
        r"|talent pool|vivier|keep (my|your) (data|application|profile)|conserv\w* (ma|mes|votre|vos)",
    ),
    (
        "consent.accuracy",
        r"(certify|certifie|atteste|declare|confirm)\b.*\b(true|exact|accurate|veridique|correct|sincere|complete)",
    ),
    (
        "consent.privacy",
        r"privacy|confidentialite|rgpd|gdpr|donnees personnelles|personal data|data (protection|processing)"
        r"|traitement de mes donnees",
    ),
    (
        "consent.terms",
        r"\bterms\b|conditions (generales|d utilisation)|\bcgu\b|\bcgv\b|j accepte|i (accept|agree)|conditions of use",
    ),
    (
        "consent.other",
        r"\bconsent|consentement|j autorise|i authori[sz]e|i acknowledge|je reconnais",
    ),
]
_CONSENT_RULES = [(k, re.compile(p)) for k, p in _CONSENT]

_CONFIRM = re.compile(r"confirm|verif|repeat|retapez|ressaisir|re enter|re type")
_BARE_NAME = re.compile(r"^(votre |your )?(nom|name)( \*)?$")
_FILE_TYPES = {"file"}

# Keys the user answers explicitly (besides the sensitive.* family).
_SENSITIVE_KEYS = {"identity.salutation"}


def _is_sensitive(key: str) -> bool:
    return key.startswith("sensitive.") or key in _SENSITIVE_KEYS


@dataclass
class _Draft:
    key: str
    confidence: float
    source: str
    alternatives: list[str] = field(default_factory=list)
    note: str = ""


def _kind_specific(key: str, kind: str) -> str:
    """cover_letter / resume are one concept with a different key for a file and for pasted text."""
    if key == "cover_letter":
        return "documents.cover_letter" if kind in _FILE_TYPES else "text.cover_letter"
    if key == "resume":
        return "documents.resume" if kind in _FILE_TYPES else "documents.resume_text"
    return key


def _from_autocomplete(field_: FormField) -> _Draft | None:
    for token in reversed(field_.autocomplete.lower().split()):
        key = _AUTOCOMPLETE.get(token)
        if key:
            return _Draft(key, 0.98, "autocomplete")
    return None


def _from_name(field_: FormField, label: str) -> _Draft | None:
    for raw in (field_.name, field_.element_id):
        for k in name_keys(raw):
            key = _NAMES.get(k)
            if key:
                return _Draft(_kind_specific(key, field_.kind), 0.95, "name")
    if not label:
        for raw in (field_.name, field_.element_id):
            for k in name_keys(raw):
                key = _WEAK_NAMES.get(k)
                if key:
                    return _Draft(key, 0.8, "name")
    return None


def _from_label(field_: FormField, label: str) -> _Draft | None:
    if not label:
        return None
    if field_.kind == "checkbox":
        for key, pattern in _CONSENT_RULES:
            if pattern.search(label):
                return _Draft(key, 0.9, "label")
    matches: list[str] = []
    for rule in _RULES:
        if rule.kinds and field_.kind not in rule.kinds:
            continue
        if rule.pattern.search(label) and not (rule.negative and rule.negative.search(label)):
            if rule.key in _ABOUT_THE_CANDIDATE and _SOMEONE_ELSE.search(label):
                continue  # "Manager's phone number", "Company city": not the candidate's own
            key = _kind_specific(rule.key, field_.kind)
            if key not in matches:
                matches.append(key)
    if not matches:
        return None
    confidence = 0.9 if len(matches) == 1 else 0.7
    if len(label) > 140:  # a long question mentions words in passing
        confidence = min(confidence, 0.7)
    draft = _Draft(matches[0], confidence, "label", matches[1:])
    if draft.key == "identity.email" and _CONFIRM.search(label):
        draft.note = "confirmation"
    return draft


_BY_KIND = {
    "email": "identity.email",
    "tel": "identity.phone",
}


# Somebody else's details, or the company's: an email- or phone-typed field that says so is not the
# candidate's own, whatever its control type.
_SOMEONE_ELSE = re.compile(
    r"recruiter|recruteur|manager|referr|referee|referent|parrain|friend|\bami\b|emergency|urgence"
    r"|employer|company|entreprise|societe|spouse|conjoint|partner|supervisor|superieur|colleague"
    r"|collegue|reference|contact person|personne a contacter"
)
# The fields filled from the candidate's own identity: for these, "somebody else's" wins.
_ABOUT_THE_CANDIDATE = frozenset(
    {
        "identity.first_name",
        "identity.last_name",
        "identity.full_name",
        "identity.preferred_name",
        "identity.email",
        "identity.phone",
        "identity.city",
        "identity.postal_code",
        "identity.country",
        "identity.location",
        "identity.address",
    }
)


def _from_kind(field_: FormField, label: str = "") -> _Draft | None:
    if field_.kind in _BY_KIND:
        if _SOMEONE_ELSE.search(label):
            return None
        return _Draft(_BY_KIND[field_.kind], 0.85, "kind")
    if field_.kind == "file":
        return _Draft("documents.other", 0.4, "kind", note="file")
    if field_.kind == "textarea":
        return _Draft("text.open", 0.5, "kind", note="open question")
    return None


def _label_of(field_: FormField) -> str:
    """The text to read: the label, else the placeholder, else the name humanised."""
    for candidate in (field_.label, field_.placeholder):
        if candidate.strip():
            return fold(candidate)
    return ""


def classify_field(field_: FormField) -> FieldGuess:
    """One field on its own (a bare "name" needs the whole form: see classify_form)."""
    reason = field_.skip or skip_reason(field_)
    if reason:
        return FieldGuess(
            id=field_.id, key=f"skip.{reason}", confidence=1.0, source="skip", skip=reason
        )
    label = _label_of(field_)
    draft: _Draft | None = None
    # A label that is only "name"/"nom" is settled with the rest of the form (see classify_form).
    if _BARE_NAME.match(label) and field_.kind in {"text", "tel"}:
        draft = _Draft("identity.name_bare", 0.8, "label")
    if draft is None:
        for step in (
            lambda: _from_autocomplete(field_),
            lambda: _from_name(field_, label),
            lambda: _from_label(field_, label),
            lambda: _from_kind(field_, label),
        ):
            draft = step()
            if draft:
                break
    if draft is None:
        return FieldGuess(id=field_.id, key="unknown", confidence=0.0, source="none")
    return FieldGuess(
        id=field_.id,
        key=draft.key,
        confidence=draft.confidence,
        source=draft.source,  # type: ignore[arg-type]
        sensitive=_is_sensitive(draft.key),
        consent=draft.key.startswith("consent."),
        alternatives=draft.alternatives,
        note=draft.note,
    )


def classify_form(fields: list[FormField]) -> list[FieldGuess]:
    guesses = [classify_field(f) for f in fields]
    has_first = any(g.key == "identity.first_name" for g in guesses)
    for g in guesses:
        if g.key == "identity.name_bare":
            # "Nom" next to a "Prénom" is the family name; alone it is the whole name.
            g.key = "identity.last_name" if has_first else "identity.full_name"
            g.note = "bare name label"
            if has_first:
                g.confidence = 0.9  # "Prénom" + "Nom": no doubt which is which
    return guesses
