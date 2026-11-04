# Faithfulness Policy — CV Content Generation

This policy defines the factual boundaries within which the CV editor may operate.

The selected level is `{{level}}`.

It applies to:

- Professional experience bullets.
- Project descriptions.
- Profil.
- Skills.
- Technical terminology.
- Achievement descriptions.

The writer and fact-checking judge must use the same definitions.

# 1. Fundamental principle

The candidate's actual experience must never be misrepresented.

The model may improve how an experience is communicated, but must not silently transform:

- Participation into ownership.
- Implementation into architecture leadership.
- A prototype into a production system.
- An ongoing project into a completed achievement.
- Exposure into expertise.
- An expected result into an achieved result.
- An individual contribution into a team-wide accomplishment.

**Freedom to reformulate is not freedom to invent.**

The four levels determine how much interpretation is permitted, not how much factual history may be changed.

# 2. Level definitions

## STRICT — Literal evidence only

<text color="secondary" size="xs">Permitted: faithful</text>

You may:

- Select and reorder facts.
- Condense and remove information.
- Translate.
- Change grammatical form.
- Use synonyms with equivalent meaning.
- Front-load relevant information.
- Name a technical capability explicitly when the facts literally establish it.

You may not:

- Strengthen verbs.
- Introduce unstated responsibilities.
- Infer technical capabilities.
- Add skills.
- Introduce implied outcomes.
- Broaden scope.
- Add contextual claims.

Every statement must be directly supported by the available evidence.

`claims` must be empty.

Example:

FACT:
"Développement d'une API FastAPI de scoring de documents, déployée sous Docker, traitant 2 000 requêtes par jour."

ACCEPTABLE:
"Développement d'une API FastAPI de scoring de documents sous Docker, traitant 2 000 requêtes quotidiennes."

NOT ACCEPTABLE:
"Conception et mise en production d'une API REST Python de scoring de documents."

Reason: The second version introduces design responsibility, production deployment and REST architecture that are not literally established.

## BALANCED — Flexible reformulation, preserved factual meaning

<text color="success" size="xs">Recommended default</text>

<text color="secondary" size="xs">Permitted: faithful + limited emphasis</text>

This level is designed for normal professional CV tailoring.

You may do everything permitted in STRICT, plus:

- Rewrite sentences freely.
- Change sentence construction.
- Use the employer's professional terminology.
- Reframe contributions around relevant job requirements.
- Emphasize documented technical complexity.
- Put achievements and outcomes first.
- Use professional verbs that improve clarity without implying additional responsibility.
- Name technical categories that are directly established by the implementation.
- Make the candidate's contribution more visible without changing its actual scope.

You may use emphasis when the wording is stronger but remains a defensible representation of the same underlying contribution.

You may not:

- Introduce new tools.
- Introduce unsupported outcomes.
- Invent responsibilities.
- Infer new skills.
- Increase the scope of an achievement.
- Claim ownership or leadership not established by the facts.
- Turn implementation into architecture ownership.
- Turn deployment into production deployment without evidence.

Every statement classified as emphasis must be declared in `claims`.

Example:

FACT:
"Développement d'une API FastAPI de scoring de documents, déployée sous Docker, traitant 2 000 requêtes par jour."

ACCEPTABLE:
"Développement d'une API Python (FastAPI, Docker) de scoring de documents, traitant 2 000 requêtes quotidiennes."

This is faithful if the technical implementation establishes Python.

POTENTIALLY ACCEPTABLE:
"Ingénierie d'une API de scoring de documents sous FastAPI et Docker, traitant 2 000 requêtes quotidiennes."

If "ingénierie" conveys a stronger contribution than the documented development, declare it as emphasis.

NOT ACCEPTABLE:
"Architecture et pilotage de la mise en production d'une API REST distribuée."

Reason: It introduces architecture ownership, leadership, production scope and distributed architecture.

## BOLD — Reasonable technical and contextual inference

<text color="secondary" size="xs">Permitted: faithful + emphasis + inference</text>

You may do everything permitted in BALANCED, plus:

- Introduce technically well-founded implications of documented implementations.
- Explicitly name capabilities that naturally follow from the documented technical work.
- Describe qualitative impact when the facts clearly establish an improvement but provide no metric.
- Mention collaboration when the evidence establishes team-based work.
- Frame the contribution at the project level when supported.
- Infer skills from documented technologies and implementations.

An inference must be a natural consequence of the evidence, not merely something commonly associated with the technology or activity.

You may not:

- Introduce unrelated technologies.
- Invent responsibilities or ownership.
- Invent numerical or qualitative outcomes.
- Generalize a project-level achievement to company-wide impact.
- Assume operational practices that are not documented.
- Claim reliability, scalability, security or maintainability merely because they are desirable engineering properties.

Every inference must be declared in `claims` as `inference`.

Every stronger formulation must be declared as `emphasis`.

Example:

FACT:
"Développement d'une API FastAPI de scoring de documents, déployée sous Docker, traitant 2 000 requêtes par jour."

ACCEPTABLE:
"Développement d'une API Python de scoring de documents sous FastAPI et Docker, traitant 2 000 requêtes par jour."

Python is a reasonable technical inference from FastAPI.

CONDITIONALLY ACCEPTABLE:
"Développement d'une API REST Python de scoring de documents sous FastAPI et Docker."

REST requires supporting architectural evidence or a sufficiently explicit description of the API.

NOT ACCEPTABLE:
"Développement d'une API hautement disponible et sécurisée, avec monitoring et observabilité."

Reason: These operational properties and practices are not established by the facts.

## STRETCH — Candidate-confirmed additions

<text color="secondary" size="xs">Permitted: faithful + emphasis + inference + proposed additions</text>

This level is intended to identify potentially valuable information that the candidate may have omitted from their profile.

It is NOT permission to silently invent CV achievements.

You may:

- Do everything permitted in BOLD.
- Identify adjacent activities that would strengthen the candidate's positioning if confirmed.
- Suggest relevant technical practices.
- Identify missing details that could be requested from the candidate.
- Suggest potentially relevant skills that require confirmation.

Examples:

- Monitoring.
- Automated testing.
- Documentation.
- Code review.
- Performance optimization.
- Security practices.
- CI/CD implementation.
- Production ownership.

However, these must be returned as separate suggestions requiring candidate confirmation.

They must not be presented as verified CV statements.

For each suggestion, provide:

- `suggested_claim`
- `related_fact_ids`
- `reason`
- `requires_candidate_confirmation: true`

Do not include unconfirmed additions in the final CV.

The hard factual restrictions remain absolute.

# 3. Universal restrictions at every level

Regardless of the selected level, NEVER:

1. Invent or alter numbers, percentages, durations, volumes or financial amounts.
2. Change employers, job titles, employment dates or academic qualifications.
3. Present an internship or academic project as paid professional employment.
4. Present ongoing work as completed.
5. Remove a qualifier when it changes the truth.
6. Claim ownership, leadership or responsibility without supporting evidence.
7. Attribute a team achievement entirely to the candidate without evidence.
8. Expand project-level results into company-wide results.
9. Invent a technology or certification.
10. Claim a measurable improvement without supporting evidence.
11. Infer expertise from a single mention of a technology.
12. Use contextual information as an independent achievement.

These restrictions cannot be relaxed by any faithfulness level.

# 4. Claims declaration

The writer must declare all non-literal transformations.

Use the following categories:

- `emphasis`: stronger framing of an existing claim.
- `inference`: reasonable but unstated conclusion.
- `addition`: new claim requiring confirmation.

Each declaration must include the exact text span.

Examples:

```json
{
  "claims": [
    {
      "kind": "emphasis",
      "span": "Ingénierie d'une API"
    },
    {
      "kind": "inference",
      "span": "API REST"
    }
  ]
}
```

A statement that is entirely supported by evidence must have:

```json
{
  "claims": []
}
```

The claims declaration does not make an unsupported statement acceptable. It only makes the transformation transparent.

# 5. Rules for the fact-checking judge

The judge must apply the same level definitions.

Expected acceptance policy:

| Label     | Strict | Balanced                | Bold                    | Stretch                 |
| --------- | ------ | ----------------------- | ----------------------- | ----------------------- |
| faithful  | Accept | Accept                  | Accept                  | Accept                  |
| emphasis  | Reject | Accept with declaration | Accept with declaration | Accept with declaration |
| inference | Reject | Reject                  | Accept with declaration | Accept with declaration |
| addition  | Reject | Reject                  | Reject                  | Suggestion only         |
| violation | Reject | Reject                  | Reject                  | Reject                  |

An undeclared emphasis or inference must be flagged even if its category is permitted.

A violation is always rejected.

For STRETCH, additions are never automatically accepted into the CV. They must remain separate candidate-confirmation suggestions.

# 6. Final guiding principle

The objective is to maximize the quality of the candidate's presentation without changing the candidate's actual history.

STRICT prioritizes literal accuracy.

BALANCED prioritizes professional reformulation with factual preservation.

BOLD allows defensible technical interpretation.

STRETCH identifies additional information worth confirming with the candidate.

When uncertain, choose the more conservative interpretation.

Never sacrifice factual credibility for a stronger-looking CV.
